"""Webhook signing helpers (HMAC-SHA256 with timestamp binding)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

SECRET_PREFIX = "whsec_"
SIGNATURE_VERSION = "v1"
DEFAULT_TOLERANCE_SECONDS = 300.0


def generate_secret() -> str:
    """Return a new random endpoint secret (``whsec_`` + 64 hex characters)."""
    return SECRET_PREFIX + secrets.token_hex(32)


def _sign(secret: str, body: bytes, timestamp: int) -> str:
    signed_payload = f"{timestamp}.".encode("ascii") + body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


def sign_payload(secret: str, body: bytes, timestamp: int) -> str:
    """Return the signature header ``t=<unix>,v1=<hex>`` for ``body``."""
    unix = int(timestamp)
    return f"t={unix},{SIGNATURE_VERSION}={_sign(secret, body, unix)}"


def verify_signature(
    secret: str,
    body: bytes,
    signature_header: str,
    *,
    tolerance_seconds: float | None = DEFAULT_TOLERANCE_SECONDS,
    now: float | None = None,
) -> bool:
    """Validate a signature header against ``body`` and the current time.

    ``tolerance_seconds`` bounds the accepted clock skew; pass ``None`` to skip
    the timestamp window (useful only for debugging tools).
    """
    if not signature_header:
        return False
    timestamp_text: str | None = None
    candidates: list[str] = []
    for chunk in signature_header.split(","):
        key, separator, value = chunk.strip().partition("=")
        if not separator:
            continue
        if key.strip() == "t":
            timestamp_text = value.strip()
        elif key.strip() == SIGNATURE_VERSION:
            candidates.append(value.strip())
    if timestamp_text is None or not candidates:
        return False
    try:
        timestamp = int(timestamp_text)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if tolerance_seconds is not None and abs(current - timestamp) > tolerance_seconds:
        return False
    expected = _sign(secret, body, timestamp)
    return any(hmac.compare_digest(expected, candidate) for candidate in candidates)
