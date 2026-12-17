"""Directional compatibility diff between two OpenAPI 3.x documents.

The diff is directional: ``base`` is the contract clients already depend on and
``revision`` is the proposed contract. Schema changes are evaluated from the
consumer's point of view, so the same schema edit can be breaking in a request
(stricter input) or in a response (unexpected output), and non-breaking in the
opposite direction.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from specguard.models import Change, DiffReport, Severity
from specguard.resolver import Resolver

REQUEST = "request"
RESPONSE = "response"

HTTP_METHODS = ("delete", "get", "head", "options", "patch", "post", "put", "trace")
_MAX_DEPTH = 20


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _display(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _as_mapping(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    return {str(key): item for key, item in value.items()}


def _deref_mapping(resolver: Resolver, node: Any) -> dict[str, Any] | None:
    if not isinstance(node, Mapping):
        return None
    return resolver.deref(node)


def _describe_types(types: frozenset[str] | None) -> str:
    if types is None:
        return "any"
    return "/".join(sorted(types))


def _type_info(schema: Mapping[str, Any]) -> tuple[frozenset[str] | None, bool]:
    raw = schema.get("type")
    types: set[str] | None
    if isinstance(raw, str):
        types = {raw}
    elif isinstance(raw, list):
        types = {str(item) for item in raw}
    else:
        types = None
    nullable = schema.get("nullable") is True
    if types is not None and "null" in types:
        nullable = True
        types = types - {"null"}
    return (None if types is None else frozenset(types)), nullable


def _format_of(schema: Mapping[str, Any]) -> str | None:
    raw = schema.get("format")
    return raw if isinstance(raw, str) else None


def _enum_values(schema: Mapping[str, Any]) -> dict[str, Any] | None:
    if "const" in schema:
        value = schema["const"]
        return {_canonical(value): value}
    raw = schema.get("enum")
    if isinstance(raw, list):
        return {_canonical(item): item for item in raw}
    return None


def _required_set(schema: Mapping[str, Any]) -> frozenset[str]:
    raw = schema.get("required")
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(str(item) for item in raw)


def _diff_schema(
    base_node: Any,
    rev_node: Any,
    *,
    location: str,
    direction: str,
    base_resolver: Resolver,
    rev_resolver: Resolver,
    changes: list[Change],
    visited: frozenset[tuple[str, str]] = frozenset(),
    depth: int = 0,
) -> None:
    if not isinstance(base_node, Mapping) or not isinstance(rev_node, Mapping):
        return
    if depth > _MAX_DEPTH:
        return
    base_ref = base_node.get("$ref")
    rev_ref = rev_node.get("$ref")
    if isinstance(base_ref, str) and isinstance(rev_ref, str):
        pair = (base_ref, rev_ref)
        if pair in visited:
            return
        visited = visited | {pair}

    base = base_resolver.resolve_schema(base_node)
    rev = rev_resolver.resolve_schema(rev_node)
    if set(base) == {"$ref"} and set(rev) == {"$ref"} and base.get("$ref") == rev.get("$ref"):
        return

    is_request = direction == REQUEST

    def emit(code: str, severity: Severity, message: str) -> None:
        changes.append(Change(code=code, severity=severity, location=location, message=message))

    # --- type -----------------------------------------------------------------
    base_types, base_nullable = _type_info(base)
    rev_types, rev_nullable = _type_info(rev)
    if is_request:
        if base_types is None and rev_types is not None:
            emit(
                "REQUEST_TYPE_RESTRICTED",
                Severity.BREAKING,
                f"request previously accepted any type and is now limited to "
                f"{_describe_types(rev_types)}",
            )
        elif base_types is not None and rev_types is None:
            emit(
                "REQUEST_TYPE_WIDENED",
                Severity.NON_BREAKING,
                f"request no longer restricts type {_describe_types(base_types)}",
            )
        elif base_types is not None and rev_types is not None:
            missing = base_types - rev_types
            if missing:
                emit(
                    "REQUEST_TYPE_RESTRICTED",
                    Severity.BREAKING,
                    f"request no longer accepts type {_describe_types(frozenset(missing))} "
                    f"(base {_describe_types(base_types)}, revision {_describe_types(rev_types)})",
                )
            elif rev_types - base_types:
                emit(
                    "REQUEST_TYPE_WIDENED",
                    Severity.NON_BREAKING,
                    f"request now also accepts type "
                    f"{_describe_types(frozenset(rev_types - base_types))}",
                )
    else:
        if base_types is None and rev_types is not None:
            emit(
                "RESPONSE_TYPE_NARROWED",
                Severity.NON_BREAKING,
                f"response is now documented as {_describe_types(rev_types)} instead of any type",
            )
        elif base_types is not None and rev_types is None:
            emit(
                "RESPONSE_TYPE_WIDENED",
                Severity.BREAKING,
                f"response is no longer restricted to {_describe_types(base_types)}",
            )
        elif base_types is not None and rev_types is not None:
            added = rev_types - base_types
            removed = base_types - rev_types
            if added:
                emit(
                    "RESPONSE_TYPE_WIDENED",
                    Severity.BREAKING,
                    f"response may now also return type {_describe_types(frozenset(added))} "
                    f"(base {_describe_types(base_types)}, revision {_describe_types(rev_types)})",
                )
            elif removed:
                emit(
                    "RESPONSE_TYPE_NARROWED",
                    Severity.NON_BREAKING,
                    f"response no longer returns type {_describe_types(frozenset(removed))}",
                )

    # --- nullable -------------------------------------------------------------
    if base_nullable != rev_nullable:
        if is_request:
            if rev_nullable:
                emit(
                    "NULLABLE_ADDED",
                    Severity.NON_BREAKING,
                    "request now accepts null",
                )
            else:
                emit(
                    "REQUEST_NULLABLE_REMOVED",
                    Severity.BREAKING,
                    "request no longer accepts null",
                )
        else:
            if rev_nullable:
                emit(
                    "RESPONSE_NULLABLE_ADDED",
                    Severity.BREAKING,
                    "response may now be null",
                )
            else:
                emit(
                    "NULLABLE_REMOVED",
                    Severity.NON_BREAKING,
                    "response is no longer nullable",
                )

    # --- format ---------------------------------------------------------------
    base_format = _format_of(base)
    rev_format = _format_of(rev)
    if base_format != rev_format:
        if is_request:
            if rev_format is None:
                emit(
                    "FORMAT_REMOVED",
                    Severity.NON_BREAKING,
                    f"request no longer requires format {base_format!r}",
                )
            else:
                emit(
                    "REQUEST_FORMAT_CHANGED",
                    Severity.BREAKING,
                    f"request format changed from {base_format!r} to {rev_format!r}",
                )
        else:
            if base_format is None and rev_format is not None:
                emit(
                    "FORMAT_ADDED",
                    Severity.NON_BREAKING,
                    f"response format is now documented as {rev_format!r}",
                )
            else:
                emit(
                    "RESPONSE_FORMAT_CHANGED",
                    Severity.BREAKING,
                    f"response format changed from {base_format!r} to {rev_format!r}",
                )

    # --- enum / const ---------------------------------------------------------
    base_enum = _enum_values(base)
    rev_enum = _enum_values(rev)
    if base_enum is None and rev_enum is not None:
        values = ", ".join(_display(value) for value in rev_enum.values())
        if is_request:
            emit(
                "REQUEST_ENUM_RESTRICTED",
                Severity.BREAKING,
                f"request is now restricted to allowed values [{values}]",
            )
        else:
            emit(
                "RESPONSE_ENUM_RESTRICTED",
                Severity.NON_BREAKING,
                f"response is now restricted to allowed values [{values}]",
            )
    elif base_enum is not None and rev_enum is None:
        if is_request:
            emit(
                "REQUEST_ENUM_RELAXED",
                Severity.NON_BREAKING,
                "request no longer restricts values to a fixed enum",
            )
        else:
            emit(
                "RESPONSE_ENUM_RELAXED",
                Severity.BREAKING,
                "response is no longer restricted to a fixed enum; arbitrary values may appear",
            )
    elif base_enum is not None and rev_enum is not None:
        for key, value in base_enum.items():
            if key not in rev_enum:
                if is_request:
                    emit(
                        "REQUEST_ENUM_VALUE_REMOVED",
                        Severity.BREAKING,
                        f"request no longer accepts value {_display(value)}",
                    )
                else:
                    emit(
                        "RESPONSE_ENUM_VALUE_REMOVED",
                        Severity.NON_BREAKING,
                        f"response no longer returns value {_display(value)}",
                    )
        for key, value in rev_enum.items():
            if key not in base_enum:
                if is_request:
                    emit(
                        "REQUEST_ENUM_VALUE_ADDED",
                        Severity.NON_BREAKING,
                        f"request now accepts value {_display(value)}",
                    )
                else:
                    emit(
                        "RESPONSE_ENUM_VALUE_ADDED",
                        Severity.BREAKING,
                        f"response may now return value {_display(value)}",
                    )

    # --- object properties ----------------------------------------------------
    base_props = _as_mapping(base.get("properties"))
    rev_props = _as_mapping(rev.get("properties"))
    base_required = _required_set(base)
    rev_required = _required_set(rev)
    if base_props or rev_props:
        for name in sorted(base_props.keys() - rev_props.keys()):
            prop_loc = f"{location}.properties.{name}"
            if is_request:
                changes.append(
                    Change(
                        "REQUEST_PROPERTY_REMOVED",
                        Severity.BREAKING,
                        prop_loc,
                        f"request property {name!r} is no longer accepted",
                    )
                )
            else:
                changes.append(
                    Change(
                        "RESPONSE_PROPERTY_REMOVED",
                        Severity.BREAKING,
                        prop_loc,
                        f"response property {name!r} was removed",
                    )
                )
        for name in sorted(rev_props.keys() - base_props.keys()):
            prop_loc = f"{location}.properties.{name}"
            if is_request:
                if name in rev_required:
                    changes.append(
                        Change(
                            "REQUEST_REQUIRED_PROPERTY_ADDED",
                            Severity.BREAKING,
                            prop_loc,
                            f"request now requires new property {name!r}",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            "REQUEST_PROPERTY_ADDED",
                            Severity.NON_BREAKING,
                            prop_loc,
                            f"request accepts new optional property {name!r}",
                        )
                    )
            else:
                requirement = "required" if name in rev_required else "optional"
                changes.append(
                    Change(
                        "RESPONSE_PROPERTY_ADDED",
                        Severity.BREAKING,
                        prop_loc,
                        f"response may now include new {requirement} property {name!r}",
                    )
                )
        for name in sorted(base_props.keys() & rev_props.keys()):
            prop_loc = f"{location}.properties.{name}"
            was_required = name in base_required
            now_required = name in rev_required
            if not was_required and now_required:
                if is_request:
                    changes.append(
                        Change(
                            "REQUEST_PROPERTY_BECAME_REQUIRED",
                            Severity.BREAKING,
                            prop_loc,
                            f"request property {name!r} is now required",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            "RESPONSE_PROPERTY_BECAME_REQUIRED",
                            Severity.NON_BREAKING,
                            prop_loc,
                            f"response property {name!r} is now always present",
                        )
                    )
            elif was_required and not now_required:
                if is_request:
                    changes.append(
                        Change(
                            "REQUEST_PROPERTY_BECAME_OPTIONAL",
                            Severity.NON_BREAKING,
                            prop_loc,
                            f"request property {name!r} is now optional",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            "RESPONSE_REQUIRED_PROPERTY_BECAME_OPTIONAL",
                            Severity.BREAKING,
                            prop_loc,
                            f"response property {name!r} is no longer guaranteed to be present",
                        )
                    )
            _diff_schema(
                base_props[name],
                rev_props[name],
                location=prop_loc,
                direction=direction,
                base_resolver=base_resolver,
                rev_resolver=rev_resolver,
                changes=changes,
                visited=visited,
                depth=depth + 1,
            )

    # --- arrays ---------------------------------------------------------------
    base_items = base.get("items")
    rev_items = rev.get("items")
    base_has_items = isinstance(base_items, Mapping)
    rev_has_items = isinstance(rev_items, Mapping)
    if base_has_items and not rev_has_items:
        changes.append(
            Change(
                "ARRAY_ITEMS_SCHEMA_REMOVED",
                Severity.NON_BREAKING if is_request else Severity.BREAKING,
                f"{location}.items",
                "array item schema was removed"
                + ("" if is_request else "; arbitrary item values may appear"),
            )
        )
    elif rev_has_items and not base_has_items:
        changes.append(
            Change(
                "ARRAY_ITEMS_SCHEMA_ADDED",
                Severity.BREAKING if is_request else Severity.NON_BREAKING,
                f"{location}.items",
                "array items are now constrained by a schema"
                if is_request
                else "array item schema was added",
            )
        )
    elif base_has_items and rev_has_items:
        _diff_schema(
            base_items,
            rev_items,
            location=f"{location}.items",
            direction=direction,
            base_resolver=base_resolver,
            rev_resolver=rev_resolver,
            changes=changes,
            visited=visited,
            depth=depth + 1,
        )

    # --- oneOf / anyOf (structural) -------------------------------------------
    for keyword in ("oneOf", "anyOf"):
        raw_base = base.get(keyword)
        raw_rev = rev.get(keyword)
        base_list = raw_base if isinstance(raw_base, list) else None
        rev_list = raw_rev if isinstance(raw_rev, list) else None
        if base_list is None and rev_list is None:
            continue
        combo_loc = f"{location}.{keyword}"
        if base_list is None or rev_list is None:
            verb = "added" if base_list is None else "removed"
            changes.append(
                Change(
                    "SCHEMA_COMPOSITION_CHANGED",
                    Severity.BREAKING,
                    combo_loc,
                    f"{keyword} composition was {verb}",
                )
            )
            continue
        base_options = {_canonical(item): item for item in base_list}
        rev_options = {_canonical(item): item for item in rev_list}
        for key, option in base_options.items():
            if key not in rev_options:
                if is_request:
                    changes.append(
                        Change(
                            "REQUEST_OPTION_REMOVED",
                            Severity.BREAKING,
                            combo_loc,
                            f"request {keyword} option removed: {_display(option)}",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            "RESPONSE_OPTION_REMOVED",
                            Severity.NON_BREAKING,
                            combo_loc,
                            f"response {keyword} option removed: {_display(option)}",
                        )
                    )
        for key, option in rev_options.items():
            if key not in base_options:
                if is_request:
                    changes.append(
                        Change(
                            "REQUEST_OPTION_ADDED",
                            Severity.NON_BREAKING,
                            combo_loc,
                            f"request {keyword} option added: {_display(option)}",
                        )
                    )
                else:
                    changes.append(
                        Change(
                            "RESPONSE_OPTION_ADDED",
                            Severity.BREAKING,
                            combo_loc,
                            f"response {keyword} option added: {_display(option)}",
                        )
                    )


def _parameter_map(resolver: Resolver, raw: Any) -> dict[tuple[str, str], dict[str, Any]]:
    result: dict[tuple[str, str], dict[str, Any]] = {}
    if not isinstance(raw, list):
        return result
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        parameter = resolver.deref(item)
        name = parameter.get("name")
        where = parameter.get("in")
        if isinstance(name, str) and isinstance(where, str):
            result[(where, name)] = parameter
    return result


def _collect_parameters(
    resolver: Resolver, path_item: Mapping[str, Any], operation: Mapping[str, Any]
) -> dict[tuple[str, str], dict[str, Any]]:
    merged = _parameter_map(resolver, path_item.get("parameters"))
    merged.update(_parameter_map(resolver, operation.get("parameters")))
    return merged


def _parameter_is_required(parameter: Mapping[str, Any]) -> bool:
    return parameter.get("required") is True or parameter.get("in") == "path"


def _diff_operation(
    base_op: Mapping[str, Any],
    rev_op: Mapping[str, Any],
    *,
    base_item: Mapping[str, Any],
    rev_item: Mapping[str, Any],
    path: str,
    method: str,
    base_resolver: Resolver,
    rev_resolver: Resolver,
    changes: list[Change],
) -> None:
    loc = f"paths.{path}.{method}"

    # --- parameters -----------------------------------------------------------
    base_params = _collect_parameters(base_resolver, base_item, base_op)
    rev_params = _collect_parameters(rev_resolver, rev_item, rev_op)
    for where, name in sorted(base_params.keys() - rev_params.keys()):
        changes.append(
            Change(
                "PARAMETER_REMOVED",
                Severity.BREAKING,
                f"{loc}.parameters.{where}.{name}",
                f"parameter {name!r} (in {where}) was removed",
            )
        )
    for where, name in sorted(rev_params.keys() - base_params.keys()):
        param = rev_params[(where, name)]
        param_loc = f"{loc}.parameters.{where}.{name}"
        if _parameter_is_required(param):
            changes.append(
                Change(
                    "REQUIRED_PARAMETER_ADDED",
                    Severity.BREAKING,
                    param_loc,
                    f"required parameter {name!r} (in {where}) was added",
                )
            )
        else:
            changes.append(
                Change(
                    "OPTIONAL_PARAMETER_ADDED",
                    Severity.NON_BREAKING,
                    param_loc,
                    f"optional parameter {name!r} (in {where}) was added",
                )
            )
    for key in sorted(base_params.keys() & rev_params.keys()):
        where, name = key
        base_param = base_params[key]
        rev_param = rev_params[key]
        param_loc = f"{loc}.parameters.{where}.{name}"
        was_required = _parameter_is_required(base_param)
        now_required = _parameter_is_required(rev_param)
        if not was_required and now_required:
            changes.append(
                Change(
                    "PARAMETER_BECAME_REQUIRED",
                    Severity.BREAKING,
                    param_loc,
                    f"parameter {name!r} (in {where}) is now required",
                )
            )
        elif was_required and not now_required and where != "path":
            changes.append(
                Change(
                    "PARAMETER_BECAME_OPTIONAL",
                    Severity.NON_BREAKING,
                    param_loc,
                    f"parameter {name!r} (in {where}) is now optional",
                )
            )
        if "schema" in base_param or "schema" in rev_param:
            _diff_schema(
                base_param.get("schema", {}),
                rev_param.get("schema", {}),
                location=f"{param_loc}.schema",
                direction=REQUEST,
                base_resolver=base_resolver,
                rev_resolver=rev_resolver,
                changes=changes,
            )

    # --- request body ---------------------------------------------------------
    base_body = _deref_mapping(base_resolver, base_op.get("requestBody"))
    rev_body = _deref_mapping(rev_resolver, rev_op.get("requestBody"))
    body_loc = f"{loc}.requestBody"
    if base_body is None and rev_body is not None:
        required = rev_body.get("required") is True
        changes.append(
            Change(
                "REQUEST_BODY_ADDED",
                Severity.BREAKING if required else Severity.NON_BREAKING,
                body_loc,
                "required request body added" if required else "optional request body added",
            )
        )
    elif base_body is not None and rev_body is None:
        changes.append(
            Change("REQUEST_BODY_REMOVED", Severity.BREAKING, body_loc, "request body was removed")
        )
    elif base_body is not None and rev_body is not None:
        base_body_required = base_body.get("required") is True
        rev_body_required = rev_body.get("required") is True
        if not base_body_required and rev_body_required:
            changes.append(
                Change(
                    "REQUEST_BODY_BECAME_REQUIRED",
                    Severity.BREAKING,
                    body_loc,
                    "request body is now required",
                )
            )
        elif base_body_required and not rev_body_required:
            changes.append(
                Change(
                    "REQUEST_BODY_BECAME_OPTIONAL",
                    Severity.NON_BREAKING,
                    body_loc,
                    "request body is now optional",
                )
            )
        base_content = _as_mapping(base_body.get("content"))
        rev_content = _as_mapping(rev_body.get("content"))
        for media in sorted(base_content.keys() - rev_content.keys()):
            changes.append(
                Change(
                    "REQUEST_MEDIA_TYPE_REMOVED",
                    Severity.BREAKING,
                    f"{body_loc}.content.{media}",
                    f"request media type {media!r} is no longer accepted",
                )
            )
        for media in sorted(rev_content.keys() - base_content.keys()):
            changes.append(
                Change(
                    "REQUEST_MEDIA_TYPE_ADDED",
                    Severity.NON_BREAKING,
                    f"{body_loc}.content.{media}",
                    f"request now accepts media type {media!r}",
                )
            )
        for media in sorted(base_content.keys() & rev_content.keys()):
            base_media = _as_mapping(base_content[media])
            rev_media = _as_mapping(rev_content[media])
            if "schema" in base_media or "schema" in rev_media:
                _diff_schema(
                    base_media.get("schema", {}),
                    rev_media.get("schema", {}),
                    location=f"{body_loc}.content.{media}.schema",
                    direction=REQUEST,
                    base_resolver=base_resolver,
                    rev_resolver=rev_resolver,
                    changes=changes,
                )

    # --- responses ------------------------------------------------------------
    base_responses = _as_mapping(base_op.get("responses"))
    rev_responses = _as_mapping(rev_op.get("responses"))
    for status in sorted(base_responses.keys() - rev_responses.keys()):
        changes.append(
            Change(
                "RESPONSE_REMOVED",
                Severity.BREAKING,
                f"{loc}.responses.{status}",
                f"response {status!r} was removed",
            )
        )
    for status in sorted(rev_responses.keys() - base_responses.keys()):
        changes.append(
            Change(
                "RESPONSE_ADDED",
                Severity.NON_BREAKING,
                f"{loc}.responses.{status}",
                f"response {status!r} was added",
            )
        )
    for status in sorted(base_responses.keys() & rev_responses.keys()):
        base_response = _deref_mapping(base_resolver, base_responses[status])
        rev_response = _deref_mapping(rev_resolver, rev_responses[status])
        if base_response is None or rev_response is None:
            continue
        response_loc = f"{loc}.responses.{status}"
        base_content = _as_mapping(base_response.get("content"))
        rev_content = _as_mapping(rev_response.get("content"))
        for media in sorted(base_content.keys() - rev_content.keys()):
            changes.append(
                Change(
                    "RESPONSE_MEDIA_TYPE_REMOVED",
                    Severity.BREAKING,
                    f"{response_loc}.content.{media}",
                    f"response media type {media!r} was removed",
                )
            )
        for media in sorted(rev_content.keys() - base_content.keys()):
            changes.append(
                Change(
                    "RESPONSE_MEDIA_TYPE_ADDED",
                    Severity.NON_BREAKING,
                    f"{response_loc}.content.{media}",
                    f"response media type {media!r} was added",
                )
            )
        for media in sorted(base_content.keys() & rev_content.keys()):
            base_media = _as_mapping(base_content[media])
            rev_media = _as_mapping(rev_content[media])
            if "schema" in base_media or "schema" in rev_media:
                _diff_schema(
                    base_media.get("schema", {}),
                    rev_media.get("schema", {}),
                    location=f"{response_loc}.content.{media}.schema",
                    direction=RESPONSE,
                    base_resolver=base_resolver,
                    rev_resolver=rev_resolver,
                    changes=changes,
                )


def _path_methods(path_item: Mapping[str, Any]) -> list[str]:
    return [method for method in HTTP_METHODS if isinstance(path_item.get(method), Mapping)]


def compare_specs(base: Mapping[str, Any], revision: Mapping[str, Any]) -> DiffReport:
    """Compare two OpenAPI 3.x mappings and return their compatibility report."""
    base_resolver = Resolver(base)
    revision_resolver = Resolver(revision)
    changes: list[Change] = []

    base_paths = _as_mapping(base.get("paths"))
    revision_paths = _as_mapping(revision.get("paths"))

    for path in sorted(base_paths.keys() - revision_paths.keys()):
        changes.append(
            Change(
                "PATH_REMOVED",
                Severity.BREAKING,
                f"paths.{path}",
                f"path {path!r} was removed",
            )
        )
    for path in sorted(revision_paths.keys() - base_paths.keys()):
        changes.append(
            Change(
                "PATH_ADDED",
                Severity.NON_BREAKING,
                f"paths.{path}",
                f"path {path!r} was added",
            )
        )
    for path in sorted(base_paths.keys() & revision_paths.keys()):
        base_item = _deref_mapping(base_resolver, base_paths[path])
        revision_item = _deref_mapping(revision_resolver, revision_paths[path])
        if base_item is None or revision_item is None:
            continue
        base_methods = _path_methods(base_item)
        revision_methods = _path_methods(revision_item)
        for method in HTTP_METHODS:
            in_base = method in base_methods
            in_revision = method in revision_methods
            if in_base and not in_revision:
                changes.append(
                    Change(
                        "OPERATION_REMOVED",
                        Severity.BREAKING,
                        f"paths.{path}.{method}",
                        f"operation {method.upper()} {path} was removed",
                    )
                )
            elif in_revision and not in_base:
                changes.append(
                    Change(
                        "OPERATION_ADDED",
                        Severity.NON_BREAKING,
                        f"paths.{path}.{method}",
                        f"operation {method.upper()} {path} was added",
                    )
                )
            elif in_base and in_revision:
                _diff_operation(
                    base_item[method],
                    revision_item[method],
                    base_item=base_item,
                    rev_item=revision_item,
                    path=path,
                    method=method,
                    base_resolver=base_resolver,
                    rev_resolver=revision_resolver,
                    changes=changes,
                )

    changes.sort(key=lambda item: item.location)
    return DiffReport(changes=tuple(changes))
