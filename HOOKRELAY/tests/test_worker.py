"""Tests for the delivery worker: retries, backoff, Retry-After and dead-letter."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from hookrelay.config import Settings
from hookrelay.errors import NotFoundError
from hookrelay.models import (
    AttemptOutcome,
    DeliveryRecord,
    DeliveryStatus,
    EndpointRecord,
)
from hookrelay.security import verify_signature
from hookrelay.service import HookRelayService
from hookrelay.worker import DeliveryWorker

if TYPE_CHECKING:
    from tests.conftest import FakeClock

Handler = Callable[[httpx.Request], httpx.Response]


def _register(service: HookRelayService) -> tuple[EndpointRecord, str]:
    endpoint = service.register_endpoint("https://hooks.example.test/hook", "Hook")
    result = service.ingest_event(
        "invoice.paid",
        {"invoice_id": "INV-1001", "amount_minor": 450000, "currency": "EUR"},
        idempotency_key="invoice-1001",
    )
    assert len(result.deliveries) == 1
    return endpoint, result.deliveries[0].id


def _transport(
    responses: list[httpx.Response | Exception],
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        item = responses.pop(0) if responses else httpx.Response(200)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.MockTransport(handler), requests


def test_worker_delivers_signed_request_on_first_attempt(
    service: HookRelayService, tmp_path: Any
) -> None:
    endpoint, delivery_id = _register(service)
    transport, requests = _transport([httpx.Response(200, text="ok")])
    worker = DeliveryWorker(service, transport=transport, clock=service._clock)

    summary = worker.run_once(limit=10)
    assert summary.processed == 1
    assert summary.delivered == 1
    assert summary.retrying == 0
    assert summary.dead == 0

    delivery, attempts = service.get_delivery_detail(delivery_id)
    assert delivery.status is DeliveryStatus.DELIVERED
    assert delivery.attempt_count == 1
    assert delivery.last_status_code == 200
    assert delivery.last_error is None
    assert delivery.next_attempt_at is None
    assert delivery.delivered_at == delivery.created_at
    assert delivery.replays == 0
    assert len(attempts) == 1
    attempt = attempts[0]
    assert attempt.attempt_number == 1
    assert attempt.outcome is AttemptOutcome.DELIVERED
    assert attempt.status_code == 200
    assert attempt.response_body == "ok"
    assert attempt.error is None
    assert attempt.next_attempt_at is None

    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == endpoint.url
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["X-HookRelay-Event"]
    assert request.headers["X-HookRelay-Event-Type"] == "invoice.paid"
    assert request.headers["X-HookRelay-Delivery"] == delivery_id
    assert request.headers["X-HookRelay-Attempt"] == "1"
    assert verify_signature(
        endpoint.secret,
        request.content,
        request.headers["X-HookRelay-Signature"],
        now=float(request.headers["X-HookRelay-Timestamp"]),
    )

    # A second pass finds nothing left to do.
    idle = worker.run_once()
    assert (idle.processed, idle.delivered, idle.retrying, idle.dead) == (0, 0, 0, 0)
    assert len(requests) == 1


def test_worker_retries_5xx_with_exponential_backoff_then_delivers(
    service: HookRelayService, clock: FakeClock
) -> None:
    _, delivery_id = _register(service)
    transport, requests = _transport(
        [
            httpx.Response(503, text='{"status":"down"}'),
            httpx.Response(500, text="boom"),
            httpx.Response(204),
        ]
    )
    worker = DeliveryWorker(service, transport=transport, clock=clock)

    start = clock.now
    first = worker.run_once()
    assert (first.processed, first.delivered, first.retrying, first.dead) == (1, 0, 1, 0)
    waiting = service.get_delivery(delivery_id)
    assert waiting.status is DeliveryStatus.PENDING
    assert waiting.attempt_count == 1
    assert waiting.last_status_code == 503
    assert waiting.last_error == "HTTP 503"
    assert waiting.next_attempt_at == start + 2.0  # base * 2^0

    # Not due yet -> the delivery is not claimed.
    clock.advance(1.0)
    assert worker.run_once().processed == 0

    clock.now = start + 2.0
    second = worker.run_once()
    assert (second.processed, second.delivered, second.retrying, second.dead) == (1, 0, 1, 0)
    waiting = service.get_delivery(delivery_id)
    assert waiting.attempt_count == 2
    assert waiting.last_status_code == 500
    assert waiting.next_attempt_at == clock.now + 4.0  # base * 2^1

    clock.advance(4.0)
    third = worker.run_once()
    assert (third.processed, third.delivered, third.retrying, third.dead) == (1, 1, 0, 0)
    final, attempts = service.get_delivery_detail(delivery_id)
    assert final.status is DeliveryStatus.DELIVERED
    assert final.attempt_count == 3
    assert final.last_status_code == 204
    assert final.last_error is None
    assert [item.outcome for item in attempts] == [
        AttemptOutcome.RETRY,
        AttemptOutcome.RETRY,
        AttemptOutcome.DELIVERED,
    ]
    assert attempts[0].next_attempt_at == start + 2.0
    assert attempts[1].next_attempt_at == start + 6.0
    assert attempts[2].next_attempt_at is None
    assert len(requests) == 3
    assert request_header(requests, "X-HookRelay-Attempt") == "3"


def request_header(requests: list[httpx.Request], name: str) -> str:
    return requests[-1].headers[name]


def test_worker_honours_retry_after_header(service: HookRelayService, clock: FakeClock) -> None:
    _, delivery_id = _register(service)
    transport, _ = _transport([httpx.Response(429, text="slow down", headers={"Retry-After": "5"})])
    worker = DeliveryWorker(service, transport=transport, clock=clock)
    worker.run_once()
    waiting = service.get_delivery(delivery_id)
    assert waiting.next_attempt_at == clock.now + 5.0
    attempt = service.get_delivery_detail(delivery_id)[1][0]
    assert attempt.outcome is AttemptOutcome.RETRY
    assert attempt.status_code == 429
    assert attempt.response_body == "slow down"


def test_worker_clamps_retry_after_to_max_backoff(
    service: HookRelayService, clock: FakeClock
) -> None:
    _, delivery_id = _register(service)
    transport, _ = _transport([httpx.Response(503, headers={"Retry-After": "3600"})])
    worker = DeliveryWorker(service, transport=transport, clock=clock)
    worker.run_once()
    assert service.get_delivery(delivery_id).next_attempt_at == clock.now + 10.0


def test_worker_dead_letters_non_retryable_status(
    service: HookRelayService, clock: FakeClock
) -> None:
    _, delivery_id = _register(service)
    transport, requests = _transport([httpx.Response(422, text='{"error":"bad"}')])
    worker = DeliveryWorker(service, transport=transport, clock=clock)

    summary = worker.run_once()
    assert (summary.processed, summary.delivered, summary.retrying, summary.dead) == (1, 0, 0, 1)
    delivery, attempts = service.get_delivery_detail(delivery_id)
    assert delivery.status is DeliveryStatus.DEAD
    assert delivery.attempt_count == 1
    assert delivery.next_attempt_at is None
    assert delivery.last_status_code == 422
    assert delivery.last_error == "HTTP 422"
    assert attempts[0].outcome is AttemptOutcome.DEAD
    assert attempts[0].response_body == '{"error":"bad"}'
    # Even after waiting, a DEAD delivery is not retried automatically.
    clock.advance(1000)
    assert worker.run_once().processed == 0
    assert len(requests) == 1


def test_worker_dead_letters_redirects(service: HookRelayService, clock: FakeClock) -> None:
    _, delivery_id = _register(service)
    transport, _ = _transport([httpx.Response(302, headers={"Location": "https://x.test/"})])
    worker = DeliveryWorker(service, transport=transport, clock=clock)
    worker.run_once()
    delivery = service.get_delivery(delivery_id)
    assert delivery.status is DeliveryStatus.DEAD
    assert delivery.last_status_code == 302


def test_worker_exhausts_retries_then_dead_letters(
    service: HookRelayService, clock: FakeClock
) -> None:
    _, delivery_id = _register(service)
    transport, requests = _transport(
        [httpx.Response(503), httpx.Response(502), httpx.Response(500)]
    )
    worker = DeliveryWorker(service, transport=transport, clock=clock)

    worker.run_once()
    clock.advance(2.0)
    worker.run_once()
    # Reaching max_attempts=3: the third attempt is terminal.
    clock.advance(4.0)
    summary = worker.run_once()
    assert (summary.processed, summary.delivered, summary.retrying, summary.dead) == (1, 0, 0, 1)
    delivery, attempts = service.get_delivery_detail(delivery_id)
    assert delivery.status is DeliveryStatus.DEAD
    assert delivery.attempt_count == 3
    assert delivery.last_status_code == 500
    assert delivery.next_attempt_at is None
    assert [item.outcome for item in attempts] == [
        AttemptOutcome.RETRY,
        AttemptOutcome.RETRY,
        AttemptOutcome.DEAD,
    ]
    assert attempts[-1].next_attempt_at is None
    assert len(requests) == 3


def test_worker_treats_network_errors_as_retryable(
    service: HookRelayService, clock: FakeClock
) -> None:
    _, delivery_id = _register(service)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    worker = DeliveryWorker(service, transport=httpx.MockTransport(handler), clock=clock)
    summary = worker.run_once()
    assert (summary.processed, summary.delivered, summary.retrying, summary.dead) == (1, 0, 1, 0)
    delivery, attempts = service.get_delivery_detail(delivery_id)
    assert delivery.status is DeliveryStatus.PENDING
    assert delivery.last_status_code is None
    assert delivery.last_error is not None
    assert "ConnectError" in delivery.last_error
    assert delivery.next_attempt_at == clock.now + 2.0
    assert attempts[0].outcome is AttemptOutcome.RETRY
    assert attempts[0].status_code is None
    assert attempts[0].error is not None


def test_worker_marks_dead_when_max_attempts_is_one(
    service: HookRelayService, clock: FakeClock
) -> None:
    singleton = Settings(
        database_path=service.settings.database_path,
        max_attempts=1,
        base_backoff_seconds=1.0,
        max_backoff_seconds=5.0,
    )
    custom = HookRelayService(singleton, clock=clock)
    _, delivery_id = _register(custom)
    transport, _ = _transport([httpx.Response(503)])
    worker = DeliveryWorker(custom, transport=transport, clock=clock)
    summary = worker.run_once()
    assert summary.dead == 1
    assert custom.get_delivery(delivery_id).status is DeliveryStatus.DEAD


def test_worker_skips_vanished_events_and_endpoints(
    service: HookRelayService, clock: FakeClock
) -> None:
    worker = DeliveryWorker(service, transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    orphan = DeliveryRecord(
        id="dlv_orphan",
        event_id="evt_missing",
        endpoint_id="ep_missing",
        status=DeliveryStatus.PENDING,
        attempt_count=0,
        max_attempts=3,
        next_attempt_at=clock.now,
        last_status_code=None,
        last_error=None,
        last_duration_ms=None,
        replays=0,
        created_at=clock.now,
        updated_at=clock.now,
        delivered_at=None,
    )
    assert worker.process_delivery(orphan, clock.now) is None


def test_worker_returns_none_when_delivery_disappears_before_recording(
    service: HookRelayService, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, delivery_id = _register(service)
    transport, _ = _transport([httpx.Response(200)])
    worker = DeliveryWorker(service, transport=transport, clock=clock)

    def missing(*_args: object, **_kwargs: object) -> DeliveryRecord:
        raise NotFoundError("DELIVERY_NOT_FOUND", "gone")

    monkeypatch.setattr(service, "record_attempt", missing)
    summary = worker.run_once()
    assert summary.processed == 0
    # The delivery was leased, so it is not delivered.
    assert service.get_delivery(delivery_id).status is DeliveryStatus.PENDING


def test_worker_run_once_respects_limit(service: HookRelayService, clock: FakeClock) -> None:
    service.register_endpoint("https://hooks.example.test/a", "A")
    service.register_endpoint("https://hooks.example.test/b", "B")
    service.register_endpoint("https://hooks.example.test/c", "C")
    service.ingest_event("invoice.paid", {"n": 1})
    transport, requests = _transport([httpx.Response(200)] * 10)
    worker = DeliveryWorker(service, transport=transport, clock=clock)

    summary = worker.run_once(limit=2)
    assert summary.processed == 2
    assert summary.delivered == 2
    assert len(requests) == 2
    assert len(service.list_deliveries(status=DeliveryStatus.PENDING)) == 1
    second = worker.run_once(limit=2)
    assert second.delivered == 1


class _StopAfterOneCheck:
    def __init__(self) -> None:
        self.checks = 0
        self.waited: float | None = None

    def is_set(self) -> bool:
        self.checks += 1
        return self.checks > 1

    def wait(self, timeout: float) -> bool:
        self.waited = timeout
        return True


def test_worker_run_forever_waits_between_idle_polls(
    service: HookRelayService, clock: FakeClock
) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    worker = DeliveryWorker(service, transport=transport, clock=clock)
    stop = _StopAfterOneCheck()
    worker.run_forever(poll_seconds=0.25, limit=5, stop=stop)  # type: ignore[arg-type]
    assert stop.waited == 0.25


def test_worker_run_forever_without_stop_uses_sleep(
    service: HookRelayService,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    worker = DeliveryWorker(service, transport=transport, clock=clock)
    calls: list[float] = []

    def fake_sleep(seconds: float) -> None:
        calls.append(seconds)
        raise KeyboardInterrupt

    monkeypatch.setattr("hookrelay.worker.time.sleep", fake_sleep)
    with pytest.raises(KeyboardInterrupt):
        worker.run_forever(poll_seconds=0.5, limit=5, stop=None)
    assert calls == [0.5]


def test_worker_processes_delivery_claimed_then_replayed(
    service: HookRelayService, clock: FakeClock
) -> None:
    _, delivery_id = _register(service)
    transport, requests = _transport([httpx.Response(410), httpx.Response(200)])
    worker = DeliveryWorker(service, transport=transport, clock=clock)
    worker.run_once()
    assert service.get_delivery(delivery_id).status is DeliveryStatus.DEAD
    clock.advance(5)
    service.replay_delivery(delivery_id)
    summary = worker.run_once()
    assert summary.delivered == 1
    final, attempts = service.get_delivery_detail(delivery_id)
    assert final.status is DeliveryStatus.DELIVERED
    assert final.replays == 1
    assert final.attempt_count == 1  # replay restarts the attempt counter
    assert [item.outcome for item in attempts] == [
        AttemptOutcome.DEAD,
        AttemptOutcome.DELIVERED,
    ]
    assert len(requests) == 2
    assert requests[1].headers["X-HookRelay-Attempt"] == "1"
