"""Domain records and enumerations shared by the service, worker and API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum


class DeliveryStatus(StrEnum):
    """Lifecycle of one event-to-endpoint delivery."""

    PENDING = "PENDING"
    DELIVERED = "DELIVERED"
    DEAD = "DEAD"


class AttemptOutcome(StrEnum):
    """Result of a single HTTP delivery attempt."""

    DELIVERED = "DELIVERED"
    RETRY = "RETRY"
    DEAD = "DEAD"


def iso_utc(timestamp: float | None) -> str | None:
    """Format a UNIX timestamp as an ISO-8601 UTC string with ``Z`` suffix."""
    if timestamp is None:
        return None
    return (
        datetime.fromtimestamp(timestamp, tz=UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


@dataclass(frozen=True)
class EndpointRecord:
    """A registered delivery target, including its signing secret."""

    id: str
    url: str
    description: str
    event_types: tuple[str, ...] | None
    secret: str
    active: bool
    created_at: float


@dataclass(frozen=True)
class EventRecord:
    """An ingested event together with its canonical JSON payload."""

    id: str
    event_type: str
    data_json: str
    payload_hash: str
    idempotency_key: str | None
    created_at: float


@dataclass(frozen=True)
class DeliveryRecord:
    """One delivery of an event to an endpoint."""

    id: str
    event_id: str
    endpoint_id: str
    status: DeliveryStatus
    attempt_count: int
    max_attempts: int
    next_attempt_at: float | None
    last_status_code: int | None
    last_error: str | None
    last_duration_ms: int | None
    replays: int
    created_at: float
    updated_at: float
    delivered_at: float | None


@dataclass(frozen=True)
class AttemptRecord:
    """Audit row for one HTTP attempt."""

    attempt_number: int
    attempted_at: float
    duration_ms: int
    outcome: AttemptOutcome
    status_code: int | None
    response_body: str | None
    error: str | None
    next_attempt_at: float | None


@dataclass(frozen=True)
class IngestResult:
    """Outcome of an event ingestion, including idempotent replays."""

    event: EventRecord
    deliveries: tuple[DeliveryRecord, ...]
    replayed: bool
