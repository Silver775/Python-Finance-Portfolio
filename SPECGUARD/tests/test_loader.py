from __future__ import annotations

from pathlib import Path

import pytest

from specguard import SpecError, load_spec, load_spec_text


def test_load_spec_text_accepts_yaml_and_json() -> None:
    yaml_doc = load_spec_text(
        "openapi: 3.0.3\ninfo:\n  title: T\n  version: '1'\npaths:\n  /ping:\n    get:\n"
        "      responses:\n        '200':\n          description: pong\n"
    )
    assert yaml_doc["openapi"] == "3.0.3"
    assert "/ping" in yaml_doc["paths"]

    json_doc = load_spec_text('{"openapi": "3.1.0", "info": {"title": "T", "version": "1"}}')
    assert json_doc["openapi"] == "3.1.0"
    assert "paths" not in json_doc


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("openapi: [unclosed", "invalid YAML/JSON"),
        ("- just\n- a list\n", "must be a mapping"),
        ("info: {title: T}\n", "only OpenAPI 3.x"),
        ("swagger: '2.0'\ninfo: {title: T}\n", "only OpenAPI 3.x"),
        ("openapi: 3.0.3\npaths: []\n", "'paths' must be a mapping"),
        ("openapi: 3.0.3\npaths: {'ping': {}}\n", "path keys must start"),
        ("openapi: 3.0.3\npaths: {'/ping': []}\n", "must be a mapping"),
    ],
)
def test_load_spec_text_rejects_invalid_documents(text: str, fragment: str) -> None:
    with pytest.raises(SpecError) as exc_info:
        load_spec_text(text, "sample.yaml")
    assert fragment in str(exc_info.value)
    assert "sample.yaml" in str(exc_info.value)


def test_load_spec_reads_utf8_bom_file(tmp_path: Path) -> None:
    path = tmp_path / "spec.yaml"
    path.write_text("openapi: 3.0.3\npaths: {}\n", encoding="utf-8-sig")
    assert load_spec(path)["openapi"] == "3.0.3"


def test_load_spec_missing_file(tmp_path: Path) -> None:
    with pytest.raises(SpecError) as exc_info:
        load_spec(tmp_path / "missing.yaml")
    assert "cannot read" in str(exc_info.value)
