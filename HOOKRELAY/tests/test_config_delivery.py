"""Tests for settings, delivery mechanics and retry policies."""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pytest

from hookrelay.config import Settings
from hookrelay.delivery import (
    build_request,
    compute_retry_delay,
    is_retryable_status,
    parse_retry_after,
    send_request,
)
from hookrelay.models import EndpointRecord, EventRecord
from hookrelay.security import verify_signature

NOW = 1_700_000_000.0


def test_settings_defaults() -> None:
    settings = Settings.from_env({})
    assert settings.database_path == "hookrelay.db"
    assert settings.max_attempts == 5
    assert settings.base_backoff_seconds == 2.0
    assert settings.max_backoff_seconds == 300.0
    assert settings.request_timeout_seconds == 5.0
    assert settings.max_response_body_chars == 512
    assert settings.poll_seconds == 1.0


def test_settings_env_overrides() -> None:
    settings = Settings.from_env(
        {
            "HOOKRELAY_DB": " custom.db ",
            "HOOKRELAY_MAX_ATTEMPTS": "7",
            "HOOKRELAY_BASE_BACKOFF_SECONDS": "0.5",
            "HOOKRELAY_MAX_BACKOFF_SECONDS": "30",
            "HOOKRELAY_TIMEOUT_SECONDS": "2.5",
            "HOOKRELAY_MAX_RESPONSE_BODY_CHARS": "0",
            "HOOKRELAY_POLL_SECONDS": "0.25",
        }
    )
    assert settings.database_path == "custom.db"
    assert settings.max_attempts == 7
    assert settings.base_backoff_seconds == 0.5
    assert settings.max_backoff_seconds == 30.0
    assert settings.request_timeout_seconds == 2.5
    assert settings.max_response_body_chars == 0
    assert settings.poll_seconds == 0.25


def test_settings_blank_database_falls_back_to_default() -> None:
    assert Settings.from_env({"HOOKRELAY_DB": "   "}).database_path == "hookrelay.db"


@pytest.mark.parametrize(
    ("name", "value", "fragment"),
    [
        ("HOOKRELAY_MAX_ATTEMPTS", "abc", "must be an integer"),
        ("HOOKRELAY_MAX_ATTEMPTS", "0", "must be >= 1"),
        ("HOOKRELAY_BASE_BACKOFF_SECONDS", "fast", "must be a number"),
        ("HOOKRELAY_BASE_BACKOFF_SECONDS", "-1", "must be >= 0.0"),
        ("HOOKRELAY_TIMEOUT_SECONDS", "nan", "must be finite"),
        ("HOOKRELAY_TIMEOUT_SECONDS", "inf", "must be finite"),
        ("HOOKRELAY_TIMEOUT_SECONDS", "0.01", "must be >= 0.05"),
        ("HOOKRELAY_POLL_SECONDS", "0", "must be >= 0.01"),
        ("HOOKRELAY_MAX_RESPONSE_BODY_CHARS", "-5", "must be >= 0"),
    ],
)
def test_settings_rejects_invalid_values(name: str, value: str, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        Settings.from_env({name: value})


def test_settings_non_string_env_values_fall_back_to_defaults() -> None:
    settings = Settings.from_env({"HOOKRELAY_MAX_ATTEMPTS": 4})  # type: ignore[dict-item]
    assert settings.max_attempts == 5


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (408, True),
        (425, True),
        (429, True),
        (500, True),
        (503, True),
        (200, False),
        (301, False),
        (400, False),
        (404, False),
        (422, False),
    ],
)
def test_is_retryable_status(status: int, expected: bool) -> None:
    assert is_retryable_status(status) is expected


def test_parse_retry_after_seconds() -> None:
    assert parse_retry_after(None, now=NOW) is None
    assert parse_retry_after("", now=NOW) is None
    assert parse_retry_after("   ", now=NOW) is None
    assert parse_retry_after("12", now=NOW) == 12.0
    assert parse_retry_after(" 2.5 ", now=NOW) == 2.5
    assert parse_retry_after("-3", now=NOW) == 0.0
    assert parse_retry_after("nan", now=NOW) is None
    assert parse_retry_after("inf", now=NOW) is None
    assert parse_retry_after("soon", now=NOW) is None


def test_parse_retry_after_http_date() -> None:
    future = datetime.fromtimestamp(NOW + 45, tz=UTC)
    assert parse_retry_after(format_datetime(future, usegmt=True), now=NOW) == 45.0
    past = datetime.fromtimestamp(NOW - 45, tz=UTC)
    assert parse_retry_after(format_datetime(past, usegmt=True), now=NOW) == 0.0
    naive = datetime.fromtimestamp(NOW + 10, tz=UTC)
    naive_text = naive.replace(tzinfo=None).strftime("%a, %d %b %Y %H:%M:%S")
    # Without timezone the parser treats the value as UTC.
    assert parse_retry_after(naive_text, now=NOW) == 10.0
    assert parse_retry_after("not a date", now=NOW) is None


def test_compute_retry_delay_exponential_backoff_and_cap() -> None:
    settings = Settings(base_backoff_seconds=2.0, max_backoff_seconds=10.0)
    assert compute_retry_delay(1, settings) == 2.0
    assert compute_retry_delay(2, settings) == 4.0
    assert compute_retry_delay(3, settings) == 8.0
    assert compute_retry_delay(4, settings) == 10.0
    assert compute_retry_delay(0, settings) == 2.0
    assert compute_retry_delay(100, settings) == 10.0


def test_compute_retry_delay_retry_after_takes_precedence() -> None:
    settings = Settings(base_backoff_seconds=2.0, max_backoff_seconds=10.0)
    assert compute_retry_delay(1, settings, retry_after_seconds=5.0) == 5.0
    assert compute_retry_delay(1, settings, retry_after_seconds=-1.0) == 0.0
    assert compute_retry_delay(1, settings, retry_after_seconds=120.0) == 10.0


def _event_and_endpoint() -> tuple[EventRecord, EndpointRecord]:
    event = EventRecord(
        id="evt_1",
        event_type="invoice.paid",
        data_json='{"amount_minor":450000,"invoice_id":"INV-1001"}',
        payload_hash="hash",
        idempotency_key=None,
        created_at=NOW,
    )
    endpoint = EndpointRecord(
        id="ep_1",
        url="https://hooks.example.test/invoices",
        description="",
        event_types=None,
        secret="whsec_" + "cd" * 32,
        active=True,
        created_at=NOW,
    )
    return event, endpoint


def test_build_request_signs_body_and_sets_headers() -> None:
    event, endpoint = _event_and_endpoint()
    body, headers = build_request(
        event=event,
        endpoint=endpoint,
        delivery_id="dlv_1",
        attempt_number=2,
        now=NOW,
    )
    assert body == event.data_json.encode("utf-8")
    assert headers["Content-Type"] == "application/json"
    assert headers["User-Agent"].startswith("HookRelay/")
    assert headers["X-HookRelay-Event"] == "evt_1"
    assert headers["X-HookRelay-Event-Type"] == "invoice.paid"
    assert headers["X-HookRelay-Delivery"] == "dlv_1"
    assert headers["X-HookRelay-Attempt"] == "2"
    assert headers["X-HookRelay-Timestamp"] == str(int(NOW))
    assert verify_signature(endpoint.secret, body, headers["X-HookRelay-Signature"], now=NOW)


def test_send_request_success_and_body_truncation() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, text="x" * 50, headers={"Retry-After": "7"})

    result = send_request(
        "https://hooks.example.test/invoices",
        b"{}",
        {"X-Test": "1"},
        timeout_seconds=1.0,
        transport=httpx.MockTransport(handler),
        max_response_body_chars=10,
    )
    assert result.status_code == 200
    assert result.response_body == "x" * 10
    assert result.error is None
    assert result.retry_after_header == "7"
    assert result.duration_ms >= 0
    assert captured[0].method == "POST"
    assert captured[0].headers["X-Test"] == "1"
    assert captured[0].content == b"{}"


def test_send_request_can_disable_body_capture() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204, text="ignored")

    result = send_request(
        "https://hooks.example.test/invoices",
        b"{}",
        {},
        timeout_seconds=1.0,
        transport=httpx.MockTransport(handler),
        max_response_body_chars=0,
    )
    assert result.status_code == 204
    assert result.response_body is None


def test_send_request_does_not_follow_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://elsewhere.test/"})

    result = send_request(
        "https://hooks.example.test/invoices",
        b"{}",
        {},
        timeout_seconds=1.0,
        transport=httpx.MockTransport(handler),
    )
    assert result.status_code == 302
    assert result.error is None


def test_send_request_converts_transport_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    result = send_request(
        "https://hooks.example.test/invoices",
        b"{}",
        {},
        timeout_seconds=1.0,
        transport=httpx.MockTransport(handler),
    )
    assert result.status_code is None
    assert result.response_body is None
    assert result.error is not None
    assert "ConnectError" in result.error
    assert "connection refused" in result.error
    assert result.retry_after_header is None
    assert result.duration_ms >= 0


def test_send_request_truncates_long_error_messages() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("e" * 800, request=request)

    result = send_request(
        "https://hooks.example.test/invoices",
        b"{}",
        {},
        timeout_seconds=1.0,
        transport=httpx.MockTransport(handler),
    )
    assert result.error is not None
    assert len(result.error) == 500
    assert result.error.endswith("~")
