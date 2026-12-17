"""SQL persistence helpers for HookRelay (no business rules here)."""

from __future__ import annotations

import json
import sqlite3

from hookrelay.models import (
    AttemptOutcome,
    AttemptRecord,
    DeliveryRecord,
    DeliveryStatus,
    EndpointRecord,
    EventRecord,
)

# --------------------------------------------------------------------------- #
# Row mappers
# --------------------------------------------------------------------------- #


def _endpoint_from_row(row: sqlite3.Row) -> EndpointRecord:
    raw_types = row["event_types"]
    event_types: tuple[str, ...] | None
    if raw_types is None:
        event_types = None
    else:
        parsed = json.loads(str(raw_types))
        event_types = tuple(str(item) for item in parsed)
    return EndpointRecord(
        id=str(row["id"]),
        url=str(row["url"]),
        description=str(row["description"]),
        event_types=event_types,
        secret=str(row["secret"]),
        active=bool(row["active"]),
        created_at=float(row["created_at"]),
    )


def _event_from_row(row: sqlite3.Row) -> EventRecord:
    key = row["idempotency_key"]
    return EventRecord(
        id=str(row["id"]),
        event_type=str(row["event_type"]),
        data_json=str(row["data_json"]),
        payload_hash=str(row["payload_hash"]),
        idempotency_key=None if key is None else str(key),
        created_at=float(row["created_at"]),
    )


def _delivery_from_row(row: sqlite3.Row) -> DeliveryRecord:
    next_attempt = row["next_attempt_at"]
    last_code = row["last_status_code"]
    last_error = row["last_error"]
    last_duration = row["last_duration_ms"]
    delivered_at = row["delivered_at"]
    return DeliveryRecord(
        id=str(row["id"]),
        event_id=str(row["event_id"]),
        endpoint_id=str(row["endpoint_id"]),
        status=DeliveryStatus(str(row["status"])),
        attempt_count=int(row["attempt_count"]),
        max_attempts=int(row["max_attempts"]),
        next_attempt_at=None if next_attempt is None else float(next_attempt),
        last_status_code=None if last_code is None else int(last_code),
        last_error=None if last_error is None else str(last_error),
        last_duration_ms=None if last_duration is None else int(last_duration),
        replays=int(row["replays"]),
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
        delivered_at=None if delivered_at is None else float(delivered_at),
    )


def _attempt_from_row(row: sqlite3.Row) -> AttemptRecord:
    status_code = row["status_code"]
    response_body = row["response_body"]
    error = row["error"]
    next_attempt = row["next_attempt_at"]
    return AttemptRecord(
        attempt_number=int(row["attempt_number"]),
        attempted_at=float(row["attempted_at"]),
        duration_ms=int(row["duration_ms"]),
        outcome=AttemptOutcome(str(row["outcome"])),
        status_code=None if status_code is None else int(status_code),
        response_body=None if response_body is None else str(response_body),
        error=None if error is None else str(error),
        next_attempt_at=None if next_attempt is None else float(next_attempt),
    )


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #


def insert_endpoint(conn: sqlite3.Connection, record: EndpointRecord) -> None:
    event_types = None if record.event_types is None else json.dumps(list(record.event_types))
    conn.execute(
        "INSERT INTO endpoints (id, url, description, event_types, secret, active, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            record.id,
            record.url,
            record.description,
            event_types,
            record.secret,
            int(record.active),
            record.created_at,
        ),
    )


def get_endpoint(conn: sqlite3.Connection, endpoint_id: str) -> EndpointRecord | None:
    row = conn.execute("SELECT * FROM endpoints WHERE id = ?", (endpoint_id,)).fetchone()
    return None if row is None else _endpoint_from_row(row)


def list_endpoints(conn: sqlite3.Connection) -> list[EndpointRecord]:
    rows = conn.execute("SELECT * FROM endpoints ORDER BY created_at, rowid").fetchall()
    return [_endpoint_from_row(row) for row in rows]


def list_active_endpoints(conn: sqlite3.Connection) -> list[EndpointRecord]:
    rows = conn.execute(
        "SELECT * FROM endpoints WHERE active = 1 ORDER BY created_at, rowid"
    ).fetchall()
    return [_endpoint_from_row(row) for row in rows]


def delete_endpoint(conn: sqlite3.Connection, endpoint_id: str) -> bool:
    cursor = conn.execute("DELETE FROM endpoints WHERE id = ?", (endpoint_id,))
    return cursor.rowcount > 0


# --------------------------------------------------------------------------- #
# Events
# --------------------------------------------------------------------------- #


def insert_event(conn: sqlite3.Connection, record: EventRecord) -> None:
    conn.execute(
        "INSERT INTO events (id, event_type, data_json, payload_hash, idempotency_key, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            record.id,
            record.event_type,
            record.data_json,
            record.payload_hash,
            record.idempotency_key,
            record.created_at,
        ),
    )


def get_event(conn: sqlite3.Connection, event_id: str) -> EventRecord | None:
    row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    return None if row is None else _event_from_row(row)


def get_event_by_idempotency_key(
    conn: sqlite3.Connection, idempotency_key: str
) -> EventRecord | None:
    row = conn.execute(
        "SELECT * FROM events WHERE idempotency_key = ?", (idempotency_key,)
    ).fetchone()
    return None if row is None else _event_from_row(row)


def list_events(conn: sqlite3.Connection, limit: int) -> list[EventRecord]:
    rows = conn.execute(
        "SELECT * FROM events ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_event_from_row(row) for row in rows]


# --------------------------------------------------------------------------- #
# Deliveries
# --------------------------------------------------------------------------- #


def insert_delivery(conn: sqlite3.Connection, record: DeliveryRecord) -> None:
    conn.execute(
        "INSERT INTO deliveries (id, event_id, endpoint_id, status, attempt_count, "
        "max_attempts, next_attempt_at, last_status_code, last_error, last_duration_ms, "
        "replays, created_at, updated_at, delivered_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            record.id,
            record.event_id,
            record.endpoint_id,
            record.status.value,
            record.attempt_count,
            record.max_attempts,
            record.next_attempt_at,
            record.last_status_code,
            record.last_error,
            record.last_duration_ms,
            record.replays,
            record.created_at,
            record.updated_at,
            record.delivered_at,
        ),
    )


def get_delivery(conn: sqlite3.Connection, delivery_id: str) -> DeliveryRecord | None:
    row = conn.execute("SELECT * FROM deliveries WHERE id = ?", (delivery_id,)).fetchone()
    return None if row is None else _delivery_from_row(row)


def list_deliveries(
    conn: sqlite3.Connection,
    *,
    status: DeliveryStatus | None = None,
    event_id: str | None = None,
    limit: int = 100,
) -> list[DeliveryRecord]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("status = ?")
        params.append(status.value)
    if event_id is not None:
        clauses.append("event_id = ?")
        params.append(event_id)
    where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
    params.append(limit)
    rows = conn.execute(
        f"SELECT * FROM deliveries {where}ORDER BY created_at, rowid LIMIT ?", params
    ).fetchall()
    return [_delivery_from_row(row) for row in rows]


def list_deliveries_for_event(conn: sqlite3.Connection, event_id: str) -> list[DeliveryRecord]:
    rows = conn.execute(
        "SELECT * FROM deliveries WHERE event_id = ? ORDER BY created_at, rowid", (event_id,)
    ).fetchall()
    return [_delivery_from_row(row) for row in rows]


def claim_due_deliveries(
    conn: sqlite3.Connection,
    *,
    now: float,
    limit: int,
    lease_seconds: float,
) -> list[DeliveryRecord]:
    """Select due PENDING deliveries and lease them until ``now + lease_seconds``."""
    rows = conn.execute(
        "SELECT * FROM deliveries WHERE status = ? AND next_attempt_at IS NOT NULL "
        "AND next_attempt_at <= ? ORDER BY next_attempt_at, created_at, rowid LIMIT ?",
        (DeliveryStatus.PENDING.value, now, limit),
    ).fetchall()
    claimed = [_delivery_from_row(row) for row in rows]
    lease_until = now + lease_seconds
    for delivery in claimed:
        conn.execute(
            "UPDATE deliveries SET next_attempt_at = ? WHERE id = ? AND status = ?",
            (lease_until, delivery.id, DeliveryStatus.PENDING.value),
        )
    return claimed


def update_delivery_after_attempt(
    conn: sqlite3.Connection,
    delivery_id: str,
    *,
    status: DeliveryStatus,
    attempt_count: int,
    next_attempt_at: float | None,
    last_status_code: int | None,
    last_error: str | None,
    last_duration_ms: int | None,
    delivered_at: float | None,
    updated_at: float,
) -> None:
    conn.execute(
        "UPDATE deliveries SET status = ?, attempt_count = ?, next_attempt_at = ?, "
        "last_status_code = ?, last_error = ?, last_duration_ms = ?, delivered_at = ?, "
        "updated_at = ? WHERE id = ?",
        (
            status.value,
            attempt_count,
            next_attempt_at,
            last_status_code,
            last_error,
            last_duration_ms,
            delivered_at,
            updated_at,
            delivery_id,
        ),
    )


def reset_delivery_for_replay(conn: sqlite3.Connection, delivery_id: str, *, now: float) -> bool:
    cursor = conn.execute(
        "UPDATE deliveries SET status = ?, attempt_count = 0, next_attempt_at = ?, "
        "last_status_code = NULL, last_error = NULL, last_duration_ms = NULL, "
        "delivered_at = NULL, replays = replays + 1, updated_at = ? "
        "WHERE id = ? AND status = ?",
        (DeliveryStatus.PENDING.value, now, now, delivery_id, DeliveryStatus.DEAD.value),
    )
    return cursor.rowcount > 0


def counts_by_status(conn: sqlite3.Connection) -> dict[str, int]:
    result = {status.value: 0 for status in DeliveryStatus}
    rows = conn.execute("SELECT status, COUNT(*) AS total FROM deliveries GROUP BY status")
    for row in rows.fetchall():
        result[str(row["status"])] = int(row["total"])
    return result


# --------------------------------------------------------------------------- #
# Attempts
# --------------------------------------------------------------------------- #


def insert_attempt(conn: sqlite3.Connection, delivery_id: str, attempt: AttemptRecord) -> None:
    conn.execute(
        "INSERT INTO delivery_attempts (delivery_id, attempt_number, attempted_at, duration_ms, "
        "outcome, status_code, response_body, error, next_attempt_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            delivery_id,
            attempt.attempt_number,
            attempt.attempted_at,
            attempt.duration_ms,
            attempt.outcome.value,
            attempt.status_code,
            attempt.response_body,
            attempt.error,
            attempt.next_attempt_at,
        ),
    )


def list_attempts(conn: sqlite3.Connection, delivery_id: str) -> list[AttemptRecord]:
    rows = conn.execute(
        "SELECT * FROM delivery_attempts WHERE delivery_id = ? ORDER BY id", (delivery_id,)
    ).fetchall()
    return [_attempt_from_row(row) for row in rows]
