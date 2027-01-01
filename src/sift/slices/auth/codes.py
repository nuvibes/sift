# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote, urlencode

CODE_DIGITS = 6
STEP_SECONDS = 30
DRIFT_STEPS = 1
SECRET_BYTES = 20

BACKUP_CODES = 10
_BACKUP_LENGTH = 10
_BACKUP_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"

ISSUER = "Sift"


def new_secret() -> bytes:
    return secrets.token_bytes(SECRET_BYTES)


def typed_secret(secret: bytes) -> str:
    return base64.b32encode(secret).decode("ascii").rstrip("=")


def app_address(secret: bytes, username: str) -> str:
    label = quote(f"{ISSUER}:{username}", safe="")
    return f"otpauth://totp/{label}?" + urlencode(
        {"secret": typed_secret(secret), "issuer": ISSUER}
    )


def code_at(secret: bytes, step: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    at = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[at : at + 4])[0] & 0x7FFFFFFF
    return f"{number % 10**CODE_DIGITS:0{CODE_DIGITS}d}"


def step_of(secret: bytes, code: str, *, now: int, after: int) -> int | None:
    typed = "".join(code.split())
    current = now // STEP_SECONDS
    found: int | None = None
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        same = hmac.compare_digest(code_at(secret, step).encode(), typed.encode("utf-8", "replace"))
        if same and step > after and found is None:
            found = step
    return found


def new_backup_codes() -> list[str]:
    return [
        "".join(secrets.choice(_BACKUP_ALPHABET) for _ in range(_BACKUP_LENGTH))
        for _ in range(BACKUP_CODES)
    ]


def backup_hash(user_id: str, code: str) -> str:
    plain = "".join(ch for ch in code.casefold() if ch.isalnum())
    return hashlib.sha256(f"sift/backup-code/v1\n{user_id}\n{plain}".encode()).hexdigest()


def looks_like_a_backup_code(code: str) -> bool:
    return sum(ch.isalnum() for ch in code) == _BACKUP_LENGTH
