# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authenticator code, against the published vectors, and the backup codes."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from sift.slices.auth import codes

pytestmark = pytest.mark.unit

#: RFC 6238 appendix B's SHA-1 secret, its eight-digit answers cut to the six an app shows.
RFC_SECRET = b"12345678901234567890"


@pytest.mark.parametrize(
    ("at", "code"),
    [
        (59, "287082"),
        (1111111109, "081804"),
        (1111111111, "050471"),
        (1234567890, "005924"),
        (2000000000, "279037"),
        (20000000000, "353130"),
    ],
)
def test_the_codes_are_the_published_ones(at: int, code: str) -> None:
    assert codes.code_at(RFC_SECRET, at // 30) == code
    assert codes.step_of(RFC_SECRET, code, now=at, after=0) == at // 30


def test_a_code_is_taken_one_step_either_side_and_no_further() -> None:
    now = 3_000_000
    step = now // 30
    for off, taken in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
        code = codes.code_at(RFC_SECRET, step + off)
        assert (codes.step_of(RFC_SECRET, code, now=now, after=0) is not None) is taken


def test_a_code_works_once() -> None:
    now = 3_000_000
    step = now // 30
    code = codes.code_at(RFC_SECRET, step)
    assert codes.step_of(RFC_SECRET, code, now=now, after=step) is None
    assert codes.step_of(RFC_SECRET, f" {code[:3]} {code[3:]} ", now=now, after=step - 1) == step


def test_a_code_that_is_not_digits_is_only_wrong() -> None:
    assert codes.step_of(RFC_SECRET, "\u0661\u0662\u0663", now=3_000_000, after=0) is None
    assert codes.step_of(RFC_SECRET, "", now=3_000_000, after=0) is None


def test_the_address_an_app_scans_carries_the_secret_and_the_name() -> None:
    secret = codes.new_secret()
    assert len(secret) == codes.SECRET_BYTES
    address = urlsplit(codes.app_address(secret, "a name/with:marks"))
    assert (address.scheme, address.netloc) == ("otpauth", "totp")
    assert address.path == "/Sift%3Aa%20name%2Fwith%3Amarks"
    assert parse_qs(address.query) == {"secret": [codes.typed_secret(secret)], "issuer": ["Sift"]}


def test_backup_codes_are_each_their_own_and_read_however_they_are_typed() -> None:
    made = codes.new_backup_codes()
    assert len(set(made)) == codes.BACKUP_CODES
    one = made[0]
    assert codes.looks_like_a_backup_code(one) and not codes.looks_like_a_backup_code("123456")
    spaced = f"{one[:5].upper()}-{one[5:]} "
    assert codes.backup_hash("u1", spaced) == codes.backup_hash("u1", one)
    assert codes.backup_hash("u2", one) != codes.backup_hash("u1", one)
    assert one not in codes.backup_hash("u1", one)
