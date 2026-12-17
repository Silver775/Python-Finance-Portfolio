from __future__ import annotations

import pytest

from specguard import SpecError
from specguard.resolver import Resolver


def make_doc() -> dict[str, object]:
    return {
        "components": {
            "schemas": {
                "Base": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {"id": {"type": "string"}},
                },
                "Alias": {"$ref": "#/components/schemas/Base"},
                "Combined": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Base"},
                        {
                            "type": "object",
                            "required": ["name", "id"],
                            "properties": {"name": {"type": "string"}, "id": {"type": "integer"}},
                        },
                    ],
                    "description": "own key wins",
                },
                "Nested": {"allOf": [{"allOf": [{"$ref": "#/components/schemas/Base"}]}]},
                "List": [{"x": {"$ref": "#/components/schemas/Base"}}],
                "Odd/key~name": {"type": "boolean"},
                "Loop": {"$ref": "#/components/schemas/Loop"},
                "SelfAllOf": {
                    "allOf": [
                        {"type": "object", "properties": {"a": {"type": "string"}}},
                        {"$ref": "#/components/schemas/SelfAllOf"},
                    ]
                },
                "NotObject": "oops",
            }
        }
    }


def test_lookup_pointer_and_escaping() -> None:
    resolver = Resolver(make_doc())
    assert resolver.lookup("#/components/schemas/Base/type") == "object"
    assert resolver.lookup("#/components/schemas/List/0/x/$ref") == "#/components/schemas/Base"
    assert resolver.lookup("#/components/schemas/Odd~1key~0name/type") == "boolean"


@pytest.mark.parametrize(
    ("ref", "fragment"),
    [
        ("other.yaml#/components/schemas/Base", "only local references"),
        ("#/components/schemas/Missing", "segment 'Missing' not found"),
        ("#/components/schemas/List/5/x", "not found"),
    ],
)
def test_lookup_errors(ref: str, fragment: str) -> None:
    resolver = Resolver(make_doc())
    with pytest.raises(SpecError) as exc_info:
        resolver.lookup(ref)
    assert fragment in str(exc_info.value)


def test_deref_chain_and_sibling_override() -> None:
    resolver = Resolver(make_doc())
    assert resolver.deref({"$ref": "#/components/schemas/Alias"})["properties"] == {
        "id": {"type": "string"}
    }
    merged = resolver.deref(
        {"$ref": "#/components/schemas/Base", "description": "sibling", "required": ["x"]}
    )
    assert merged["description"] == "sibling"
    assert merged["required"] == ["x"]


def test_deref_errors() -> None:
    resolver = Resolver(make_doc())
    with pytest.raises(SpecError) as exc_info:
        resolver.deref({"$ref": "#/components/schemas/NotObject"})
    assert "does not point to an object" in str(exc_info.value)
    with pytest.raises(SpecError):
        resolver.deref({"$ref": "https://example.test/schema.json"})


def test_resolve_schema_merges_all_of() -> None:
    resolver = Resolver(make_doc())
    resolved = resolver.resolve_schema({"$ref": "#/components/schemas/Combined"})
    assert resolved["description"] == "own key wins"
    assert resolved["type"] == "object"
    assert resolved["required"] == ["id", "name"]
    assert resolved["properties"]["id"] == {"type": "integer"}
    assert resolved["properties"]["name"] == {"type": "string"}


def test_resolve_schema_nested_all_of_and_non_mappings() -> None:
    resolver = Resolver(make_doc())
    nested = resolver.resolve_schema({"$ref": "#/components/schemas/Nested"})
    assert nested["required"] == ["id"]
    assert nested["properties"] == {"id": {"type": "string"}}
    assert resolver.resolve_schema("not a schema") == {}
    assert resolver.resolve_schema({"type": "string"}) == {"type": "string"}


def test_resolve_schema_keeps_cycle_markers() -> None:
    resolver = Resolver(make_doc())
    assert resolver.resolve_schema({"$ref": "#/components/schemas/Loop"}) == {
        "$ref": "#/components/schemas/Loop"
    }
    self_all_of = resolver.resolve_schema({"$ref": "#/components/schemas/SelfAllOf"})
    assert self_all_of["properties"] == {"a": {"type": "string"}}
    assert self_all_of["$ref"] == "#/components/schemas/SelfAllOf"
