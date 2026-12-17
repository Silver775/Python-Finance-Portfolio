"""Pydantic request/response schemas for the HookRelay HTTP API."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from hookrelay.errors import InvalidRequestError
from hookrelay.models import (
    AttemptOutcome,
    AttemptRecord,
    DeliveryRecord,
    DeliveryStatus,
    EndpointRecord,
    EventRecord,
    IngestResult,
    iso_utc,
)
from hookrelay.service import (
    EVENT_TYPE_PATTERN,
    IDEMPOTENCY_KEY_PATTERN,
    normalize_event_types,
    validate_url,
)

__all__ = [
    "IDEMPOTENCY_KEY_PATTERN",
    "AttemptOut",
    "DeliveryDetailOut",
    "DeliveryOut",
    "EndpointCreate",
    "EndpointCreated",
    "EndpointOut",
    "EventCreate",
    "EventCreated",
    "EventDetailOut",
    "EventOut",
    "HealthOut",
]


class EndpointCreate(BaseModel):
    """Body for ``POST /endpoints``."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2048)
    description: str = Field(default="", max_length=200)
    event_types: list[str] | None = None

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        try:
            return validate_url(value)
        except InvalidRequestError as exc:
            raise ValueError(exc.message) from exc

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str) -> str:
        return value.strip()

    @field_validator("event_types")
    @classmethod
    def _check_event_types(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        try:
            normalized = normalize_event_types(value)
        except InvalidRequestError as exc:
            raise ValueError(exc.message) from exc
        return None if normalized is None else list(normalized)


class EndpointOut(BaseModel):
    """Public endpoint representation (never includes the signing secret)."""

    id: str
    url: str
    description: str
    event_types: list[str] | None
    active: bool
    created_at: str

    @classmethod
    def from_record(cls, record: EndpointRecord) -> EndpointOut:
        return cls(
            id=record.id,
            url=record.url,
            description=record.description,
            event_types=None if record.event_types is None else list(record.event_types),
            active=record.active,
            created_at=iso_utc(record.created_at) or "",
        )


class EndpointCreated(EndpointOut):
    """Endpoint representation returned once at creation time, including the secret."""

    secret: str

    @classmethod
    def from_record(cls, record: EndpointRecord) -> EndpointCreated:
        return cls(
            id=record.id,
            url=record.url,
            description=record.description,
            event_types=None if record.event_types is None else list(record.event_types),
            active=record.active,
            created_at=iso_utc(record.created_at) or "",
            secret=record.secret,
        )


class EventCreate(BaseModel):
    """Body for ``POST /events``."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(pattern=EVENT_TYPE_PATTERN, max_length=80)
    data: dict[str, Any] = Field(default_factory=dict)


class EventOut(BaseModel):
    """Stored event."""

    id: str
    type: str
    created_at: str
    idempotency_key: str | None
    data: dict[str, Any]

    @classmethod
    def from_record(cls, record: EventRecord) -> EventOut:
        data = json.loads(record.data_json)
        return cls(
            id=record.id,
            type=record.event_type,
            created_at=iso_utc(record.created_at) or "",
            idempotency_key=record.idempotency_key,
            data=data,
        )


class EventCreated(EventOut):
    """Result of an ingestion, including idempotent replay information."""

    replayed: bool
    deliveries_created: int

    @classmethod
    def from_ingest(cls, result: IngestResult) -> EventCreated:
        record = result.event
        data = json.loads(record.data_json)
        return cls(
            id=record.id,
            type=record.event_type,
            created_at=iso_utc(record.created_at) or "",
            idempotency_key=record.idempotency_key,
            data=data,
            replayed=result.replayed,
            deliveries_created=len(result.deliveries),
        )


class AttemptOut(BaseModel):
    """One attempt from a delivery's audit history."""

    attempt_number: int
    attempted_at: str
    duration_ms: int
    outcome: AttemptOutcome
    status_code: int | None
    response_body: str | None
    error: str | None
    next_attempt_at: str | None

    @classmethod
    def from_record(cls, record: AttemptRecord) -> AttemptOut:
        return cls(
            attempt_number=record.attempt_number,
            attempted_at=iso_utc(record.attempted_at) or "",
            duration_ms=record.duration_ms,
            outcome=record.outcome,
            status_code=record.status_code,
            response_body=record.response_body,
            error=record.error,
            next_attempt_at=iso_utc(record.next_attempt_at),
        )


class DeliveryOut(BaseModel):
    """Delivery state summary."""

    id: str
    event_id: str
    endpoint_id: str
    status: DeliveryStatus
    attempts: int
    max_attempts: int
    next_attempt_at: str | None
    last_status_code: int | None
    last_error: str | None
    last_duration_ms: int | None
    replays: int
    created_at: str
    updated_at: str
    delivered_at: str | None

    @classmethod
    def from_record(cls, record: DeliveryRecord) -> DeliveryOut:
        return cls(
            id=record.id,
            event_id=record.event_id,
            endpoint_id=record.endpoint_id,
            status=record.status,
            attempts=record.attempt_count,
            max_attempts=record.max_attempts,
            next_attempt_at=iso_utc(record.next_attempt_at),
            last_status_code=record.last_status_code,
            last_error=record.last_error,
            last_duration_ms=record.last_duration_ms,
            replays=record.replays,
            created_at=iso_utc(record.created_at) or "",
            updated_at=iso_utc(record.updated_at) or "",
            delivered_at=iso_utc(record.delivered_at),
        )


class DeliveryDetailOut(DeliveryOut):
    """Delivery state plus ordered attempt history."""

    attempt_history: list[AttemptOut]

    @classmethod
    def from_detail(
        cls, delivery: DeliveryRecord, attempts: list[AttemptRecord]
    ) -> DeliveryDetailOut:
        base = DeliveryOut.from_record(delivery)
        return cls(
            **base.model_dump(),
            attempt_history=[AttemptOut.from_record(item) for item in attempts],
        )


class EventDetailOut(EventOut):
    """Event plus its deliveries."""

    deliveries: list[DeliveryOut]

    @classmethod
    def from_detail(cls, event: EventRecord, deliveries: list[DeliveryRecord]) -> EventDetailOut:
        base = EventOut.from_record(event)
        return cls(
            **base.model_dump(),
            deliveries=[DeliveryOut.from_record(item) for item in deliveries],
        )


class HealthOut(BaseModel):
    """Health and delivery counters."""

    status: str
    version: str
    deliveries: dict[str, int]
