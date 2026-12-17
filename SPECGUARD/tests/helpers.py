from __future__ import annotations

from typing import Any

from specguard import DiffReport, Severity, compare_specs


def document(
    paths: dict[str, Any] | None = None,
    schemas: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "openapi": "3.0.3",
        "info": {"title": "Test API", "version": "1.0.0"},
        "paths": paths if paths is not None else {},
        "components": {"schemas": schemas if schemas is not None else {}},
    }


def _request_operation(schema: Any) -> dict[str, Any]:
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": schema}},
        },
        "responses": {"204": {"description": "No content"}},
    }


def _response_operation(schema: Any) -> dict[str, Any]:
    return {
        "responses": {
            "200": {
                "description": "OK",
                "content": {"application/json": {"schema": schema}},
            }
        }
    }


def request_report(
    base_schema: Any,
    rev_schema: Any,
    *,
    base_schemas: dict[str, Any] | None = None,
    rev_schemas: dict[str, Any] | None = None,
) -> DiffReport:
    base = document({"/items": {"post": _request_operation(base_schema)}}, base_schemas)
    revision = document({"/items": {"post": _request_operation(rev_schema)}}, rev_schemas)
    return compare_specs(base, revision)


def response_report(
    base_schema: Any,
    rev_schema: Any,
    *,
    base_schemas: dict[str, Any] | None = None,
    rev_schemas: dict[str, Any] | None = None,
) -> DiffReport:
    base = document({"/items": {"get": _response_operation(base_schema)}}, base_schemas)
    revision = document({"/items": {"get": _response_operation(rev_schema)}}, rev_schemas)
    return compare_specs(base, revision)


def pairs(report: DiffReport) -> list[tuple[str, str]]:
    return [(item.code, item.severity.value) for item in report.changes]


def single(report: DiffReport) -> tuple[str, Severity, str, str]:
    assert len(report.changes) == 1, f"expected one change, got {pairs(report)}"
    change = report.changes[0]
    return change.code, change.severity, change.location, change.message
