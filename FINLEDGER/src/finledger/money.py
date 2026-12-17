"""Exact integer money helpers.

Amounts are stored and calculated in minor units (euro cents). Parsing is
deliberately strict: a decimal string with at most two fractional digits.
"""

from __future__ import annotations

import re

MAX_AMOUNT_MINOR = 999_999_999_999  # 12 digits in cents
_AMOUNT_RE = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$")


class AmountError(ValueError):
    """Raised when an amount cannot be parsed or violates a boundary."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def parse_amount_to_minor(raw: str) -> int:
    """Parse a positive decimal amount into integer minor units."""
    text = raw.strip()
    if not _AMOUNT_RE.fullmatch(text):
        raise AmountError("INVALID_AMOUNT", f"invalid amount: {raw!r}")
    whole, _, fraction = text.partition(".")
    minor = int(whole) * 100 + int((fraction + "00")[:2])
    if minor <= 0:
        raise AmountError("AMOUNT_MUST_BE_POSITIVE", "amount must be greater than zero")
    if minor > MAX_AMOUNT_MINOR:
        raise AmountError("AMOUNT_TOO_LARGE", "amount exceeds 12 digits in cents")
    return minor


def format_minor(minor: int, *, signed: bool = False) -> str:
    """Format integer minor units as a decimal string with two decimals."""
    sign = "-" if minor < 0 else ("+" if signed else "")
    value = abs(minor)
    return f"{sign}{value // 100}.{value % 100:02d}"
