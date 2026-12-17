from __future__ import annotations

from typing import Any

from helpers import document, pairs
from specguard import compare_specs


def ok_op() -> dict[str, Any]:
    return {"responses": {"200": {"description": "OK"}}}


def test_path_and_operation_lifecycle() -> None:
    base = document(
        {
            "/a": {"get": ok_op(), "post": ok_op()},
            "/old": {"get": ok_op()},
        }
    )
    revision = document(
        {
            "/a": {"get": ok_op(), "put": ok_op()},
            "/new": {"post": ok_op()},
        }
    )
    report = compare_specs(base, revision)
    assert [(item.code, item.severity.value, item.location) for item in report.changes] == [
        ("OPERATION_REMOVED", "BREAKING", "paths./a.post"),
        ("OPERATION_ADDED", "NON_BREAKING", "paths./a.put"),
        ("PATH_ADDED", "NON_BREAKING", "paths./new"),
        ("PATH_REMOVED", "BREAKING", "paths./old"),
    ]
    assert [item.code for item in report.breaking] == ["OPERATION_REMOVED", "PATH_REMOVED"]
    assert [item.code for item in report.non_breaking] == ["OPERATION_ADDED", "PATH_ADDED"]
    assert compare_specs(base, base).changes == ()


def test_parameters_lifecycle_and_schema_direction() -> None:
    base_op = ok_op()
    base_op["parameters"] = [
        {
            "name": "limit",
            "in": "query",
            "required": False,
            "schema": {"type": "integer", "format": "int32"},
        },
        {"name": "legacy", "in": "query", "schema": {"type": "string"}},
        {"name": "tag", "in": "query", "schema": {"type": "string"}},
        {"name": "id", "in": "header", "required": True, "schema": {"type": "string"}},
    ]
    rev_op = ok_op()
    rev_op["parameters"] = [
        {
            "name": "limit",
            "in": "query",
            "required": True,
            "schema": {"type": "integer", "format": "int64"},
        },
        {"name": "tag", "in": "query", "schema": {"type": "string", "enum": ["a"]}},
        {"name": "id", "in": "header", "required": False, "schema": {"type": "string"}},
        {"name": "cursor", "in": "query", "schema": {"type": "string"}},
        {"name": "tenant", "in": "query", "required": True, "schema": {"type": "string"}},
    ]
    report = compare_specs(
        document({"/items": {"get": base_op}}),
        document({"/items": {"get": rev_op}}),
    )
    assert [(item.code, item.severity.value, item.location) for item in report.changes] == [
        (
            "PARAMETER_BECAME_OPTIONAL",
            "NON_BREAKING",
            "paths./items.get.parameters.header.id",
        ),
        ("OPTIONAL_PARAMETER_ADDED", "NON_BREAKING", "paths./items.get.parameters.query.cursor"),
        ("PARAMETER_REMOVED", "BREAKING", "paths./items.get.parameters.query.legacy"),
        ("PARAMETER_BECAME_REQUIRED", "BREAKING", "paths./items.get.parameters.query.limit"),
        (
            "REQUEST_FORMAT_CHANGED",
            "BREAKING",
            "paths./items.get.parameters.query.limit.schema",
        ),
        (
            "REQUEST_ENUM_RESTRICTED",
            "BREAKING",
            "paths./items.get.parameters.query.tag.schema",
        ),
        ("REQUIRED_PARAMETER_ADDED", "BREAKING", "paths./items.get.parameters.query.tenant"),
    ]


def test_path_level_parameters_and_reference_resolution() -> None:
    def make(
        page_size_enum: list[int],
        *,
        path_tenant: bool = True,
        override_tenant: bool = True,
        path_trace: bool = False,
    ) -> dict[str, Any]:
        path_params: list[dict[str, Any]] = [
            {"name": "paymentId", "in": "path", "required": True, "schema": {"type": "string"}}
        ]
        if path_tenant:
            path_params.append({"name": "tenant", "in": "header", "schema": {"type": "string"}})
        if path_trace:
            path_params.append({"name": "x-trace", "in": "header", "schema": {"type": "string"}})
        op_params: list[dict[str, Any]] = [{"$ref": "#/components/parameters/PageSize"}]
        if override_tenant:
            op_params.append(
                {
                    "name": "tenant",
                    "in": "header",
                    "required": False,
                    "schema": {"type": "string"},
                }
            )
        return {
            "openapi": "3.0.3",
            "info": {"title": "Test", "version": "1"},
            "paths": {
                "/payments/{paymentId}": {
                    "parameters": path_params,
                    "get": {
                        "parameters": op_params,
                        "responses": {"200": {"description": "OK"}},
                    },
                }
            },
            "components": {
                "parameters": {
                    "PageSize": {
                        "name": "pageSize",
                        "in": "query",
                        "schema": {"type": "integer", "enum": page_size_enum},
                    }
                }
            },
        }

    report = compare_specs(
        make([10, 20]),
        make([10, 20, 50], path_tenant=False, override_tenant=False, path_trace=True),
    )
    assert [(item.code, item.severity.value, item.location) for item in report.changes] == [
        (
            "PARAMETER_REMOVED",
            "BREAKING",
            "paths./payments/{paymentId}.get.parameters.header.tenant",
        ),
        (
            "OPTIONAL_PARAMETER_ADDED",
            "NON_BREAKING",
            "paths./payments/{paymentId}.get.parameters.header.x-trace",
        ),
        (
            "REQUEST_ENUM_VALUE_ADDED",
            "NON_BREAKING",
            "paths./payments/{paymentId}.get.parameters.query.pageSize.schema",
        ),
    ]

    # The operation-level parameter masks the removal of the path-level one.
    overridden = compare_specs(
        make([10], path_tenant=True, override_tenant=True, path_trace=True),
        make([10], path_tenant=False, override_tenant=True, path_trace=True),
    )
    assert overridden.changes == ()

    # Removing an unoverridden path-level parameter is breaking.
    removed = compare_specs(
        make([10], path_tenant=True, override_tenant=False),
        make([10], path_tenant=False, override_tenant=False),
    )
    assert pairs(removed) == [("PARAMETER_REMOVED", "BREAKING")]
    assert removed.changes[0].location == (
        "paths./payments/{paymentId}.get.parameters.header.tenant"
    )


def test_malformed_parameter_entries_are_ignored() -> None:
    base_op = ok_op()
    base_op["parameters"] = ["nope", {"name": "only-name", "in": "query"}, {"in": "query"}]
    assert (
        compare_specs(
            document({"/a": {"get": base_op}}), document({"/a": {"get": base_op}})
        ).changes
        == ()
    )


def test_request_body_lifecycle() -> None:
    without_body = {"responses": {"204": {"description": "No content"}}}

    def with_body(
        required: bool | None, *, content: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "content": content
            if content is not None
            else {"application/json": {"schema": {"type": "object"}}}
        }
        if required is not None:
            body["required"] = required
        return {"requestBody": body, "responses": {"204": {"description": "No content"}}}

    base = document({"/items": {"post": without_body}})
    added_required = compare_specs(base, document({"/items": {"post": with_body(True)}}))
    assert pairs(added_required) == [("REQUEST_BODY_ADDED", "BREAKING")]
    assert added_required.changes[0].location == "paths./items.post.requestBody"

    added_optional = compare_specs(base, document({"/items": {"post": with_body(None)}}))
    assert pairs(added_optional) == [("REQUEST_BODY_ADDED", "NON_BREAKING")]

    removed = compare_specs(document({"/items": {"post": with_body(True)}}), base)
    assert pairs(removed) == [("REQUEST_BODY_REMOVED", "BREAKING")]

    became_optional = compare_specs(
        document({"/items": {"post": with_body(True)}}),
        document({"/items": {"post": with_body(False)}}),
    )
    assert pairs(became_optional) == [("REQUEST_BODY_BECAME_OPTIONAL", "NON_BREAKING")]

    became_required = compare_specs(
        document({"/items": {"post": with_body(False)}}),
        document({"/items": {"post": with_body(True)}}),
    )
    assert pairs(became_required) == [("REQUEST_BODY_BECAME_REQUIRED", "BREAKING")]


def test_request_body_media_types_and_schema() -> None:
    json_body = {"application/json": {"schema": {"type": "string", "enum": ["a"]}}}
    xml_body = {"schema": {"type": "string"}}

    base = document({"/items": {"post": {"requestBody": {"content": json_body}, "responses": {}}}})
    added = document(
        {
            "/items": {
                "post": {
                    "requestBody": {"content": {**json_body, "application/xml": xml_body}},
                    "responses": {},
                }
            }
        }
    )
    report = compare_specs(base, added)
    assert pairs(report) == [("REQUEST_MEDIA_TYPE_ADDED", "NON_BREAKING")]
    assert report.changes[0].location == ("paths./items.post.requestBody.content.application/xml")

    removed = compare_specs(added, base)
    assert pairs(removed) == [("REQUEST_MEDIA_TYPE_REMOVED", "BREAKING")]
    assert removed.changes[0].location == ("paths./items.post.requestBody.content.application/xml")

    restricted = document(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {"application/json": {"schema": {"type": ["string", "integer"]}}}
                    },
                    "responses": {},
                }
            }
        }
    )
    widened = document(
        {
            "/items": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"type": "string", "enum": ["a"]}}
                        }
                    },
                    "responses": {},
                }
            }
        }
    )
    schema_report = compare_specs(restricted, widened)
    codes = [item.code for item in schema_report.changes]
    assert codes == ["REQUEST_TYPE_RESTRICTED", "REQUEST_ENUM_RESTRICTED"]
    assert all(
        item.location == "paths./items.post.requestBody.content.application/json.schema"
        for item in schema_report.changes
    )


def test_request_body_reference_resolved_per_document() -> None:
    def make(enum_values: list[str]) -> dict[str, Any]:
        return {
            "openapi": "3.0.3",
            "info": {"title": "Test", "version": "1"},
            "paths": {
                "/items": {
                    "post": {
                        "requestBody": {"$ref": "#/components/requestBodies/Payload"},
                        "responses": {"204": {"description": "No content"}},
                    }
                }
            },
            "components": {
                "requestBodies": {
                    "Payload": {
                        "required": True,
                        "content": {
                            "application/json": {"schema": {"type": "string", "enum": enum_values}}
                        },
                    }
                }
            },
        }

    report = compare_specs(make(["a", "b"]), make(["a"]))
    assert pairs(report) == [("REQUEST_ENUM_VALUE_REMOVED", "BREAKING")]
    assert report.changes[0].location == (
        "paths./items.post.requestBody.content.application/json.schema"
    )


def test_response_lifecycle_media_types_and_schema() -> None:
    base = document(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"id": {"type": "string"}},
                                    }
                                }
                            },
                        },
                        "400": {"description": "Bad request"},
                    }
                }
            }
        }
    )
    revision = document(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "id": {"type": "string"},
                                            "status": {"type": "string"},
                                        },
                                    }
                                },
                                "text/plain": {"schema": {"type": "string"}},
                            },
                        },
                        "404": {"description": "Not found"},
                    }
                }
            }
        }
    )
    report = compare_specs(base, revision)
    assert [(item.code, item.severity.value, item.location) for item in report.changes] == [
        (
            "RESPONSE_PROPERTY_ADDED",
            "BREAKING",
            "paths./items.get.responses.200.content.application/json.schema.properties.status",
        ),
        (
            "RESPONSE_MEDIA_TYPE_ADDED",
            "NON_BREAKING",
            "paths./items.get.responses.200.content.text/plain",
        ),
        ("RESPONSE_REMOVED", "BREAKING", "paths./items.get.responses.400"),
        ("RESPONSE_ADDED", "NON_BREAKING", "paths./items.get.responses.404"),
    ]

    stripped = document(
        {
            "/items": {
                "get": {
                    "responses": {
                        "200": {"description": "OK"},
                        "400": {"description": "Bad request"},
                    }
                }
            }
        }
    )
    removed_media = compare_specs(base, stripped)
    assert pairs(removed_media) == [("RESPONSE_MEDIA_TYPE_REMOVED", "BREAKING")]
    assert removed_media.changes[0].location == (
        "paths./items.get.responses.200.content.application/json"
    )


def test_response_reference_resolved_per_document() -> None:
    def make(enum_values: list[str]) -> dict[str, Any]:
        return {
            "openapi": "3.0.3",
            "info": {"title": "Test", "version": "1"},
            "paths": {
                "/items": {"get": {"responses": {"200": {"$ref": "#/components/responses/Ok"}}}}
            },
            "components": {
                "responses": {
                    "Ok": {
                        "description": "OK",
                        "content": {
                            "application/json": {"schema": {"type": "string", "enum": enum_values}}
                        },
                    }
                }
            },
        }

    report = compare_specs(make(["a"]), make(["a", "b"]))
    assert pairs(report) == [("RESPONSE_ENUM_VALUE_ADDED", "BREAKING")]
    assert report.changes[0].location == (
        "paths./items.get.responses.200.content.application/json.schema"
    )


def test_unreferenced_components_are_not_compared() -> None:
    base = document({"/ping": {"get": ok_op()}}, {"Orphan": {"type": "string"}})
    revision = document({"/ping": {"get": ok_op()}}, {})
    assert compare_specs(base, revision).changes == ()
