"""End-to-end local demo for HookRelay (loopback receiver, fictional data)."""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from hookrelay.config import Settings
from hookrelay.demo_receiver import DemoReceiver
from hookrelay.models import AttemptOutcome, DeliveryStatus
from hookrelay.security import verify_signature
from hookrelay.service import HookRelayService
from hookrelay.worker import DeliveryWorker

PILOT_EVENT = {"invoice_id": "INV-1001", "amount_minor": 450000, "currency": "EUR"}
PILOT_KEY = "demo-invoice-1001"


def _run(db_path: str, out: Callable[[str], None]) -> None:
    settings = Settings(
        database_path=db_path,
        max_attempts=3,
        base_backoff_seconds=0.05,
        max_backoff_seconds=0.5,
        request_timeout_seconds=2.0,
    )
    with DemoReceiver() as receiver:
        out(f"Receiver listening at {receiver.url}")
        service = HookRelayService(settings)
        endpoint = service.register_endpoint(receiver.url, "Demo receiver", ["invoice.paid"])
        subscribed = ", ".join(endpoint.event_types or ()) or "all events"
        out(f"1. Endpoint registered: {endpoint.id} (subscribed to: {subscribed})")
        out(f"   Secret (returned only at creation): {endpoint.secret}")

        first = service.ingest_event("invoice.paid", PILOT_EVENT, idempotency_key=PILOT_KEY)
        out(
            f"2. Event ingested: {first.event.id}; deliveries created: "
            f"{len(first.deliveries)}; replayed: {first.replayed}"
        )
        if len(first.deliveries) != 1:
            raise RuntimeError("demo expected exactly one delivery")
        delivery_id = first.deliveries[0].id

        replay = service.ingest_event("invoice.paid", PILOT_EVENT, idempotency_key=PILOT_KEY)
        out(
            f"3. Replay with same Idempotency-Key: replayed={replay.replayed}; "
            f"same event={replay.event.id == first.event.id}; "
            f"new deliveries={len(replay.deliveries)}"
        )

        ignored = service.ingest_event("customer.created", {"customer_id": "CUS-7"})
        out(
            f"4. Unsubscribed event customer.created: deliveries created: {len(ignored.deliveries)}"
        )

        worker = DeliveryWorker(service)
        first_pass = worker.run_once(limit=10)
        scheduled = service.get_delivery(delivery_id)
        out(
            f"5. Worker pass 1: processed={first_pass.processed}, "
            f"delivered={first_pass.delivered}, retrying={first_pass.retrying}, "
            f"dead={first_pass.dead}"
        )
        out(
            f"   Delivery {scheduled.id}: status={scheduled.status.value}, "
            f"attempts={scheduled.attempt_count}, "
            f"last_status={scheduled.last_status_code}"
        )
        if scheduled.status is not DeliveryStatus.PENDING:
            raise RuntimeError("demo expected the delivery to be waiting for a retry")

        time.sleep(0.08)
        second_pass = worker.run_once(limit=10)
        final, attempts = service.get_delivery_detail(delivery_id)
        out(
            f"6. Worker pass 2: processed={second_pass.processed}, "
            f"delivered={second_pass.delivered}, retrying={second_pass.retrying}, "
            f"dead={second_pass.dead}"
        )
        out(
            f"   Delivery {final.id}: status={final.status.value}, "
            f"attempts={final.attempt_count}, replays={final.replays}"
        )

        requests = receiver.requests
        trail = ", ".join(f"{item.status_code}/{item.outcome.value}" for item in attempts)
        out(f"7. Receiver captured {len(requests)} POST(s); attempt trail: {trail}")
        if not requests:
            raise RuntimeError("demo receiver captured no requests")
        last = requests[-1]
        signature_header = last.header("X-HookRelay-Signature") or ""
        verified = verify_signature(endpoint.secret, last.body, signature_header, now=time.time())
        out(
            f"   Signature valid: {'yes' if verified else 'NO'}; "
            f"event header: {last.header('X-HookRelay-Event')}"
        )
        if (
            not verified
            or final.status is not DeliveryStatus.DELIVERED
            or [item.outcome for item in attempts]
            != [AttemptOutcome.RETRY, AttemptOutcome.DELIVERED]
        ):
            raise RuntimeError("demo verification failed")
        out("Demo completed: delivered after one retry with a valid HMAC signature.")


def run_demo(db_path: str | None = None, out: Callable[[str], None] = print) -> None:
    """Run the scripted demo against a loopback receiver and a fresh database."""
    if db_path is not None:
        target = Path(db_path)
        if target.exists():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        _run(str(target), out)
        return
    with tempfile.TemporaryDirectory(prefix="hookrelay-demo-") as tmp:
        _run(str(Path(tmp) / "demo.db"), out)
