"""Local ``$ref`` resolution and ``allOf`` merging for OpenAPI documents."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from specguard.errors import SpecError


class Resolver:
    """Resolve local JSON pointers and compose schemas inside one document."""

    def __init__(self, document: Mapping[str, Any]) -> None:
        self._document = document

    def lookup(self, ref: str) -> Any:
        """Return the value addressed by a local JSON pointer such as ``#/components/schemas/X``."""
        if not ref.startswith("#/"):
            raise SpecError(
                f"unsupported $ref {ref!r}: only local references starting with '#/' are supported"
            )
        current: Any = self._document
        for raw_part in ref[2:].split("/"):
            part = raw_part.replace("~1", "/").replace("~0", "~")
            if isinstance(current, Mapping) and part in current:
                current = current[part]
            elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
                current = current[int(part)]
            else:
                raise SpecError(f"cannot resolve $ref {ref!r}: segment {part!r} not found")
        return current

    def deref(
        self, node: Mapping[str, Any], *, seen: frozenset[str] = frozenset()
    ) -> dict[str, Any]:
        """Follow ``$ref`` chains; a repeated reference is kept cyclically as a marker."""
        ref = node.get("$ref")
        if not isinstance(ref, str):
            return dict(node)
        if ref in seen:
            return {"$ref": ref}
        target = self.lookup(ref)
        if not isinstance(target, Mapping):
            raise SpecError(f"$ref {ref!r} does not point to an object")
        resolved = self.deref(target, seen=seen | {ref})
        siblings = {key: value for key, value in node.items() if key != "$ref"}
        if siblings:
            resolved.update(siblings)
        return resolved

    def _merge_schemas(self, parts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        properties: dict[str, Any] = {}
        required: list[Any] = []
        for part in parts:
            for key, value in part.items():
                if key == "allOf":
                    continue
                if key == "properties" and isinstance(value, Mapping):
                    properties.update(value)
                elif key == "required" and isinstance(value, list):
                    for item in value:
                        if item not in required:
                            required.append(item)
                else:
                    merged[key] = copy.deepcopy(value)
        if properties:
            merged["properties"] = properties
        if required:
            merged["required"] = required
        return merged

    def resolve_schema(self, node: Any, *, _stack: frozenset[str] = frozenset()) -> dict[str, Any]:
        """Return a schema with its ``$ref`` chain and ``allOf`` members expanded."""
        if not isinstance(node, Mapping):
            return {}
        ref = node.get("$ref")
        if isinstance(ref, str):
            if ref in _stack:
                return {"$ref": ref}
            target = self.lookup(ref)
            if not isinstance(target, Mapping):
                raise SpecError(f"$ref {ref!r} does not point to an object")
            base = self.resolve_schema(target, _stack=_stack | {ref})
            siblings = {key: value for key, value in node.items() if key != "$ref"}
            if siblings:
                base = self._merge_schemas([base, siblings])
            return base
        parts = node.get("allOf")
        if isinstance(parts, list):
            own = {key: value for key, value in node.items() if key != "allOf"}
            merged = self._merge_schemas(
                [self.resolve_schema(part, _stack=_stack) for part in parts]
            )
            if own:
                merged = self._merge_schemas([merged, own])
            return merged
        return dict(node)
