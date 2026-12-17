"""Tests for webhook signing and verification."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from hookrelay.security import (
    DEFAULT_TOLERANCE_SECONDS,
    generate_secret,
    sign_payload,
    verify_signature,
)

BODY = b'{"event":"invoice.paid","amount_minor":450000}'
SECRET = "whsec_" + "ab" * 32


def test_generate_secret_has_prefix_and_entropy() -> None:
    first = generate_secret()
    second = generate_secret()
    assert first.startswith("whsec_")
    assert len(first) == len("whsec_") + 64
    int(first.removeprefix("whsec_"), 16)
    assert first != second


def test_sign_payload_binds_timestamp_and_body() -> None:
    header = sign_payload(SECRET, BODY, 1_700_000_000)
    expected = hmac.new(SECRET.encode("utf-8"), b"1700000000." + BODY, hashlib.sha256).hexdigest()
    assert header == f"t=1700000000,v1={expected}"


def test_verify_signature_accepts_valid_header() -> None:
    header = sign_payload(SECRET, BODY, 1_700_000_000)
    assert verify_signature(SECRET, BODY, header, now=1_700_000_050)
    # Within tolerance in both directions.
    assert verify_signature(SECRET, BODY, header, now=1_700_000_000 - 200)


def test_verify_signature_rejects_tampering_and_wrong_secret() -> None:
    header = sign_payload(SECRET, BODY, 1_700_000_000)
    assert not verify_signature(SECRET, BODY + b" ", header, now=1_700_000_000)
    assert not verify_signature("whsec_other", BODY, header, now=1_700_000_000)


def test_verify_signature_enforces_tolerance() -> None:
    header = sign_payload(SECRET, BODY, 1_700_000_000)
    assert not verify_signature(
        SECRET, BODY, header, now=1_700_000_000 + DEFAULT_TOLERANCE_SECONDS + 1
    )
    assert verify_signature(
        SECRET,
        BODY,
        header,
        tolerance_seconds=None,
        now=1_900_000_000,
    )


def test_verify_signature_accepts_multiple_v1_signatures() -> None:
    header = sign_payload(SECRET, BODY, 1_700_000_000)
    forged = "v1=" + "0" * 64
    rotated = header.replace(",v1=", f", v1={forged}, v1=")
    assert verify_signature(SECRET, BODY, rotated, now=1_700_000_000)
    whitespace = f"  {header.replace(',', ' , ')}  "
    assert verify_signature(SECRET, BODY, whitespace, now=1_700_000_000)


@pytest.mark.parametrize(
    "header",
    [
        "",
        "garbage",
        "t=1700000000",
        "v1=" + "0" * 64,
        "t=not-a-number,v1=" + "0" * 64,
        "t=1700000000,v1=deadbeef",
        "t=,v1=" + "0" * 64,
        ",t=1700000000",
    ],
)
def test_verify_signature_rejects_malformed_headers(header: str) -> None:
    assert not verify_signature(SECRET, BODY, header, now=1_700_000_000)
