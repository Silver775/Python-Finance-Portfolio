"""Load and minimally validate OpenAPI 3.x documents (YAML or JSON)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from specguard.errors import SpecError


def validate_spec(document: Any, source: str = "<document>") -> None:
    """Validate the minimal OpenAPI structure SpecGuard relies on."""
    if not isinstance(document, Mapping):
        raise SpecError(f"{source}: OpenAPI document must be a mapping")
    version = document.get("openapi")
    if not isinstance(version, str) or not version.startswith("3."):
        raise SpecError(
            f"{source}: only OpenAPI 3.x documents are supported (found openapi={version!r})"
        )
    paths = document.get("paths", {})
    if not isinstance(paths, Mapping):
        raise SpecError(f"{source}: 'paths' must be a mapping")
    for path, item in paths.items():
        if not isinstance(path, str) or not path.startswith("/"):
            raise SpecError(f"{source}: path keys must start with '/' (found {path!r})")
        if not isinstance(item, Mapping):
            raise SpecError(f"{source}: path item {path!r} must be a mapping")


def load_spec_text(text: str, source: str = "<text>") -> dict[str, Any]:
    """Parse YAML or JSON text and validate it as an OpenAPI 3.x document."""
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SpecError(f"{source}: invalid YAML/JSON: {exc}") from exc
    validate_spec(document, source)
    if not isinstance(document, dict):
        raise SpecError(f"{source}: OpenAPI document must be a mapping")  # pragma: no cover
    return document


def load_spec(path: str | Path) -> dict[str, Any]:
    """Read and parse an OpenAPI document from a YAML or JSON file."""
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise SpecError(f"cannot read {file_path}: {exc}") from exc
    return load_spec_text(text, str(file_path))
