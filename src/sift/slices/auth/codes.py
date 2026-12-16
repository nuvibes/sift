# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sign-in code: six digits from an authenticator app, asked away from the local network.

RFC 6238 with the parameters every app reads: SHA-1, six digits, thirty seconds. The secret is
sealed with the user's master key, so a copied database yields no codes without the password.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote, urlencode

CODE_DIGITS = 6
STEP_SECONDS = 30
#: Either side of now, for a phone whose clock is a little out.
DRIFT_STEPS = 1
#: 160 bits, the length RFC 4226 asks for.
SECRET_BYTES = 20

BACKUP_CODES = 10
#: Ten characters of this alphabet are 50 bits: no list of them is worth guessing at.
_BACKUP_LENGTH = 10
_BACKUP_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"

ISSUER = "Sift"


def new_secret() -> bytes:
    """A fresh secret for one user's authenticator app."""
    return secrets.token_bytes(SECRET_BYTES)


def typed_secret(secret: bytes) -> str:
    """The secret as a person types it into an app that cannot scan."""
    return base64.b32encode(secret).decode("ascii").rstrip("=")


def app_address(secret: bytes, username: str) -> str:
    """The `otpauth://` address a QR code carries."""
    label = quote(f"{ISSUER}:{username}", safe="")
    return f"otpauth://totp/{label}?" + urlencode(
        {"secret": typed_secret(secret), "issuer": ISSUER}
    )


def code_at(secret: bytes, step: int) -> str:
    """The six digits for one thirty-second step."""
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    at = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[at : at + 4])[0] & 0x7FFFFFFF
    return f"{number % 10**CODE_DIGITS:0{CODE_DIGITS}d}"


def step_of(secret: bytes, code: str, *, now: int, after: int) -> int | None:
    """The step this code belongs to, or None; one at or before `after` was already spent."""
    typed = "".join(code.split())
    current = now // STEP_SECONDS
    found: int | None = None
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        same = hmac.compare_digest(code_at(secret, step).encode(), typed.encode("utf-8", "replace"))
        if same and step > after and found is None:
            found = step
    return found


def new_backup_codes() -> list[str]:
    """The codes to keep for a lost phone, each good once."""
    return [
        "".join(secrets.choice(_BACKUP_ALPHABET) for _ in range(_BACKUP_LENGTH))
        for _ in range(BACKUP_CODES)
    ]


def backup_hash(user_id: str, code: str) -> str:
    """The stored form of a backup code, however it was typed."""
    plain = "".join(ch for ch in code.casefold() if ch.isalnum())
    return hashlib.sha256(f"sift/backup-code/v1\n{user_id}\n{plain}".encode()).hexdigest()


def looks_like_a_backup_code(code: str) -> bool:
    """Whether this is shaped as a backup code rather than as six digits."""
    return sum(ch.isalnum() for ch in code) == _BACKUP_LENGTH
