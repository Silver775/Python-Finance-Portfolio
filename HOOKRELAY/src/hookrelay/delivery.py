"""HTTP delivery mechanics and retry scheduling helpers."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime

import httpx

from hookrelay import __version__
from hookrelay.config import Settings
from hookrelay.models import EndpointRecord, EventRecord
from hookrelay.security import sign_payload

USER_AGENT = f"HookRelay/{__version__}"
RETRYABLE_STATUS_CODES = frozenset({408, 425, 429})
_MAX_BACKOFF_EXPONENT = 30
_MAX_ERROR_CHARS = 500


@dataclass(frozen=True)
class SendResult:
    """Outcome of a single HTTP POST attempt (before retry policy is applied)."""

    status_code: int | None
    response_body: str | None
    error: str | None
    duration_ms: int
    retry_after_header: str | None


def is_retryable_status(status_code: int) -> bool:
    """Return True for transient HTTP failures (408, 425, 429 and 5xx)."""
    return status_code in RETRYABLE_STATUS_CODES or status_code >= 500


def parse_retry_after(value: str | None, *, now: float) -> float | None:
    """Parse a ``Retry-After`` header (delay-seconds or HTTP-date) into seconds."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        return max(0.0, moment.timestamp() - now)
    if seconds != seconds or seconds in (float("inf"), float("-inf")):
        return None
    return max(0.0, seconds)


def compute_retry_delay(
    attempt_number: int,
    settings: Settings,
    retry_after_seconds: float | None = None,
) -> float:
    """Compute the delay before the next attempt.

    ``Retry-After`` (when present) takes precedence over exponential backoff;
    both are clamped to ``[0, max_backoff_seconds]``.
    """
    if retry_after_seconds is not None:
        delay = max(0.0, retry_after_seconds)
    else:
        exponent = min(max(0, attempt_number - 1), _MAX_BACKOFF_EXPONENT)
        delay = settings.base_backoff_seconds * (2**exponent)
    return max(0.0, min(delay, settings.max_backoff_seconds))


def build_request(
    *,
    event: EventRecord,
    endpoint: EndpointRecord,
    delivery_id: str,
    attempt_number: int,
    now: float,
) -> tuple[bytes, dict[str, str]]:
    """Build the signed body and headers for one delivery attempt."""
    body = event.data_json.encode("utf-8")
    timestamp = int(now)
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "X-HookRelay-Event": event.id,
        "X-HookRelay-Event-Type": event.event_type,
        "X-HookRelay-Delivery": delivery_id,
        "X-HookRelay-Attempt": str(attempt_number),
        "X-HookRelay-Timestamp": str(timestamp),
        "X-HookRelay-Signature": sign_payload(endpoint.secret, body, timestamp),
    }
    return body, headers


def send_request(
    url: str,
    body: bytes,
    headers: dict[str, str],
    *,
    timeout_seconds: float,
    transport: httpx.BaseTransport | None = None,
    max_response_body_chars: int = 512,
) -> SendResult:
    """POST ``body`` to ``url`` without following redirects; never raises on HTTP errors."""
    start = time.perf_counter()
    try:
        with httpx.Client(
            timeout=timeout_seconds,
            transport=transport,
            follow_redirects=False,
        ) as client:
            response = client.post(url, content=body, headers=headers)
    except httpx.HTTPError as exc:
        duration_ms = int((time.perf_counter() - start) * 1000)
        message = f"{type(exc).__name__}: {exc}"
        if len(message) > _MAX_ERROR_CHARS:
            message = message[: _MAX_ERROR_CHARS - 1] + "~"
        return SendResult(
            status_code=None,
            response_body=None,
            error=message,
            duration_ms=duration_ms,
            retry_after_header=None,
        )
    duration_ms = int((time.perf_counter() - start) * 1000)
    snippet = response.text[:max_response_body_chars] if max_response_body_chars > 0 else None
    return SendResult(
        status_code=response.status_code,
        response_body=snippet,
        error=None,
        duration_ms=duration_ms,
        retry_after_header=response.headers.get("Retry-After"),
    )
