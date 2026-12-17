from __future__ import annotations

import pytest

from finledger.money import AmountError, format_minor, parse_amount_to_minor


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12.34", 1234),
        ("12", 1200),
        ("12.5", 1250),
        ("0.01", 1),
        (" 7.10 ", 710),
        ("001.50", 150),
        ("9999999999.99", 999_999_999_999),
    ],
)
def test_parse_amount_to_minor(raw: str, expected: int) -> None:
    assert parse_amount_to_minor(raw) == expected


@pytest.mark.parametrize("raw", ["", "-1.00", "abc", "1.234", "1,00", ".50", "1.", "1e3"])
def test_parse_amount_invalid(raw: str) -> None:
    with pytest.raises(AmountError) as exc_info:
        parse_amount_to_minor(raw)
    assert exc_info.value.code == "INVALID_AMOUNT"


@pytest.mark.parametrize("raw", ["0", "0.00", "000.0"])
def test_parse_amount_must_be_positive(raw: str) -> None:
    with pytest.raises(AmountError) as exc_info:
        parse_amount_to_minor(raw)
    assert exc_info.value.code == "AMOUNT_MUST_BE_POSITIVE"


def test_parse_amount_too_large() -> None:
    with pytest.raises(AmountError) as exc_info:
        parse_amount_to_minor("10000000000.00")
    assert exc_info.value.code == "AMOUNT_TOO_LARGE"


@pytest.mark.parametrize(
    ("minor", "signed", "expected"),
    [
        (0, False, "0.00"),
        (1, False, "0.01"),
        (1234, False, "12.34"),
        (-5, False, "-0.05"),
        (5, True, "+0.05"),
        (-5, True, "-0.05"),
        (100000, False, "1000.00"),
    ],
)
def test_format_minor(minor: int, signed: bool, expected: str) -> None:
    assert format_minor(minor, signed=signed) == expected
