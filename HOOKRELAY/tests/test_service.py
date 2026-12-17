"""Tests for the HookRelay application service and SQLite repository."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hookrelay import repository
from hookrelay.config import Settings
from hookrelay.db import connect, init_schema, transaction
from hookrelay.errors import (
    ConflictError,
    InvalidRequestError,
    NotFoundError,
    StorageError,
)
from hookrelay.models import AttemptOutcome, DeliveryStatus, EndpointRecord
from hookrelay.service import (
    HookRelayService,
    canonical_json,
    normalize_event_types,
    validate_event_type,
    validate_idempotency_key,
    validate_url,
)

if TYPE_CHECKING:
    from tests.conftest import FakeClock


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "value", ["invoice.paid", "payment_succeeded", "a", "A1", "x" * 80, "evt:v1-final"]
)
def test_validate_event_type_accepts_valid_names(value: str) -> None:
    assert validate_event_type(value) == value.strip()


@pytest.mark.parametrize(
    "value",
    ["", " ", "invoice paid", ".paid", "-paid", "x" * 81, "évent", "evt/paid", "a\nb"],
)
def test_validate_event_type_rejects_invalid_names(value: str) -> None:
    with pytest.raises(InvalidRequestError) as excinfo:
        validate_event_type(value)
    assert excinfo.value.code == "INVALID_EVENT_TYPE"
    assert excinfo.value.status_code == 422


def test_validate_event_type_rejects_non_string() -> None:
    with pytest.raises(InvalidRequestError):
        validate_event_type(None)  # type: ignore[arg-type]


def test_validate_idempotency_key() -> None:
    assert validate_idempotency_key("order-42_key:v1") == "order-42_key:v1"
    for bad in ["", "-bad", "with space", "x" * 81, "é"]:
        with pytest.raises(InvalidRequestError) as excinfo:
            validate_idempotency_key(bad)
        assert excinfo.value.code == "INVALID_IDEMPOTENCY_KEY"
    with pytest.raises(InvalidRequestError):
        validate_idempotency_key(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.example.test/path",
        "http://127.0.0.1:8080/hook?x=1",
        "HTTP://Example.TEST/",
    ],
)
def test_validate_url_accepts_absolute_http_urls(url: str) -> None:
    assert validate_url(f"  {url}  ") == url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "hooks.example.test/path",
        "ftp://example.test/hook",
        "https://",
        "https:///path",
        "https://example.test/#fragment",
        "https://example.test:notaport/hook",
        "https://example.test/" + "a" * 2048,
    ],
)
def test_validate_url_rejects_invalid_urls(url: str) -> None:
    with pytest.raises(InvalidRequestError) as excinfo:
        validate_url(url)
    assert excinfo.value.code == "INVALID_URL"


def test_validate_url_rejects_non_string() -> None:
    with pytest.raises(InvalidRequestError):
        validate_url(None)  # type: ignore[arg-type]


def test_normalize_event_types() -> None:
    assert normalize_event_types(None) is None
    assert normalize_event_types(["invoice.paid", "invoice.paid", "order.created"]) == (
        "invoice.paid",
        "order.created",
    )
    with pytest.raises(InvalidRequestError) as excinfo:
        normalize_event_types([])
    assert excinfo.value.code == "INVALID_EVENT_TYPES"
    with pytest.raises(InvalidRequestError, match="at most 50"):
        normalize_event_types([f"type.{index}" for index in range(51)])
    with pytest.raises(InvalidRequestError):
        normalize_event_types(["bad type"])


def test_canonical_json_is_deterministic() -> None:
    first = canonical_json({"b": 1, "a": {"d": [1, 2], "c": "ñ"}})
    second = canonical_json({"a": {"c": "ñ", "d": [1, 2]}, "b": 1})
    assert first == second
    assert first == '{"a":{"c":"ñ","d":[1,2]},"b":1}'
    with pytest.raises(InvalidRequestError) as excinfo:
        canonical_json({"bad": float("nan")})
    assert excinfo.value.code == "INVALID_PAYLOAD"


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #


def test_register_list_get_delete_endpoints(service: HookRelayService) -> None:
    endpoint = service.register_endpoint(
        "https://hooks.example.test/invoices",
        "  Invoice receiver  ",
        ["invoice.paid", "invoice.paid"],
    )
    assert endpoint.id.startswith("ep_")
    assert endpoint.description == "Invoice receiver"
    assert endpoint.event_types == ("invoice.paid",)
    assert endpoint.secret.startswith("whsec_")
    assert endpoint.active is True

    wildcard = service.register_endpoint("https://hooks.example.test/all")
    assert wildcard.event_types is None
    assert wildcard.description == ""

    listed = service.list_endpoints()
    assert [item.id for item in listed] == [endpoint.id, wildcard.id]
    assert service.get_endpoint(endpoint.id) == endpoint

    service.delete_endpoint(endpoint.id)
    assert [item.id for item in service.list_endpoints()] == [wildcard.id]
    with pytest.raises(NotFoundError) as excinfo:
        service.get_endpoint(endpoint.id)
    assert excinfo.value.code == "ENDPOINT_NOT_FOUND"
    with pytest.raises(NotFoundError):
        service.delete_endpoint(endpoint.id)


def test_register_endpoint_validation(service: HookRelayService) -> None:
    with pytest.raises(InvalidRequestError) as excinfo:
        service.register_endpoint("ftp://example.test/hook")
    assert excinfo.value.code == "INVALID_URL"
    with pytest.raises(InvalidRequestError) as excinfo:
        service.register_endpoint("https://example.test/hook", "d" * 201)
    assert excinfo.value.code == "INVALID_DESCRIPTION"
    with pytest.raises(InvalidRequestError):
        service.register_endpoint(
            "https://example.test/hook",
            None,
            ["bad type"],  # type: ignore[arg-type]
        )


# --------------------------------------------------------------------------- #
# Ingest and fan-out
# --------------------------------------------------------------------------- #


def test_ingest_fans_out_to_matching_endpoints(service: HookRelayService) -> None:
    invoice = service.register_endpoint(
        "https://hooks.example.test/invoices", "Invoices", ["invoice.paid"]
    )
    orders = service.register_endpoint(
        "https://hooks.example.test/orders", "Orders", ["order.created"]
    )
    wildcard = service.register_endpoint("https://hooks.example.test/all")
    inactive_id = service.register_endpoint(
        "https://hooks.example.test/inactive", "Inactive", ["invoice.paid"]
    ).id
    service.delete_endpoint(inactive_id)  # removed before the event arrives

    result = service.ingest_event("invoice.paid", {"invoice_id": "INV-1001", "total": 10})
    assert result.replayed is False
    assert result.event.id.startswith("evt_")
    assert result.event.event_type == "invoice.paid"
    assert result.event.data_json == '{"invoice_id":"INV-1001","total":10}'
    assert len(result.event.payload_hash) == 64
    assert result.event.idempotency_key is None

    delivered_to = {item.endpoint_id for item in result.deliveries}
    assert delivered_to == {invoice.id, wildcard.id}
    assert orders.id not in delivered_to
    for delivery in result.deliveries:
        assert delivery.status is DeliveryStatus.PENDING
        assert delivery.attempt_count == 0
        assert delivery.max_attempts == 3
        assert delivery.next_attempt_at == result.event.created_at
        assert delivery.replays == 0
        assert delivery.last_status_code is None
        assert delivery.delivered_at is None

    stored, deliveries = service.get_event_with_deliveries(result.event.id)
    assert stored == result.event
    assert [item.id for item in deliveries] == [item.id for item in result.deliveries]


def test_ingest_idempotency_replay_and_conflict(service: HookRelayService) -> None:
    endpoint = service.register_endpoint("https://hooks.example.test/hook")
    first = service.ingest_event("invoice.paid", {"invoice_id": "INV-1"}, idempotency_key="key-1")
    assert first.replayed is False
    assert len(first.deliveries) == 1

    # Same key, same canonical payload (different key order) -> replay.
    replay = service.ingest_event("invoice.paid", {"invoice_id": "INV-1"}, idempotency_key="key-1")
    assert replay.replayed is True
    assert replay.event.id == first.event.id
    assert replay.deliveries == ()
    assert len(service.list_deliveries(event_id=first.event.id)) == 1

    # Same key, different payload -> conflict.
    with pytest.raises(ConflictError) as excinfo:
        service.ingest_event("invoice.paid", {"invoice_id": "INV-2"}, idempotency_key="key-1")
    assert excinfo.value.code == "IDEMPOTENCY_KEY_REUSED"
    assert excinfo.value.status_code == 409

    # Same key, different event type -> conflict.
    with pytest.raises(ConflictError):
        service.ingest_event("order.created", {"invoice_id": "INV-1"}, idempotency_key="key-1")

    # A new key creates a new event.
    other = service.ingest_event("invoice.paid", {"invoice_id": "INV-1"}, idempotency_key="key-2")
    assert other.replayed is False
    assert other.event.id != first.event.id
    assert endpoint.id != other.event.id


def test_ingest_without_matching_endpoints_creates_no_deliveries(
    service: HookRelayService,
) -> None:
    result = service.ingest_event("order.created", {})
    assert result.deliveries == ()
    assert service.list_deliveries() == []
    assert service.delivery_counts() == {"PENDING": 0, "DELIVERED": 0, "DEAD": 0}


def test_ingest_validation_errors(service: HookRelayService) -> None:
    with pytest.raises(InvalidRequestError):
        service.ingest_event("bad type", {})
    with pytest.raises(InvalidRequestError):
        service.ingest_event("invoice.paid", {}, idempotency_key=" bad")
    with pytest.raises(InvalidRequestError) as excinfo:
        service.ingest_event("invoice.paid", ["not", "a", "mapping"])  # type: ignore[arg-type]
    assert excinfo.value.code == "INVALID_PAYLOAD"


def test_list_and_get_events(service: HookRelayService, clock: FakeClock) -> None:
    first = service.ingest_event("order.created", {"n": 1}).event
    clock.advance(5)
    second = service.ingest_event("order.created", {"n": 2}).event
    clock.advance(5)
    third = service.ingest_event("order.paid", {"n": 3}).event

    assert [item.id for item in service.list_events(limit=10)] == [
        third.id,
        second.id,
        first.id,
    ]
    assert [item.id for item in service.list_events(limit=2)] == [third.id, second.id]
    assert service.get_event(first.id) == first
    with pytest.raises(NotFoundError) as excinfo:
        service.get_event("evt_missing")
    assert excinfo.value.code == "EVENT_NOT_FOUND"
    with pytest.raises(NotFoundError):
        service.get_event_with_deliveries("evt_missing")


# --------------------------------------------------------------------------- #
# Deliveries, attempts and replay
# --------------------------------------------------------------------------- #


def _seed_delivery(service: HookRelayService, clock: FakeClock) -> str:
    service.register_endpoint("https://hooks.example.test/hook", "Hook")
    result = service.ingest_event("invoice.paid", {"invoice_id": "INV-1"})
    assert len(result.deliveries) == 1
    clock.advance(1)
    return result.deliveries[0].id


def test_claim_due_deliveries_respects_schedule_and_lease(
    service: HookRelayService, clock: FakeClock
) -> None:
    delivery_id = _seed_delivery(service, clock)
    created_at = clock.now - 1

    early = service.claim_due_deliveries(now=created_at - 1)
    assert early == []

    claimed = service.claim_due_deliveries(now=created_at, limit=10, lease_seconds=30)
    assert [item.id for item in claimed] == [delivery_id]
    # A second worker cannot claim the leased delivery.
    assert service.claim_due_deliveries(now=created_at + 1) == []
    # Once the lease expires the delivery becomes claimable again.
    reclaimed = service.claim_due_deliveries(now=created_at + 30, limit=10, lease_seconds=30)
    assert [item.id for item in reclaimed] == [delivery_id]


def test_record_attempt_retry_then_delivered(service: HookRelayService, clock: FakeClock) -> None:
    delivery_id = _seed_delivery(service, clock)
    now = clock.now

    updated, attempt = service.record_attempt(
        delivery_id,
        attempt_number=1,
        attempted_at=now,
        duration_ms=42,
        outcome=AttemptOutcome.RETRY,
        status_code=503,
        response_body='{"status":"temporary failure"}',
        error="HTTP 503",
        next_status=DeliveryStatus.PENDING,
        next_attempt_at=now + 2.0,
    )
    assert attempt.attempt_number == 1
    assert attempt.outcome is AttemptOutcome.RETRY
    assert updated.status is DeliveryStatus.PENDING
    assert updated.attempt_count == 1
    assert updated.next_attempt_at == now + 2.0
    assert updated.last_status_code == 503
    assert updated.last_error == "HTTP 503"
    assert updated.last_duration_ms == 42
    assert updated.delivered_at is None
    assert updated.updated_at == now

    delivered, final_attempt = service.record_attempt(
        delivery_id,
        attempt_number=2,
        attempted_at=now + 2.0,
        duration_ms=10,
        outcome=AttemptOutcome.DELIVERED,
        status_code=200,
        response_body='{"status":"accepted"}',
        error=None,
        next_status=DeliveryStatus.DELIVERED,
        next_attempt_at=None,
    )
    assert final_attempt.outcome is AttemptOutcome.DELIVERED
    assert delivered.status is DeliveryStatus.DELIVERED
    assert delivered.attempt_count == 2
    assert delivered.next_attempt_at is None
    assert delivered.last_status_code == 200
    assert delivered.last_error is None
    assert delivered.delivered_at == now + 2.0

    detail, attempts = service.get_delivery_detail(delivery_id)
    assert detail == delivered
    assert [item.attempt_number for item in attempts] == [1, 2]
    assert [item.outcome for item in attempts] == [
        AttemptOutcome.RETRY,
        AttemptOutcome.DELIVERED,
    ]


def test_record_attempt_missing_delivery(service: HookRelayService) -> None:
    with pytest.raises(NotFoundError):
        service.record_attempt(
            "dlv_missing",
            attempt_number=1,
            attempted_at=1.0,
            duration_ms=1,
            outcome=AttemptOutcome.DEAD,
            status_code=400,
            response_body=None,
            error="HTTP 400",
            next_status=DeliveryStatus.DEAD,
            next_attempt_at=None,
        )


def test_list_deliveries_filters(service: HookRelayService, clock: FakeClock) -> None:
    first_id = _seed_delivery(service, clock)
    service.register_endpoint("https://hooks.example.test/second", "Second")
    second_event = service.ingest_event("order.created", {"order_id": "ORD-1"})
    clock.advance(1)
    service.register_endpoint("https://hooks.example.test/third", "Third")
    third_event = service.ingest_event("order.created", {"order_id": "ORD-2"})

    # Mark the seeded delivery dead.
    service.record_attempt(
        first_id,
        attempt_number=1,
        attempted_at=clock.now,
        duration_ms=5,
        outcome=AttemptOutcome.DEAD,
        status_code=400,
        response_body="bad request",
        error="HTTP 400",
        next_status=DeliveryStatus.DEAD,
        next_attempt_at=None,
    )

    all_items = service.list_deliveries()
    assert len(all_items) == 6
    assert [item.id for item in service.list_deliveries(status=DeliveryStatus.DEAD)] == [first_id]
    assert len(service.list_deliveries(status=DeliveryStatus.PENDING)) == 5
    event_deliveries = service.list_deliveries(event_id=second_event.event.id)
    assert len(event_deliveries) == 2
    assert all(item.event_id == second_event.event.id for item in event_deliveries)
    assert len(service.list_deliveries(limit=1)) == 1
    assert service.list_deliveries(status=DeliveryStatus.DELIVERED) == []
    assert len(service.list_deliveries(event_id=third_event.event.id)) == 3
    assert service.delivery_counts() == {"PENDING": 5, "DELIVERED": 0, "DEAD": 1}


def test_get_delivery_missing(service: HookRelayService) -> None:
    with pytest.raises(NotFoundError) as excinfo:
        service.get_delivery("dlv_missing")
    assert excinfo.value.code == "DELIVERY_NOT_FOUND"
    with pytest.raises(NotFoundError):
        service.get_delivery_detail("dlv_missing")


def test_replay_only_dead_deliveries(service: HookRelayService, clock: FakeClock) -> None:
    delivery_id = _seed_delivery(service, clock)

    with pytest.raises(ConflictError) as excinfo:
        service.replay_delivery(delivery_id)
    assert excinfo.value.code == "DELIVERY_NOT_DEAD"
    with pytest.raises(NotFoundError):
        service.replay_delivery("dlv_missing")

    service.record_attempt(
        delivery_id,
        attempt_number=1,
        attempted_at=clock.now,
        duration_ms=5,
        outcome=AttemptOutcome.DEAD,
        status_code=410,
        response_body="gone",
        error="HTTP 410",
        next_status=DeliveryStatus.DEAD,
        next_attempt_at=None,
    )
    clock.advance(10)
    replayed = service.replay_delivery(delivery_id)
    assert replayed.status is DeliveryStatus.PENDING
    assert replayed.attempt_count == 0
    assert replayed.next_attempt_at == clock.now
    assert replayed.replays == 1
    assert replayed.last_status_code is None
    assert replayed.last_error is None
    assert replayed.last_duration_ms is None
    assert replayed.delivered_at is None
    assert replayed.updated_at == clock.now
    # The audit trail is preserved across replays.
    _, attempts = service.get_delivery_detail(delivery_id)
    assert len(attempts) == 1
    assert attempts[0].outcome is AttemptOutcome.DEAD


def test_deleting_endpoint_cascades_deliveries_but_keeps_events(
    service: HookRelayService, clock: FakeClock
) -> None:
    delivery_id = _seed_delivery(service, clock)
    delivery = service.get_delivery(delivery_id)
    service.delete_endpoint(delivery.endpoint_id)
    assert service.list_deliveries() == []
    assert service.get_event(delivery.event_id).id == delivery.event_id


# --------------------------------------------------------------------------- #
# Database helpers and error mapping
# --------------------------------------------------------------------------- #


def test_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    db_path = tmp_path / "tx.db"
    conn = connect(db_path)
    try:
        init_schema(conn)
        with pytest.raises(RuntimeError), transaction(conn):
            conn.execute(
                "INSERT INTO endpoints (id, url, description, secret, active, created_at) "
                "VALUES ('ep_x', 'https://x.test', '', 's', 1, 1)"
            )
            raise RuntimeError("boom")
        assert conn.execute("SELECT COUNT(*) FROM endpoints").fetchone()[0] == 0
        # Initializing twice is a no-op.
        init_schema(conn)
    finally:
        conn.close()


def test_schema_version_mismatch_is_reported(tmp_path: Path) -> None:
    db_path = tmp_path / "future.db"
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA user_version = 99")
        with pytest.raises(StorageError) as excinfo:
            init_schema(conn)
        assert excinfo.value.code == "SCHEMA_VERSION_UNSUPPORTED"
    finally:
        conn.close()


def test_connect_to_directory_fails_with_storage_error(tmp_path: Path) -> None:
    with pytest.raises(StorageError) as excinfo:
        connect(tmp_path)
    assert excinfo.value.code == "DATABASE_OPEN_FAILED"


def test_storage_errors_are_wrapped(tmp_path: Path) -> None:
    settings = Settings(database_path=str(tmp_path / "broken.db"))
    service = HookRelayService(settings)
    conn = connect(settings.database_path)
    conn.execute("DROP TABLE deliveries")
    conn.execute("DROP TABLE delivery_attempts")
    conn.execute("DROP TABLE endpoints")
    conn.execute("DROP TABLE events")
    conn.close()
    with pytest.raises(StorageError) as excinfo:
        service.list_deliveries()
    assert excinfo.value.code == "DELIVERY_READ_FAILED"
    with pytest.raises(StorageError) as excinfo:
        service.get_delivery("dlv_x")
    assert excinfo.value.code == "DELIVERY_READ_FAILED"
    with pytest.raises(StorageError):
        service.get_delivery_detail("dlv_x")
    with pytest.raises(StorageError):
        service.replay_delivery("dlv_x")
    with pytest.raises(StorageError):
        service.claim_due_deliveries(now=1.0)
    with pytest.raises(StorageError):
        service.delivery_counts()
    with pytest.raises(StorageError) as excinfo:
        service.register_endpoint("https://hooks.example.test/hook")
    assert excinfo.value.code == "ENDPOINT_STORE_FAILED"
    with pytest.raises(StorageError) as excinfo:
        service.list_endpoints()
    assert excinfo.value.code == "ENDPOINT_READ_FAILED"
    with pytest.raises(StorageError) as excinfo:
        service.get_endpoint("ep_x")
    assert excinfo.value.code == "ENDPOINT_READ_FAILED"
    with pytest.raises(StorageError) as excinfo:
        service.delete_endpoint("ep_x")
    assert excinfo.value.code == "ENDPOINT_DELETE_FAILED"
    with pytest.raises(StorageError) as excinfo:
        service.list_events()
    assert excinfo.value.code == "EVENT_READ_FAILED"
    with pytest.raises(StorageError):
        service.get_event("evt_x")
    with pytest.raises(StorageError):
        service.get_event_with_deliveries("evt_x")
    with pytest.raises(StorageError) as excinfo:
        service.ingest_event("invoice.paid", {})
    assert excinfo.value.code == "EVENT_STORE_FAILED"
    with pytest.raises(StorageError):
        service.ingest_event("invoice.paid", {}, idempotency_key="key")


def test_repository_row_mapping_roundtrip(tmp_path: Path) -> None:
    conn = connect(tmp_path / "repo.db")
    try:
        init_schema(conn)
        record = EndpointRecord(
            id="ep_1",
            url="https://hooks.example.test/hook",
            description="d",
            event_types=("invoice.paid",),
            secret="whsec_x",
            active=True,
            created_at=1.0,
        )
        with transaction(conn):
            repository.insert_endpoint(conn, record)
            loaded = repository.get_endpoint(conn, "ep_1")
            assert loaded == record
            assert repository.get_endpoint(conn, "ep_missing") is None
            assert repository.list_active_endpoints(conn) == [record]
            assert repository.list_endpoints(conn) == [record]
    finally:
        conn.close()
