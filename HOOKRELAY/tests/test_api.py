"""HTTP API tests for HookRelay (FastAPI TestClient)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from hookrelay import __version__
from hookrelay.app import create_app
from hookrelay.models import AttemptOutcome, DeliveryStatus
from hookrelay.service import HookRelayService


def _register(client: TestClient, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "url": "https://hooks.example.test/hook",
        "description": "Primary hook",
        "event_types": ["invoice.paid"],
    }
    payload.update(overrides)
    response = client.post("/endpoints", json=payload)
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def _ingest(
    client: TestClient,
    *,
    event_type: str = "invoice.paid",
    data: dict[str, Any] | None = None,
    key: str | None = None,
) -> Any:
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post(
        "/events",
        json={"type": event_type, "data": data if data is not None else {"invoice_id": "INV-1"}},
        headers=headers,
    )


def _service(client: TestClient) -> HookRelayService:
    service: HookRelayService = client.app.state.service  # type: ignore[attr-defined]
    return service


def test_health_and_openapi(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": __version__,
        "deliveries": {"PENDING": 0, "DELIVERED": 0, "DEAD": 0},
    }
    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "HookRelay"
    assert "/events" in schema["paths"]
    assert "/deliveries/{delivery_id}/replay" in schema["paths"]


def test_create_app_reads_settings_from_env(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "from-env.db"
    monkeypatch.setenv("HOOKRELAY_DB", str(db_path))
    app = create_app()
    assert app.state.settings.database_path == str(db_path)
    with TestClient(app) as test_client:
        assert test_client.get("/health").status_code == 200
    assert db_path.exists()


def test_endpoint_lifecycle(client: TestClient) -> None:
    created = _register(client, event_types=["invoice.paid", "invoice.paid"])
    assert created["id"].startswith("ep_")
    assert created["url"] == "https://hooks.example.test/hook"
    assert created["description"] == "Primary hook"
    assert created["event_types"] == ["invoice.paid"]
    assert created["active"] is True
    assert created["created_at"].endswith("Z")
    assert created["secret"].startswith("whsec_")

    fetched = client.get(f"/endpoints/{created['id']}")
    assert fetched.status_code == 200
    body = fetched.json()
    assert body == {key: value for key, value in created.items() if key != "secret"}

    listed = client.get("/endpoints")
    assert listed.status_code == 200
    assert listed.json() == [body]

    deleted = client.delete(f"/endpoints/{created['id']}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get("/endpoints").json() == []

    missing_get = client.get(f"/endpoints/{created['id']}")
    assert missing_get.status_code == 404
    assert missing_get.json() == {
        "error": {
            "code": "ENDPOINT_NOT_FOUND",
            "message": f"endpoint not found: {created['id']}",
        }
    }
    missing_delete = client.delete(f"/endpoints/{created['id']}")
    assert missing_delete.status_code == 404


def test_endpoint_creation_validation(client: TestClient) -> None:
    bad_url = client.post("/endpoints", json={"url": "ftp://example.test/hook"})
    assert bad_url.status_code == 422
    error = bad_url.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert "url" in error["message"]

    extra = client.post(
        "/endpoints", json={"url": "https://hooks.example.test/hook", "unknown": True}
    )
    assert extra.status_code == 422
    assert extra.json()["error"]["code"] == "VALIDATION_ERROR"

    empty_types = client.post(
        "/endpoints",
        json={"url": "https://hooks.example.test/hook", "event_types": []},
    )
    assert empty_types.status_code == 422
    assert "event_types" in empty_types.json()["error"]["message"]

    too_long = client.post(
        "/endpoints",
        json={"url": "https://hooks.example.test/hook", "description": "x" * 201},
    )
    assert too_long.status_code == 422


def test_event_ingest_idempotency_and_delivery_fanout(client: TestClient) -> None:
    invoice = _register(client, event_types=["invoice.paid"])
    _register(
        client,
        url="https://hooks.example.test/orders",
        description="Orders",
        event_types=["order.created"],
    )
    wildcard = _register(
        client,
        url="https://hooks.example.test/all",
        description="All",
        event_types=None,
    )

    first = _ingest(client, data={"amount_minor": 450000, "invoice_id": "INV-1001"}, key="k-1")
    assert first.status_code == 201
    body = first.json()
    assert body["id"].startswith("evt_")
    assert body["type"] == "invoice.paid"
    assert body["data"] == {"amount_minor": 450000, "invoice_id": "INV-1001"}
    assert body["idempotency_key"] == "k-1"
    assert body["replayed"] is False
    assert body["deliveries_created"] == 2
    assert body["created_at"].endswith("Z")

    replay = _ingest(client, data={"invoice_id": "INV-1001", "amount_minor": 450000}, key="k-1")
    assert replay.status_code == 200
    replay_body = replay.json()
    assert replay_body["id"] == body["id"]
    assert replay_body["replayed"] is True
    assert replay_body["deliveries_created"] == 0

    conflict = _ingest(client, data={"invoice_id": "INV-OTHER"}, key="k-1")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    other_type = client.post(
        "/events",
        json={"type": "order.created", "data": {"order_id": "ORD-1"}},
        headers={"Idempotency-Key": "k-1"},
    )
    assert other_type.status_code == 409

    no_key = _ingest(client, event_type="customer.created", data={})
    assert no_key.status_code == 201
    # The wildcard endpoint (event_types=null) receives every event type.
    assert no_key.json()["deliveries_created"] == 1
    assert no_key.json()["idempotency_key"] is None

    event_detail = client.get(f"/events/{body['id']}")
    assert event_detail.status_code == 200
    detail = event_detail.json()
    assert detail["id"] == body["id"]
    endpoint_ids = {item["endpoint_id"] for item in detail["deliveries"]}
    assert endpoint_ids == {invoice["id"], wildcard["id"]}
    for delivery in detail["deliveries"]:
        assert delivery["status"] == "PENDING"
        assert delivery["attempts"] == 0
        assert delivery["max_attempts"] == 3
        assert delivery["next_attempt_at"] is not None
        assert delivery["next_attempt_at"].endswith("Z")
        assert delivery["delivered_at"] is None


def test_event_ingest_validation(client: TestClient) -> None:
    cases = [
        {"type": "bad type", "data": {}},
        {"type": "invoice.paid", "data": ["not", "an", "object"]},
        {"type": "invoice.paid", "data": {}, "extra": 1},
        {"data": {}},
        {"type": "invoice.paid", "data": "nope"},
    ]
    for payload in cases:
        response = client.post("/events", json=payload)
        assert response.status_code == 422, payload
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    bad_key = _ingest(client, key="bad key")
    assert bad_key.status_code == 422
    long_key = _ingest(client, key="k" * 81)
    assert long_key.status_code == 422


def test_list_events_and_event_errors(client: TestClient) -> None:
    for index in range(3):
        response = _ingest(client, event_type="order.created", data={"index": index})
        assert response.status_code == 201

    listed = client.get("/events", params={"limit": 2})
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 2
    assert items[0]["data"] == {"index": 2}
    assert items[1]["data"] == {"index": 1}
    assert client.get("/events", params={"limit": 0}).status_code == 422
    assert client.get("/events", params={"limit": 101}).status_code == 422

    missing = client.get("/events/evt_missing")
    assert missing.status_code == 404
    assert missing.json()["error"] == {
        "code": "EVENT_NOT_FOUND",
        "message": "event not found: evt_missing",
    }


def test_list_deliveries_filters_and_detail(client: TestClient) -> None:
    endpoint = _register(client, event_types=None)
    event = _ingest(client, event_type="order.created").json()
    second = _ingest(client, event_type="order.created", data={"n": 2}).json()
    service = _service(client)

    event_deliveries = client.get(f"/events/{event['id']}").json()["deliveries"]
    delivery_id = event_deliveries[0]["id"]

    detail = client.get(f"/deliveries/{delivery_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["id"] == delivery_id
    assert body["event_id"] == event["id"]
    assert body["endpoint_id"] == endpoint["id"]
    assert body["status"] == "PENDING"
    assert body["attempt_history"] == []

    # Record one failed attempt so the delivery appears in DEAD/PENDING filters.
    service.record_attempt(
        delivery_id,
        attempt_number=1,
        attempted_at=service._now(),
        duration_ms=12,
        outcome=AttemptOutcome.DEAD,
        status_code=400,
        response_body="bad request",
        error="HTTP 400",
        next_status=DeliveryStatus.DEAD,
        next_attempt_at=None,
    )
    dead = client.get("/deliveries", params={"status": "DEAD"}).json()
    assert [item["id"] for item in dead] == [delivery_id]
    assert dead[0]["last_status_code"] == 400
    assert client.get("/deliveries", params={"status": "DELIVERED"}).json() == []
    assert len(client.get("/deliveries", params={"status": "PENDING"}).json()) == 1
    assert len(client.get("/deliveries", params={"event_id": second["id"]}).json()) == 1
    assert len(client.get("/deliveries", params={"limit": 1}).json()) == 1
    assert len(client.get("/deliveries").json()) == 2
    assert client.get("/deliveries", params={"status": "BOGUS"}).status_code == 422

    history = client.get(f"/deliveries/{delivery_id}").json()["attempt_history"]
    assert len(history) == 1
    assert history[0]["attempt_number"] == 1
    assert history[0]["outcome"] == "DEAD"
    assert history[0]["status_code"] == 400
    assert history[0]["response_body"] == "bad request"
    assert history[0]["error"] == "HTTP 400"
    assert history[0]["next_attempt_at"] is None
    assert history[0]["attempted_at"].endswith("Z")

    missing = client.get("/deliveries/dlv_missing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DELIVERY_NOT_FOUND"


def test_replay_endpoint(client: TestClient) -> None:
    endpoint = _register(client, event_types=None)
    event = _ingest(client, event_type="order.created").json()
    delivery = client.get(f"/events/{event['id']}").json()["deliveries"][0]
    delivery_id = delivery["id"]
    assert endpoint["id"] == delivery["endpoint_id"]

    pending = client.post(f"/deliveries/{delivery_id}/replay")
    assert pending.status_code == 409
    assert pending.json()["error"]["code"] == "DELIVERY_NOT_DEAD"

    service = _service(client)
    service.record_attempt(
        delivery_id,
        attempt_number=1,
        attempted_at=service._now(),
        duration_ms=8,
        outcome=AttemptOutcome.DEAD,
        status_code=404,
        response_body="missing",
        error="HTTP 404",
        next_status=DeliveryStatus.DEAD,
        next_attempt_at=None,
    )
    replayed = client.post(f"/deliveries/{delivery_id}/replay")
    assert replayed.status_code == 200
    body = replayed.json()
    assert body["status"] == "PENDING"
    assert body["attempts"] == 0
    assert body["replays"] == 1
    assert body["last_status_code"] is None
    assert body["delivered_at"] is None

    missing = client.post("/deliveries/dlv_missing/replay")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DELIVERY_NOT_FOUND"


def test_delete_endpoint_removes_its_deliveries(client: TestClient) -> None:
    endpoint = _register(client, event_types=None)
    event = _ingest(client, event_type="order.created").json()
    assert event["deliveries_created"] == 1
    assert client.delete(f"/endpoints/{endpoint['id']}").status_code == 204
    assert client.get("/deliveries").json() == []
    # The event remains queryable after its endpoint is deleted.
    remaining = client.get(f"/events/{event['id']}")
    assert remaining.status_code == 200
    assert remaining.json()["deliveries"] == []
    health = client.get("/health").json()
    assert health["deliveries"] == {"PENDING": 0, "DELIVERED": 0, "DEAD": 0}


def test_unknown_routes_and_methods_use_error_envelope(client: TestClient) -> None:
    unknown = client.get("/does-not-exist")
    assert unknown.status_code == 404
    assert unknown.json() == {"error": {"code": "NOT_FOUND", "message": "Not Found"}}

    wrong_method = client.post("/health")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "HTTP_ERROR"
