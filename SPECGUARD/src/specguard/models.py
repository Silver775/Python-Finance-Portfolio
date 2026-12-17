"""Domain models for compatibility reports."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    """Compatibility impact of a detected change."""

    BREAKING = "BREAKING"
    NON_BREAKING = "NON_BREAKING"


@dataclass(frozen=True)
class Change:
    """A single detected difference between two specifications."""

    code: str
    severity: Severity
    location: str
    message: str

    def to_dict(self) -> dict[str, str]:
        """Convert the change to a JSON-serialisable dictionary."""
        return {
            "code": self.code,
            "severity": self.severity.value,
            "location": self.location,
            "message": self.message,
        }


@dataclass(frozen=True)
class DiffReport:
    """Deterministic, ordered collection of changes."""

    changes: tuple[Change, ...]

    @property
    def breaking(self) -> tuple[Change, ...]:
        """Changes classified as breaking."""
        return tuple(item for item in self.changes if item.severity is Severity.BREAKING)

    @property
    def non_breaking(self) -> tuple[Change, ...]:
        """Changes classified as non-breaking."""
        return tuple(item for item in self.changes if item.severity is Severity.NON_BREAKING)

    @property
    def has_breaking(self) -> bool:
        """Return True when at least one breaking change exists."""
        return bool(self.breaking)

    @property
    def has_changes(self) -> bool:
        """Return True when any change exists."""
        return bool(self.changes)

    def summary(self) -> dict[str, int]:
        """Return counts used by every report format."""
        return {
            "breaking": len(self.breaking),
            "non_breaking": len(self.non_breaking),
            "total": len(self.changes),
        }

    def to_dict(self, *, base: str, revision: str) -> dict[str, Any]:
        """Convert the report to a JSON-serialisable dictionary."""
        return {
            "base": base,
            "revision": revision,
            "summary": self.summary(),
            "changes": [item.to_dict() for item in self.changes],
        }
