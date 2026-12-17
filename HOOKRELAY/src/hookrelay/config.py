"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Service settings. All timing values are expressed in seconds."""

    database_path: str = "hookrelay.db"
    max_attempts: int = 5
    base_backoff_seconds: float = 2.0
    max_backoff_seconds: float = 300.0
    request_timeout_seconds: float = 5.0
    max_response_body_chars: int = 512
    poll_seconds: float = 1.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build settings from ``HOOKRELAY_*`` variables, validating each value."""
        source: Mapping[str, str] = os.environ if env is None else env

        def read(name: str, default: str) -> str:
            value = source.get(name, default)
            return value.strip() if isinstance(value, str) else default

        def read_int(name: str, default: int, minimum: int) -> int:
            text = read(name, str(default))
            try:
                value = int(text)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer, got {text!r}") from exc
            if value < minimum:
                raise ValueError(f"{name} must be >= {minimum}, got {value}")
            return value

        def read_float(name: str, default: float, minimum: float) -> float:
            text = read(name, str(default))
            try:
                value = float(text)
            except ValueError as exc:
                raise ValueError(f"{name} must be a number, got {text!r}") from exc
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError(f"{name} must be finite, got {text!r}")
            if value < minimum:
                raise ValueError(f"{name} must be >= {minimum}, got {value}")
            return value

        return cls(
            database_path=read("HOOKRELAY_DB", "hookrelay.db") or "hookrelay.db",
            max_attempts=read_int("HOOKRELAY_MAX_ATTEMPTS", 5, 1),
            base_backoff_seconds=read_float("HOOKRELAY_BASE_BACKOFF_SECONDS", 2.0, 0.0),
            max_backoff_seconds=read_float("HOOKRELAY_MAX_BACKOFF_SECONDS", 300.0, 0.0),
            request_timeout_seconds=read_float("HOOKRELAY_TIMEOUT_SECONDS", 5.0, 0.05),
            max_response_body_chars=read_int("HOOKRELAY_MAX_RESPONSE_BODY_CHARS", 512, 0),
            poll_seconds=read_float("HOOKRELAY_POLL_SECONDS", 1.0, 0.01),
        )
