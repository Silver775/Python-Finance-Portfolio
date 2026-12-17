"""Exceptions raised by HookRelay."""

from __future__ import annotations


class HookRelayError(Exception):
    """Base error carrying a stable machine-readable code and HTTP status."""

    status_code: int = 500

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class InvalidRequestError(HookRelayError):
    """The caller supplied data that violates a domain validation rule."""

    status_code = 422


class NotFoundError(HookRelayError):
    """The requested resource does not exist."""

    status_code = 404


class ConflictError(HookRelayError):
    """The request conflicts with the current state of a resource."""

    status_code = 409


class StorageError(HookRelayError):
    """The SQLite database could not be read or written."""

    status_code = 500
