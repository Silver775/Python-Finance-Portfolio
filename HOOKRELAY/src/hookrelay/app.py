"""FastAPI application factory for HookRelay."""

from __future__ import annotations

from typing import Annotated

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from hookrelay import __version__
from hookrelay.config import Settings
from hookrelay.errors import HookRelayError
from hookrelay.models import DeliveryStatus
from hookrelay.schemas import (
    IDEMPOTENCY_KEY_PATTERN,
    DeliveryDetailOut,
    DeliveryOut,
    EndpointCreate,
    EndpointCreated,
    EndpointOut,
    EventCreate,
    EventCreated,
    EventDetailOut,
    EventOut,
    HealthOut,
)
from hookrelay.service import HookRelayService

ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    404: {"description": "Resource not found"},
    409: {"description": "State conflict"},
    422: {"description": "Validation error"},
}


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a HookRelay API application.

    The database schema is initialized immediately so the app can serve
    requests as soon as it starts.
    """
    resolved = settings if settings is not None else Settings.from_env()
    service = HookRelayService(resolved)

    app = FastAPI(
        title="HookRelay",
        version=__version__,
        description=(
            "Reliable webhook delivery: signed payloads, idempotent event ingest, "
            "exponential retries and dead-letter replay. Educational sample service."
        ),
    )
    app.state.settings = resolved
    app.state.service = service

    # ------------------------------------------------------------------ #
    # Error envelope
    # ------------------------------------------------------------------ #

    @app.exception_handler(HookRelayError)
    async def handle_domain_error(_request: Request, exc: HookRelayError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.get("loc", ()))
            detail = str(first.get("msg", "invalid request"))
            message = f"{location}: {detail}" if location else detail
        else:  # pragma: no cover - FastAPI always provides at least one error
            message = "invalid request"
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "VALIDATION_ERROR", "message": message}},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": str(exc.detail)}},
        )

    # ------------------------------------------------------------------ #
    # Health
    # ------------------------------------------------------------------ #

    @app.get("/health", response_model=HealthOut, tags=["system"])
    def health() -> HealthOut:
        return HealthOut(
            status="ok",
            version=__version__,
            deliveries=service.delivery_counts(),
        )

    # ------------------------------------------------------------------ #
    # Endpoints
    # ------------------------------------------------------------------ #

    @app.post(
        "/endpoints",
        response_model=EndpointCreated,
        status_code=201,
        tags=["endpoints"],
        responses=ERROR_RESPONSES,
    )
    def register_endpoint(payload: EndpointCreate) -> EndpointCreated:
        record = service.register_endpoint(payload.url, payload.description, payload.event_types)
        return EndpointCreated.from_record(record)

    @app.get("/endpoints", response_model=list[EndpointOut], tags=["endpoints"])
    def list_endpoints() -> list[EndpointOut]:
        return [EndpointOut.from_record(item) for item in service.list_endpoints()]

    @app.get(
        "/endpoints/{endpoint_id}",
        response_model=EndpointOut,
        tags=["endpoints"],
        responses=ERROR_RESPONSES,
    )
    def get_endpoint(endpoint_id: str) -> EndpointOut:
        return EndpointOut.from_record(service.get_endpoint(endpoint_id))

    @app.delete(
        "/endpoints/{endpoint_id}",
        status_code=204,
        tags=["endpoints"],
        responses=ERROR_RESPONSES,
    )
    def delete_endpoint(endpoint_id: str) -> Response:
        service.delete_endpoint(endpoint_id)
        return Response(status_code=204)

    # ------------------------------------------------------------------ #
    # Events
    # ------------------------------------------------------------------ #

    @app.post(
        "/events",
        response_model=EventCreated,
        status_code=201,
        tags=["events"],
        responses=ERROR_RESPONSES,
    )
    def ingest_event(
        payload: EventCreate,
        response: Response,
        idempotency_key: Annotated[
            str | None,
            Header(
                alias="Idempotency-Key",
                pattern=IDEMPOTENCY_KEY_PATTERN,
                min_length=1,
                max_length=80,
            ),
        ] = None,
    ) -> EventCreated:
        result = service.ingest_event(payload.type, payload.data, idempotency_key)
        if result.replayed:
            response.status_code = 200
        return EventCreated.from_ingest(result)

    @app.get("/events", response_model=list[EventOut], tags=["events"])
    def list_events(
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[EventOut]:
        return [EventOut.from_record(item) for item in service.list_events(limit)]

    @app.get(
        "/events/{event_id}",
        response_model=EventDetailOut,
        tags=["events"],
        responses=ERROR_RESPONSES,
    )
    def get_event(event_id: str) -> EventDetailOut:
        event, deliveries = service.get_event_with_deliveries(event_id)
        return EventDetailOut.from_detail(event, deliveries)

    # ------------------------------------------------------------------ #
    # Deliveries
    # ------------------------------------------------------------------ #

    @app.get("/deliveries", response_model=list[DeliveryOut], tags=["deliveries"])
    def list_deliveries(
        status: DeliveryStatus | None = None,
        event_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> list[DeliveryOut]:
        records = service.list_deliveries(status=status, event_id=event_id, limit=limit)
        return [DeliveryOut.from_record(item) for item in records]

    @app.get(
        "/deliveries/{delivery_id}",
        response_model=DeliveryDetailOut,
        tags=["deliveries"],
        responses=ERROR_RESPONSES,
    )
    def get_delivery(delivery_id: str) -> DeliveryDetailOut:
        delivery, attempts = service.get_delivery_detail(delivery_id)
        return DeliveryDetailOut.from_detail(delivery, attempts)

    @app.post(
        "/deliveries/{delivery_id}/replay",
        response_model=DeliveryOut,
        tags=["deliveries"],
        responses=ERROR_RESPONSES,
    )
    def replay_delivery(delivery_id: str) -> DeliveryOut:
        return DeliveryOut.from_record(service.replay_delivery(delivery_id))

    return app
