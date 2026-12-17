"""Delivery worker: claims due deliveries, sends them and schedules retries."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from hookrelay.delivery import (
    build_request,
    compute_retry_delay,
    is_retryable_status,
    parse_retry_after,
    send_request,
)
from hookrelay.errors import NotFoundError
from hookrelay.models import AttemptOutcome, AttemptRecord, DeliveryRecord, DeliveryStatus
from hookrelay.service import HookRelayService


@dataclass(frozen=True)
class WorkerSummary:
    """Counters produced by one worker pass."""

    processed: int = 0
    delivered: int = 0
    retrying: int = 0
    dead: int = 0


class DeliveryWorker:
    """Processes due deliveries one by one with deterministic retry rules.

    * ``2xx`` marks the delivery ``DELIVERED``.
    * Network errors, ``408``, ``425``, ``429`` and ``5xx`` are retryable while
      attempts remain; the delay is ``Retry-After`` or exponential backoff.
    * Other status codes (including ``3xx`` and ``4xx``) and exhausted retries
      mark the delivery ``DEAD`` until an operator replays it.
    """

    def __init__(
        self,
        service: HookRelayService,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
        lease_seconds: float = 60.0,
    ) -> None:
        self._service = service
        self._settings = service.settings
        self._transport = transport
        self._clock = clock
        self._lease_seconds = lease_seconds

    def process_delivery(self, delivery: DeliveryRecord, now: float) -> AttemptRecord | None:
        """Send one delivery attempt and persist its outcome (``None`` if it vanished)."""
        attempt_number = delivery.attempt_count + 1
        try:
            event = self._service.get_event(delivery.event_id)
            endpoint = self._service.get_endpoint(delivery.endpoint_id)
        except NotFoundError:
            return None

        body, headers = build_request(
            event=event,
            endpoint=endpoint,
            delivery_id=delivery.id,
            attempt_number=attempt_number,
            now=now,
        )
        result = send_request(
            endpoint.url,
            body,
            headers,
            timeout_seconds=self._settings.request_timeout_seconds,
            transport=self._transport,
            max_response_body_chars=self._settings.max_response_body_chars,
        )
        delivered = result.status_code is not None and 200 <= result.status_code < 300
        retryable = result.status_code is None or is_retryable_status(result.status_code)
        retry_after: float | None = None
        if not delivered and retryable and result.retry_after_header is not None:
            retry_after = parse_retry_after(result.retry_after_header, now=now)

        error_text = result.error
        if error_text is None and not delivered and result.status_code is not None:
            error_text = f"HTTP {result.status_code}"

        if delivered:
            outcome = AttemptOutcome.DELIVERED
            next_status = DeliveryStatus.DELIVERED
            next_attempt_at: float | None = None
        elif retryable and attempt_number < delivery.max_attempts:
            outcome = AttemptOutcome.RETRY
            next_status = DeliveryStatus.PENDING
            next_attempt_at = now + compute_retry_delay(attempt_number, self._settings, retry_after)
        else:
            outcome = AttemptOutcome.DEAD
            next_status = DeliveryStatus.DEAD
            next_attempt_at = None

        try:
            _, attempt = self._service.record_attempt(
                delivery.id,
                attempt_number=attempt_number,
                attempted_at=now,
                duration_ms=result.duration_ms,
                outcome=outcome,
                status_code=result.status_code,
                response_body=result.response_body,
                error=error_text,
                next_status=next_status,
                next_attempt_at=next_attempt_at,
            )
        except NotFoundError:
            return None
        return attempt

    def run_once(self, *, limit: int = 20, now: float | None = None) -> WorkerSummary:
        """Claim and process at most ``limit`` due deliveries."""
        current = float(self._clock()) if now is None else now
        claimed = self._service.claim_due_deliveries(
            now=current, limit=limit, lease_seconds=self._lease_seconds
        )
        processed = delivered = retrying = dead = 0
        for delivery in claimed:
            attempt = self.process_delivery(delivery, current)
            if attempt is None:
                continue
            processed += 1
            if attempt.outcome is AttemptOutcome.DELIVERED:
                delivered += 1
            elif attempt.outcome is AttemptOutcome.RETRY:
                retrying += 1
            else:
                dead += 1
        return WorkerSummary(processed=processed, delivered=delivered, retrying=retrying, dead=dead)

    def run_forever(
        self,
        *,
        poll_seconds: float = 1.0,
        limit: int = 20,
        stop: threading.Event | None = None,
    ) -> None:
        """Poll for due deliveries until ``stop`` is set (or forever when ``None``)."""
        while stop is None or not stop.is_set():
            summary = self.run_once(limit=limit)
            if summary.processed == 0:
                if stop is not None:
                    stop.wait(poll_seconds)
                else:
                    time.sleep(poll_seconds)
