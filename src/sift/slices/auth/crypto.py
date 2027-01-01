# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2 import exceptions as argon2_exceptions
from argon2.low_level import Type, hash_secret_raw
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from sift.slices.auth.tuning import (
    ARGON2_HASH_LENGTH,
    ARGON2_MAX_MEMORY_KIB,
    ARGON2_MIN_MEMORY_KIB,
    ARGON2_MIN_TIME_COST,
    ARGON2_PARALLELISM,
    ARGON2_RAM_FRACTION_DENOMINATOR,
    ARGON2_SALT_LENGTH,
    SESSION_TOKEN_BYTES,
)

_KDF_DOMAIN = b"sift/master-key-wrapping-key/v1"
_WRAP_AAD = b"sift/master-key-wrap/v1"
_CODES_AAD = b"sift/sign-in-codes/v1"
_SECRET_AAD = b"sift/secret/v1"

_NONCE_BYTES = 12
_MASTER_KEY_BYTES = 32


@dataclass(frozen=True, slots=True)
class Argon2Params:
    time_cost: int
    memory_cost_kib: int
    parallelism: int

    def meets_floor(self) -> bool:
        return (
            self.time_cost >= ARGON2_MIN_TIME_COST
            and self.memory_cost_kib >= ARGON2_MIN_MEMORY_KIB
            and self.parallelism >= ARGON2_PARALLELISM
        )


def resolve_argon2_params(total_ram_bytes: int | None) -> Argon2Params:
    memory = ARGON2_MIN_MEMORY_KIB
    if total_ram_bytes is not None:
        offered_kib = total_ram_bytes // ARGON2_RAM_FRACTION_DENOMINATOR // 1024
        memory = max(ARGON2_MIN_MEMORY_KIB, min(offered_kib, ARGON2_MAX_MEMORY_KIB))
    return Argon2Params(
        time_cost=ARGON2_MIN_TIME_COST,
        memory_cost_kib=memory,
        parallelism=ARGON2_PARALLELISM,
    )


class Hasher:
    def __init__(self, params: Argon2Params) -> None:
        if not params.meets_floor():
            raise ValueError("argon2 parameters are below the floor this build will hash with")
        self._params = params
        self._hasher = PasswordHasher(
            time_cost=params.time_cost,
            memory_cost=params.memory_cost_kib,
            parallelism=params.parallelism,
            hash_len=ARGON2_HASH_LENGTH,
            salt_len=ARGON2_SALT_LENGTH,
            type=Type.ID,
        )

    @property
    def params(self) -> Argon2Params:
        return self._params

    def hash(self, secret: str) -> str:
        return self._hasher.hash(secret)

    def verify(self, stored_hash: str, secret: str) -> bool:
        try:
            return self._hasher.verify(stored_hash, secret)
        except (
            argon2_exceptions.VerifyMismatchError,
            argon2_exceptions.InvalidHashError,
            argon2_exceptions.VerificationError,
        ):
            return False

    def dummy_hash(self) -> str:
        return self._hasher.hash(secrets.token_urlsafe(16))

    def needs_rehash(self, stored_hash: str) -> bool:
        return self._hasher.check_needs_rehash(stored_hash)


@dataclass(frozen=True, slots=True)
class WrappedKey:
    ciphertext: bytes
    nonce: bytes
    salt: bytes


WRAPPING_KDF_PARAMS = Argon2Params(
    time_cost=ARGON2_MIN_TIME_COST,
    memory_cost_kib=ARGON2_MIN_MEMORY_KIB,
    parallelism=ARGON2_PARALLELISM,
)


def generate_master_key() -> bytes:
    return secrets.token_bytes(_MASTER_KEY_BYTES)


def _wrapping_key(password: str, salt: bytes) -> bytes:
    return hash_secret_raw(
        secret=_KDF_DOMAIN + password.encode("utf-8"),
        salt=salt,
        time_cost=WRAPPING_KDF_PARAMS.time_cost,
        memory_cost=WRAPPING_KDF_PARAMS.memory_cost_kib,
        parallelism=WRAPPING_KDF_PARAMS.parallelism,
        hash_len=ARGON2_HASH_LENGTH,
        type=Type.ID,
    )


def wrap_master_key(master_key: bytes, password: str) -> WrappedKey:
    salt = secrets.token_bytes(ARGON2_SALT_LENGTH)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    wrapping_key = _wrapping_key(password, salt)
    ciphertext = AESGCM(wrapping_key).encrypt(nonce, master_key, _WRAP_AAD)
    return WrappedKey(ciphertext=ciphertext, nonce=nonce, salt=salt)


def unwrap_master_key(wrapped: WrappedKey, password: str) -> bytes | None:
    wrapping_key = _wrapping_key(password, wrapped.salt)
    try:
        return AESGCM(wrapping_key).decrypt(wrapped.nonce, wrapped.ciphertext, _WRAP_AAD)
    except Exception:
        return None


def seal_for_codes(secret: bytes, password: str) -> WrappedKey:
    salt = secrets.token_bytes(ARGON2_SALT_LENGTH)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = AESGCM(_wrapping_key(password, salt)).encrypt(nonce, secret, _CODES_AAD)
    return WrappedKey(ciphertext=ciphertext, nonce=nonce, salt=salt)


def open_for_codes(sealed: WrappedKey, password: str) -> bytes | None:
    try:
        return AESGCM(_wrapping_key(password, sealed.salt)).decrypt(
            sealed.nonce, sealed.ciphertext, _CODES_AAD
        )
    except Exception:
        return None


def rewrap_master_key(
    wrapped: WrappedKey,
    old_password: str,
    new_password: str,
) -> WrappedKey | None:
    master_key = unwrap_master_key(wrapped, old_password)
    if master_key is None:
        return None
    return wrap_master_key(master_key, new_password)


def new_token() -> str:
    return secrets.token_urlsafe(SESSION_TOKEN_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


_CSRF_MESSAGE = b"sift/csrf/v1"


def derive_csrf_token(session_token: str) -> str:
    return hmac.new(session_token.encode("utf-8"), _CSRF_MESSAGE, hashlib.sha256).hexdigest()
