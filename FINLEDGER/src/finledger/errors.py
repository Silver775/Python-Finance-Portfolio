"""Error hierarchy shared by the FinLedger package."""

from __future__ import annotations


class LedgerError(Exception):
    """Base class for all FinLedger errors."""


class FatalError(LedgerError):
    """Unrecoverable storage or file error (CLI exit code 12)."""


class DomainError(LedgerError):
    """Validation or business rule violation (CLI exit code 4)."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)
