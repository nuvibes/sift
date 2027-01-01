# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12

_SECRET_AAD = b"sift/secret/v1"


def seal_secret(key: bytes, plaintext: bytes) -> tuple[bytes, bytes]:
    nonce = secrets.token_bytes(NONCE_BYTES)
    return AESGCM(key).encrypt(nonce, plaintext, _SECRET_AAD), nonce


def open_secret(key: bytes, ciphertext: bytes, nonce: bytes) -> bytes | None:
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, _SECRET_AAD)
    except Exception:
        return None
