"""Application service: endpoints, event ingest, deliveries and replay."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from typing import Any
from urllib.parse import urlsplit

from hookrelay import repository
from hookrelay.config import Settings
from hookrelay.db import connect, transaction
from hookrelay.db import init_schema as initialize_schema
from hookrelay.errors import ConflictError, InvalidRequestError, NotFoundError, StorageError
from hookrelay.models import (
    AttemptOutcome,
    AttemptRecord,
    DeliveryRecord,
    DeliveryStatus,
    EndpointRecord,
    EventRecord,
    IngestResult,
)
from hookrelay.security import generate_secret

EVENT_TYPE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$"
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$"
_EVENT_TYPE_RE = re.compile(EVENT_TYPE_PATTERN)
_IDEMPOTENCY_KEY_RE = re.compile(IDEMPOTENCY_KEY_PATTERN)
MAX_EVENT_TYPES = 50
MAX_DESCRIPTION_CHARS = 200
MAX_URL_CHARS = 2048


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(12)}"


def validate_event_type(event_type: str) -> str:
    """Validate and return an event type name."""
    text = event_type.strip() if isinstance(event_type, str) else ""
    if not _EVENT_TYPE_RE.fullmatch(text):
        raise InvalidRequestError(
            "INVALID_EVENT_TYPE",
            "event type must be 1-80 characters of letters, digits and . _ : - "
            "and start with a letter or digit",
        )
    return text


def validate_idempotency_key(key: str) -> str:
    """Validate an ``Idempotency-Key`` value."""
    if not isinstance(key, str) or not _IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise InvalidRequestError(
            "INVALID_IDEMPOTENCY_KEY",
            "Idempotency-Key must be 1-80 characters of letters, digits and . _ : - "
            "and start with a letter or digit",
        )
    return key


def validate_url(url: str) -> str:
    """Validate an absolute HTTP(S) webhook target URL."""
    text = url.strip() if isinstance(url, str) else ""
    if len(text) > MAX_URL_CHARS:
        raise InvalidRequestError("INVALID_URL", f"url exceeds {MAX_URL_CHARS} characters")
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise InvalidRequestError("INVALID_URL", "url must be an absolute http:// or https:// URL")
    if parts.fragment:
        raise InvalidRequestError("INVALID_URL", "url must not contain a fragment")
    try:
        _ = parts.port
    except ValueError as exc:
        raise InvalidRequestError("INVALID_URL", "url contains an invalid port") from exc
    return text


def normalize_event_types(event_types: Sequence[str] | None) -> tuple[str, ...] | None:
    """Validate a subscription list; ``None`` means every event type."""
    if event_types is None:
        return None
    items = [validate_event_type(item) for item in event_types]
    if not items:
        raise InvalidRequestError(
            "INVALID_EVENT_TYPES",
            "event_types must be null (subscribe to every event) or a non-empty list",
        )
    if len(items) > MAX_EVENT_TYPES:
        raise InvalidRequestError(
            "INVALID_EVENT_TYPES", f"event_types accepts at most {MAX_EVENT_TYPES} entries"
        )
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return tuple(deduped)


def canonical_json(data: Mapping[str, Any]) -> str:
    """Serialise event data deterministically so signatures are reproducible."""
    try:
        return json.dumps(
            data,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise InvalidRequestError(
            "INVALID_PAYLOAD", f"event data must be a JSON object with finite values: {exc}"
        ) from exc


def _matches_subscription(endpoint: EndpointRecord, event_type: str) -> bool:
    return endpoint.event_types is None or event_type in endpoint.event_types


class HookRelayService:
    """High-level webhook operations backed by SQLite.

    Every public method opens its own short-lived connection, which keeps the
    service safe to use from FastAPI worker threads and from CLI processes.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self._clock = clock
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        return connect(self.settings.database_path)

    def _now(self) -> float:
        return float(self._clock())

    def init_schema(self) -> None:
        """Create the database schema if needed."""
        with closing(self._connect()) as conn:
            initialize_schema(conn)

    # ------------------------------------------------------------------ #
    # Endpoints
    # ------------------------------------------------------------------ #

    def register_endpoint(
        self,
        url: str,
        description: str = "",
        event_types: Sequence[str] | None = None,
    ) -> EndpointRecord:
        """Register a delivery target and return it including its signing secret."""
        clean_url = validate_url(url)
        clean_description = description.strip() if isinstance(description, str) else ""
        if len(clean_description) > MAX_DESCRIPTION_CHARS:
            raise InvalidRequestError(
                "INVALID_DESCRIPTION",
                f"description exceeds {MAX_DESCRIPTION_CHARS} characters",
            )
        subscription = normalize_event_types(event_types)
        record = EndpointRecord(
            id=_new_id("ep"),
            url=clean_url,
            description=clean_description,
            event_types=subscription,
            secret=generate_secret(),
            active=True,
            created_at=self._now(),
        )
        with closing(self._connect()) as conn:
            try:
                with transaction(conn):
                    repository.insert_endpoint(conn, record)
            except sqlite3.Error as exc:
                raise StorageError(
                    "ENDPOINT_STORE_FAILED", f"cannot store endpoint: {exc}"
                ) from exc
        return record

    def list_endpoints(self) -> list[EndpointRecord]:
        """Return every registered endpoint ordered by creation time."""
        with closing(self._connect()) as conn:
            try:
                return repository.list_endpoints(conn)
            except sqlite3.Error as exc:
                raise StorageError("ENDPOINT_READ_FAILED", f"cannot list endpoints: {exc}") from exc

    def get_endpoint(self, endpoint_id: str) -> EndpointRecord:
        """Return one endpoint or raise :class:`NotFoundError`."""
        with closing(self._connect()) as conn:
            try:
                endpoint = repository.get_endpoint(conn, endpoint_id)
            except sqlite3.Error as exc:
                raise StorageError("ENDPOINT_READ_FAILED", f"cannot read endpoint: {exc}") from exc
        if endpoint is None:
            raise NotFoundError("ENDPOINT_NOT_FOUND", f"endpoint not found: {endpoint_id}")
        return endpoint

    def delete_endpoint(self, endpoint_id: str) -> None:
        """Delete an endpoint and its deliveries (events are kept)."""
        with closing(self._connect()) as conn:
            try:
                with transaction(conn):
                    deleted = repository.delete_endpoint(conn, endpoint_id)
            except sqlite3.Error as exc:
                raise StorageError(
                    "ENDPOINT_DELETE_FAILED", f"cannot delete endpoint: {exc}"
                ) from exc
        if not deleted:
            raise NotFoundError("ENDPOINT_NOT_FOUND", f"endpoint not found: {endpoint_id}")

    # ------------------------------------------------------------------ #
    # Events and fan-out
    # ------------------------------------------------------------------ #

    @staticmethod
    def _replay_or_conflict(existing: EventRecord, payload_hash: str) -> IngestResult:
        if existing.payload_hash != payload_hash:
            raise ConflictError(
                "IDEMPOTENCY_KEY_REUSED",
                "Idempotency-Key was already used with a different event type or payload",
            )
        return IngestResult(event=existing, deliveries=(), replayed=True)

    def ingest_event(
        self,
        event_type: str,
        data: Mapping[str, Any],
        idempotency_key: str | None = None,
    ) -> IngestResult:
        """Store an event and fan it out to every matching active endpoint."""
        normalized_type = validate_event_type(event_type)
        key = None if idempotency_key is None else validate_idempotency_key(idempotency_key)
        if not isinstance(data, Mapping):
            raise InvalidRequestError("INVALID_PAYLOAD", "event data must be a JSON object")
        canonical = canonical_json(data)
        payload_hash = hashlib.sha256(f"{normalized_type}\n{canonical}".encode()).hexdigest()
        now = self._now()

        with closing(self._connect()) as conn:
            try:
                if key is not None:
                    existing = repository.get_event_by_idempotency_key(conn, key)
                    if existing is not None:
                        return self._replay_or_conflict(existing, payload_hash)
                event = EventRecord(
                    id=_new_id("evt"),
                    event_type=normalized_type,
                    data_json=canonical,
                    payload_hash=payload_hash,
                    idempotency_key=key,
                    created_at=now,
                )
                deliveries: list[DeliveryRecord] = []
                with transaction(conn):
                    repository.insert_event(conn, event)
                    for endpoint in repository.list_active_endpoints(conn):
                        if not _matches_subscription(endpoint, normalized_type):
                            continue
                        delivery = DeliveryRecord(
                            id=_new_id("dlv"),
                            event_id=event.id,
                            endpoint_id=endpoint.id,
                            status=DeliveryStatus.PENDING,
                            attempt_count=0,
                            max_attempts=self.settings.max_attempts,
                            next_attempt_at=now,
                            last_status_code=None,
                            last_error=None,
                            last_duration_ms=None,
                            replays=0,
                            created_at=now,
                            updated_at=now,
                            delivered_at=None,
                        )
                        repository.insert_delivery(conn, delivery)
                        deliveries.append(delivery)
                return IngestResult(event=event, deliveries=tuple(deliveries), replayed=False)
            except sqlite3.IntegrityError as exc:
                if key is not None:
                    existing = repository.get_event_by_idempotency_key(conn, key)
                    if existing is not None:
                        return self._replay_or_conflict(existing, payload_hash)
                raise StorageError("EVENT_STORE_FAILED", f"cannot store event: {exc}") from exc
            except sqlite3.Error as exc:
                raise StorageError("EVENT_STORE_FAILED", f"cannot store event: {exc}") from exc

    def get_event(self, event_id: str) -> EventRecord:
        """Return one event or raise :class:`NotFoundError`."""
        with closing(self._connect()) as conn:
            try:
                event = repository.get_event(conn, event_id)
            except sqlite3.Error as exc:
                raise StorageError("EVENT_READ_FAILED", f"cannot read event: {exc}") from exc
        if event is None:
            raise NotFoundError("EVENT_NOT_FOUND", f"event not found: {event_id}")
        return event

    def get_event_with_deliveries(self, event_id: str) -> tuple[EventRecord, list[DeliveryRecord]]:
        """Return an event together with all of its deliveries."""
        with closing(self._connect()) as conn:
            try:
                event = repository.get_event(conn, event_id)
                if event is None:
                    raise NotFoundError("EVENT_NOT_FOUND", f"event not found: {event_id}")
                deliveries = repository.list_deliveries_for_event(conn, event_id)
            except sqlite3.Error as exc:
                raise StorageError("EVENT_READ_FAILED", f"cannot read event: {exc}") from exc
        return event, deliveries

    def list_events(self, limit: int = 20) -> list[EventRecord]:
        """Return the most recent events first."""
        with closing(self._connect()) as conn:
            try:
                return repository.list_events(conn, limit)
            except sqlite3.Error as exc:
                raise StorageError("EVENT_READ_FAILED", f"cannot list events: {exc}") from exc

    # ------------------------------------------------------------------ #
    # Deliveries and attempts
    # ------------------------------------------------------------------ #

    def list_deliveries(
        self,
        *,
        status: DeliveryStatus | None = None,
        event_id: str | None = None,
        limit: int = 100,
    ) -> list[DeliveryRecord]:
        """List deliveries, optionally filtered by status or event."""
        with closing(self._connect()) as conn:
            try:
                return repository.list_deliveries(
                    conn, status=status, event_id=event_id, limit=limit
                )
            except sqlite3.Error as exc:
                raise StorageError(
                    "DELIVERY_READ_FAILED", f"cannot list deliveries: {exc}"
                ) from exc

    def get_delivery(self, delivery_id: str) -> DeliveryRecord:
        """Return one delivery or raise :class:`NotFoundError`."""
        with closing(self._connect()) as conn:
            try:
                delivery = repository.get_delivery(conn, delivery_id)
            except sqlite3.Error as exc:
                raise StorageError("DELIVERY_READ_FAILED", f"cannot read delivery: {exc}") from exc
        if delivery is None:
            raise NotFoundError("DELIVERY_NOT_FOUND", f"delivery not found: {delivery_id}")
        return delivery

    def get_delivery_detail(self, delivery_id: str) -> tuple[DeliveryRecord, list[AttemptRecord]]:
        """Return a delivery and its ordered attempt history."""
        with closing(self._connect()) as conn:
            try:
                delivery = repository.get_delivery(conn, delivery_id)
                if delivery is None:
                    raise NotFoundError("DELIVERY_NOT_FOUND", f"delivery not found: {delivery_id}")
                attempts = repository.list_attempts(conn, delivery_id)
            except sqlite3.Error as exc:
                raise StorageError("DELIVERY_READ_FAILED", f"cannot read delivery: {exc}") from exc
        return delivery, attempts

    def replay_delivery(self, delivery_id: str, *, now: float | None = None) -> DeliveryRecord:
        """Requeue a DEAD delivery from attempt 1, preserving its attempt history."""
        current = self._now() if now is None else now
        with closing(self._connect()) as conn:
            try:
                with transaction(conn):
                    delivery = repository.get_delivery(conn, delivery_id)
                    if delivery is None:
                        raise NotFoundError(
                            "DELIVERY_NOT_FOUND", f"delivery not found: {delivery_id}"
                        )
                    if delivery.status is not DeliveryStatus.DEAD:
                        raise ConflictError(
                            "DELIVERY_NOT_DEAD",
                            "only DEAD deliveries can be replayed "
                            f"(current status: {delivery.status.value})",
                        )
                    repository.reset_delivery_for_replay(conn, delivery_id, now=current)
                    updated = repository.get_delivery(conn, delivery_id)
                    if updated is None:  # pragma: no cover - defensive
                        raise StorageError(
                            "DELIVERY_REPLAY_FAILED", f"delivery disappeared: {delivery_id}"
                        )
                    return updated
            except sqlite3.Error as exc:
                raise StorageError(
                    "DELIVERY_REPLAY_FAILED", f"cannot replay delivery: {exc}"
                ) from exc

    def claim_due_deliveries(
        self,
        *,
        now: float,
        limit: int = 20,
        lease_seconds: float = 60.0,
    ) -> list[DeliveryRecord]:
        """Lease due PENDING deliveries for a worker."""
        with closing(self._connect()) as conn:
            try:
                with transaction(conn):
                    return repository.claim_due_deliveries(
                        conn, now=now, limit=limit, lease_seconds=lease_seconds
                    )
            except sqlite3.Error as exc:
                raise StorageError(
                    "DELIVERY_CLAIM_FAILED", f"cannot claim due deliveries: {exc}"
                ) from exc

    def record_attempt(
        self,
        delivery_id: str,
        *,
        attempt_number: int,
        attempted_at: float,
        duration_ms: int,
        outcome: AttemptOutcome,
        status_code: int | None,
        response_body: str | None,
        error: str | None,
        next_status: DeliveryStatus,
        next_attempt_at: float | None,
    ) -> tuple[DeliveryRecord, AttemptRecord]:
        """Persist one attempt and move the delivery to its next state atomically."""
        attempt = AttemptRecord(
            attempt_number=attempt_number,
            attempted_at=attempted_at,
            duration_ms=duration_ms,
            outcome=outcome,
            status_code=status_code,
            response_body=response_body,
            error=error,
            next_attempt_at=next_attempt_at,
        )
        with closing(self._connect()) as conn:
            try:
                with transaction(conn):
                    delivery = repository.get_delivery(conn, delivery_id)
                    if delivery is None:
                        raise NotFoundError(
                            "DELIVERY_NOT_FOUND", f"delivery not found: {delivery_id}"
                        )
                    repository.insert_attempt(conn, delivery_id, attempt)
                    repository.update_delivery_after_attempt(
                        conn,
                        delivery_id,
                        status=next_status,
                        attempt_count=attempt_number,
                        next_attempt_at=next_attempt_at,
                        last_status_code=status_code,
                        last_error=error,
                        last_duration_ms=duration_ms,
                        delivered_at=attempted_at
                        if next_status is DeliveryStatus.DELIVERED
                        else None,
                        updated_at=attempted_at,
                    )
                    updated = repository.get_delivery(conn, delivery_id)
                    if updated is None:  # pragma: no cover - defensive
                        raise StorageError(
                            "DELIVERY_UPDATE_FAILED", f"delivery disappeared: {delivery_id}"
                        )
                    return updated, attempt
            except sqlite3.Error as exc:
                raise StorageError(
                    "DELIVERY_UPDATE_FAILED", f"cannot record attempt: {exc}"
                ) from exc

    def delivery_counts(self) -> dict[str, int]:
        """Return the number of deliveries per status."""
        with closing(self._connect()) as conn:
            try:
                return repository.counts_by_status(conn)
            except sqlite3.Error as exc:
                raise StorageError(
                    "DELIVERY_READ_FAILED", f"cannot count deliveries: {exc}"
                ) from exc
