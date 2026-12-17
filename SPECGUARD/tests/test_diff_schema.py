from __future__ import annotations

from typing import Any

import pytest

from helpers import pairs, request_report, response_report, single
from specguard import Severity


def test_identical_schemas_have_no_changes() -> None:
    schema = {
        "type": "object",
        "required": ["id"],
        "properties": {
            "id": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
    }
    assert request_report(schema, schema).changes == ()
    assert response_report(schema, schema).changes == ()


@pytest.mark.parametrize(
    ("base", "rev", "code", "severity"),
    [
        (
            {"type": "string"},
            {"type": ["string", "integer"]},
            "REQUEST_TYPE_WIDENED",
            Severity.NON_BREAKING,
        ),
        (
            {"type": ["string", "integer"]},
            {"type": "string"},
            "REQUEST_TYPE_RESTRICTED",
            Severity.BREAKING,
        ),
        ({}, {"type": "string"}, "REQUEST_TYPE_RESTRICTED", Severity.BREAKING),
        ({"type": "string"}, {}, "REQUEST_TYPE_WIDENED", Severity.NON_BREAKING),
        (
            {"type": ["string", "integer"]},
            {"type": ["boolean", "integer"]},
            "REQUEST_TYPE_RESTRICTED",
            Severity.BREAKING,
        ),
    ],
)
def test_request_type_rules(
    base: dict[str, Any], rev: dict[str, Any], code: str, severity: Severity
) -> None:
    report = request_report(base, rev)
    found_code, found_severity, location, _ = single(report)
    assert (found_code, found_severity) == (code, severity)
    assert location.endswith(".requestBody.content.application/json.schema")


@pytest.mark.parametrize(
    ("base", "rev", "code", "severity"),
    [
        (
            {"type": "string"},
            {"type": ["string", "integer"]},
            "RESPONSE_TYPE_WIDENED",
            Severity.BREAKING,
        ),
        (
            {"type": ["string", "integer"]},
            {"type": "string"},
            "RESPONSE_TYPE_NARROWED",
            Severity.NON_BREAKING,
        ),
        ({}, {"type": "string"}, "RESPONSE_TYPE_NARROWED", Severity.NON_BREAKING),
        ({"type": "string"}, {}, "RESPONSE_TYPE_WIDENED", Severity.BREAKING),
        (
            {"type": ["string", "integer"]},
            {"type": ["string", "boolean"]},
            "RESPONSE_TYPE_WIDENED",
            Severity.BREAKING,
        ),
    ],
)
def test_response_type_rules(
    base: dict[str, Any], rev: dict[str, Any], code: str, severity: Severity
) -> None:
    report = response_report(base, rev)
    found_code, found_severity, location, _ = single(report)
    assert (found_code, found_severity) == (code, severity)
    assert location.endswith(".responses.200.content.application/json.schema")


def test_nullable_rules() -> None:
    assert single(request_report({"type": "string"}, {"type": "string", "nullable": True}))[
        0:2
    ] == (
        "NULLABLE_ADDED",
        Severity.NON_BREAKING,
    )
    assert single(request_report({"type": "string", "nullable": True}, {"type": "string"}))[
        0:2
    ] == (
        "REQUEST_NULLABLE_REMOVED",
        Severity.BREAKING,
    )
    assert single(response_report({"type": "string"}, {"type": "string", "nullable": True}))[
        0:2
    ] == (
        "RESPONSE_NULLABLE_ADDED",
        Severity.BREAKING,
    )
    assert single(response_report({"type": "string", "nullable": True}, {"type": "string"}))[
        0:2
    ] == (
        "NULLABLE_REMOVED",
        Severity.NON_BREAKING,
    )


def test_openapi_31_type_null_is_nullable_not_a_type_change() -> None:
    report = request_report({"type": ["string", "null"]}, {"type": "string"})
    code, severity, _, _ = single(report)
    assert (code, severity) == ("REQUEST_NULLABLE_REMOVED", Severity.BREAKING)

    report = request_report({"type": ["string", "null"]}, {"type": ["string"]})
    code, severity, _, _ = single(report)
    assert (code, severity) == ("REQUEST_NULLABLE_REMOVED", Severity.BREAKING)


@pytest.mark.parametrize(
    ("base", "rev", "code", "severity"),
    [
        ({}, {"format": "date"}, "REQUEST_FORMAT_CHANGED", Severity.BREAKING),
        ({"format": "int32"}, {}, "FORMAT_REMOVED", Severity.NON_BREAKING),
        ({"format": "int32"}, {"format": "int64"}, "REQUEST_FORMAT_CHANGED", Severity.BREAKING),
    ],
)
def test_request_format_rules(
    base: dict[str, Any], rev: dict[str, Any], code: str, severity: Severity
) -> None:
    assert single(request_report(base, rev))[0:2] == (code, severity)


@pytest.mark.parametrize(
    ("base", "rev", "code", "severity"),
    [
        ({}, {"format": "uuid"}, "FORMAT_ADDED", Severity.NON_BREAKING),
        ({"format": "uuid"}, {}, "RESPONSE_FORMAT_CHANGED", Severity.BREAKING),
        ({"format": "date"}, {"format": "date-time"}, "RESPONSE_FORMAT_CHANGED", Severity.BREAKING),
    ],
)
def test_response_format_rules(
    base: dict[str, Any], rev: dict[str, Any], code: str, severity: Severity
) -> None:
    assert single(response_report(base, rev))[0:2] == (code, severity)


@pytest.mark.parametrize(
    ("base", "rev", "expected"),
    [
        ({"enum": ["a", "b"]}, {"enum": ["a"]}, [("REQUEST_ENUM_VALUE_REMOVED", "BREAKING")]),
        ({"enum": ["a"]}, {"enum": ["a", "b"]}, [("REQUEST_ENUM_VALUE_ADDED", "NON_BREAKING")]),
        ({}, {"enum": ["a"]}, [("REQUEST_ENUM_RESTRICTED", "BREAKING")]),
        ({"enum": ["a"]}, {}, [("REQUEST_ENUM_RELAXED", "NON_BREAKING")]),
        (
            {"const": "v1"},
            {"const": "v2"},
            [
                ("REQUEST_ENUM_VALUE_REMOVED", "BREAKING"),
                ("REQUEST_ENUM_VALUE_ADDED", "NON_BREAKING"),
            ],
        ),
    ],
)
def test_request_enum_rules(
    base: dict[str, Any], rev: dict[str, Any], expected: list[tuple[str, str]]
) -> None:
    assert pairs(request_report(base, rev)) == expected


@pytest.mark.parametrize(
    ("base", "rev", "expected"),
    [
        ({"enum": ["a"]}, {"enum": ["a", "b"]}, [("RESPONSE_ENUM_VALUE_ADDED", "BREAKING")]),
        ({"enum": ["a", "b"]}, {"enum": ["a"]}, [("RESPONSE_ENUM_VALUE_REMOVED", "NON_BREAKING")]),
        ({}, {"enum": ["a"]}, [("RESPONSE_ENUM_RESTRICTED", "NON_BREAKING")]),
        ({"enum": ["a"]}, {}, [("RESPONSE_ENUM_RELAXED", "BREAKING")]),
        (
            {"const": "v1"},
            {"const": "v2"},
            [
                ("RESPONSE_ENUM_VALUE_REMOVED", "NON_BREAKING"),
                ("RESPONSE_ENUM_VALUE_ADDED", "BREAKING"),
            ],
        ),
    ],
)
def test_response_enum_rules(
    base: dict[str, Any], rev: dict[str, Any], expected: list[tuple[str, str]]
) -> None:
    assert pairs(response_report(base, rev)) == expected


def test_enum_message_shows_value() -> None:
    report = request_report({"enum": ["pending", "settled"]}, {"enum": ["pending"]})
    _, _, _, message = single(report)
    assert '"settled"' in message


def test_request_property_rules() -> None:
    base = {
        "type": "object",
        "required": ["id"],
        "properties": {"id": {"type": "string"}, "note": {"type": "string"}},
    }
    removed = request_report(
        base, {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}
    )
    code, severity, location, _ = single(removed)
    assert (code, severity) == ("REQUEST_PROPERTY_REMOVED", Severity.BREAKING)
    assert location.endswith(".properties.note")

    optional_added = request_report(
        base, {**base, "properties": {**base["properties"], "extra": {"type": "string"}}}
    )
    assert single(optional_added)[0:2] == ("REQUEST_PROPERTY_ADDED", Severity.NON_BREAKING)

    required_added = request_report(
        base,
        {
            "type": "object",
            "required": ["id", "extra"],
            "properties": {**base["properties"], "extra": {"type": "string"}},
        },
    )
    assert single(required_added)[0:2] == ("REQUEST_REQUIRED_PROPERTY_ADDED", Severity.BREAKING)

    became_required = request_report(
        base,
        {
            "type": "object",
            "required": ["id", "note"],
            "properties": base["properties"],
        },
    )
    code, severity, location, _ = single(became_required)
    assert (code, severity) == ("REQUEST_PROPERTY_BECAME_REQUIRED", Severity.BREAKING)
    assert location.endswith(".properties.note")

    became_optional = request_report(
        {**base, "required": ["id", "note"]},
        base,
    )
    assert single(became_optional)[0:2] == (
        "REQUEST_PROPERTY_BECAME_OPTIONAL",
        Severity.NON_BREAKING,
    )


def test_response_property_rules() -> None:
    base = {
        "type": "object",
        "required": ["id"],
        "properties": {"id": {"type": "string"}, "note": {"type": "string"}},
    }
    removed = response_report(
        base, {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}
    )
    code, severity, location, _ = single(removed)
    assert (code, severity) == ("RESPONSE_PROPERTY_REMOVED", Severity.BREAKING)
    assert location.endswith(".properties.note")

    added_optional = response_report(
        base, {**base, "properties": {**base["properties"], "extra": {"type": "string"}}}
    )
    code, severity, _, message = single(added_optional)
    assert (code, severity) == ("RESPONSE_PROPERTY_ADDED", Severity.BREAKING)
    assert "optional" in message

    added_required = response_report(
        base,
        {
            "type": "object",
            "required": ["id", "extra"],
            "properties": {**base["properties"], "extra": {"type": "string"}},
        },
    )
    code, severity, _, message = single(added_required)
    assert (code, severity) == ("RESPONSE_PROPERTY_ADDED", Severity.BREAKING)
    assert "required" in message

    became_required = response_report(
        base,
        {"type": "object", "required": ["id", "note"], "properties": base["properties"]},
    )
    assert single(became_required)[0:2] == (
        "RESPONSE_PROPERTY_BECAME_REQUIRED",
        Severity.NON_BREAKING,
    )

    became_optional = response_report({**base, "required": ["id", "note"]}, base)
    code, severity, location, _ = single(became_optional)
    assert (code, severity) == ("RESPONSE_REQUIRED_PROPERTY_BECAME_OPTIONAL", Severity.BREAKING)
    assert location.endswith(".properties.note")


def test_nested_property_schema_uses_direction_and_location() -> None:
    base = {"type": "object", "properties": {"status": {"type": "string", "enum": ["a", "b"]}}}
    rev = {"type": "object", "properties": {"status": {"type": "string", "enum": ["a"]}}}

    request = request_report(base, rev)
    code, severity, location, _ = single(request)
    assert (code, severity) == ("REQUEST_ENUM_VALUE_REMOVED", Severity.BREAKING)
    assert location.endswith(".schema.properties.status")

    response = response_report(base, rev)
    assert single(response)[0:2] == ("RESPONSE_ENUM_VALUE_REMOVED", Severity.NON_BREAKING)


def test_array_items_rules() -> None:
    widened_items = request_report(
        {"type": "array", "items": {"type": "string"}},
        {"type": "array", "items": {"type": ["string", "integer"]}},
    )
    code, severity, location, _ = single(widened_items)
    assert (code, severity) == ("REQUEST_TYPE_WIDENED", Severity.NON_BREAKING)
    assert location.endswith(".schema.items")

    request_removed = request_report(
        {"type": "array", "items": {"type": "string"}}, {"type": "array"}
    )
    assert single(request_removed)[0:2] == ("ARRAY_ITEMS_SCHEMA_REMOVED", Severity.NON_BREAKING)

    request_added = request_report(
        {"type": "array"}, {"type": "array", "items": {"type": "string"}}
    )
    assert single(request_added)[0:2] == ("ARRAY_ITEMS_SCHEMA_ADDED", Severity.BREAKING)

    response_removed = response_report(
        {"type": "array", "items": {"type": "string"}}, {"type": "array"}
    )
    assert single(response_removed)[0:2] == ("ARRAY_ITEMS_SCHEMA_REMOVED", Severity.BREAKING)

    response_added = response_report(
        {"type": "array"}, {"type": "array", "items": {"type": "string"}}
    )
    assert single(response_added)[0:2] == ("ARRAY_ITEMS_SCHEMA_ADDED", Severity.NON_BREAKING)


def test_one_of_and_any_of_structural_rules() -> None:
    a = {"type": "string"}
    b = {"type": "integer"}
    c = {"type": "boolean"}

    request_added = request_report({"oneOf": [a, b]}, {"oneOf": [b, a, c]})
    code, severity, location, _ = single(request_added)
    assert (code, severity) == ("REQUEST_OPTION_ADDED", Severity.NON_BREAKING)
    assert location.endswith(".schema.oneOf")

    request_removed = request_report({"anyOf": [a, b]}, {"anyOf": [a]})
    assert single(request_removed)[0:2] == ("REQUEST_OPTION_REMOVED", Severity.BREAKING)

    response_added = response_report({"oneOf": [a]}, {"oneOf": [a, b]})
    assert single(response_added)[0:2] == ("RESPONSE_OPTION_ADDED", Severity.BREAKING)

    response_removed = response_report({"anyOf": [a, b]}, {"anyOf": [b]})
    assert single(response_removed)[0:2] == ("RESPONSE_OPTION_REMOVED", Severity.NON_BREAKING)


def test_one_sided_composition_is_breaking() -> None:
    one_of = {"type": "string", "oneOf": [{"type": "string"}]}
    any_of = {"type": "string", "anyOf": [{"type": "string"}]}
    assert single(response_report({"type": "string"}, one_of))[0:2] == (
        "SCHEMA_COMPOSITION_CHANGED",
        Severity.BREAKING,
    )
    assert single(request_report(any_of, {"type": "string"}))[0:2] == (
        "SCHEMA_COMPOSITION_CHANGED",
        Severity.BREAKING,
    )


def test_refs_resolve_against_their_own_document() -> None:
    report = request_report(
        {"$ref": "#/components/schemas/Item"},
        {"$ref": "#/components/schemas/Item"},
        base_schemas={"Item": {"type": "string", "enum": ["a", "b"]}},
        rev_schemas={"Item": {"type": "string", "enum": ["a"]}},
    )
    assert pairs(report) == [("REQUEST_ENUM_VALUE_REMOVED", "BREAKING")]

    inline = request_report(
        {"type": "string", "enum": ["a", "b"]},
        {"$ref": "#/components/schemas/Item"},
        rev_schemas={"Item": {"type": "string", "enum": ["a"]}},
    )
    assert pairs(inline) == [("REQUEST_ENUM_VALUE_REMOVED", "BREAKING")]


def test_all_of_members_are_composed_per_document() -> None:
    base_schema = {
        "allOf": [
            {"$ref": "#/components/schemas/Base"},
            {"type": "object", "properties": {"extra": {"type": "string"}}},
        ]
    }
    rev_schema = {
        "allOf": [
            {"$ref": "#/components/schemas/Base"},
            {"type": "object", "properties": {"extra": {"type": "integer"}}},
        ]
    }
    report = response_report(
        base_schema,
        rev_schema,
        base_schemas={
            "Base": {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}
        },
        rev_schemas={
            "Base": {
                "type": "object",
                "required": ["id", "tenant"],
                "properties": {"id": {"type": "string"}, "tenant": {"type": "string"}},
            }
        },
    )
    codes = pairs(report)
    assert ("RESPONSE_PROPERTY_ADDED", "BREAKING") in codes
    assert any(
        change.code == "RESPONSE_TYPE_WIDENED" and "extra" in change.location
        for change in report.changes
    )


def test_recursive_schema_terminates_and_detects_changes() -> None:
    base_schemas = {
        "Node": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "child": {"$ref": "#/components/schemas/Node"},
            },
        }
    }
    rev_schemas = {
        "Node": {
            "type": "object",
            "properties": {
                "label": {"type": "string", "enum": ["x"]},
                "child": {"$ref": "#/components/schemas/Node"},
            },
        }
    }
    ref = {"$ref": "#/components/schemas/Node"}
    assert (
        request_report(ref, ref, base_schemas=base_schemas, rev_schemas=base_schemas).changes == ()
    )

    report = request_report(ref, ref, base_schemas=base_schemas, rev_schemas=rev_schemas)
    code, severity, location, _ = single(report)
    assert (code, severity) == ("REQUEST_ENUM_RESTRICTED", Severity.BREAKING)
    assert location.endswith(".schema.properties.label")


def test_identical_cyclic_all_of_markers_are_ignored() -> None:
    schemas = {
        "Loop": {
            "allOf": [
                {"type": "object", "properties": {"a": {"type": "string"}}},
                {"$ref": "#/components/schemas/Loop"},
            ]
        }
    }
    ref = {"$ref": "#/components/schemas/Loop"}
    assert response_report(ref, ref, base_schemas=schemas, rev_schemas=schemas).changes == ()
