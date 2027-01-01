# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field

from blake3 import blake3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from sift.kernel.log import get_logger
from sift.kernel.refused import Answered
from sift.kernel.secret_store import SecretStore
from sift.slices.swap.store import SessionStore

log = get_logger(__name__)

ID_BYTES = 20

GROUP = 4

DEVICE_ID = re.compile(r"^[A-Z2-7]{4}(?:-[A-Z2-7]{4}){7}$")

LOCKED = "Your saved keys are locked. Enter your password at the top of this page, then try again."


class SwapRefused(Answered):
    status = 409

    def __init__(self, message: str, *, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field
        self.headers = {"Sift-Field": field} if field else None


class DeviceLocked(SwapRefused):
    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why

    def __str__(self) -> str:
        return LOCKED


@dataclass(frozen=True, slots=True)
class Device:
    id: str
    signer: Ed25519PrivateKey = field(repr=False)

    @property
    def public(self) -> bytes:
        return public_bytes(self.signer.public_key())


def public_bytes(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(Encoding.Raw, PublicFormat.Raw)


def group(text: str, size: int = GROUP) -> str:
    return "-".join(text[i : i + size] for i in range(0, len(text), size))


def device_id_of(public: bytes) -> str:
    if len(public) != 32:
        raise ValueError("an Ed25519 public key is 32 bytes")
    digest = blake3(public).digest()[:ID_BYTES]
    return group(base64.b32encode(digest).decode("ascii"))


def id_bytes(device_id: str) -> bytes:
    if not DEVICE_ID.match(device_id):
        raise ValueError("not a device id")
    return base64.b32decode(device_id.replace("-", ""))


def id_from_bytes(raw: bytes) -> str:
    if len(raw) != ID_BYTES:
        raise ValueError("a device id is 20 bytes")
    return group(base64.b32encode(raw).decode("ascii"))


def _key_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())


async def device_id(store: SessionStore) -> str | None:
    row = await store.device()
    return None if row is None else row.device_id


async def ensure_device(
    store: SessionStore, secrets: SecretStore, master_key: bytes | None, *, now: int | None = None
) -> str:
    row = await store.device()
    if row is not None:
        return row.device_id
    if master_key is None:
        raise DeviceLocked("the device key cannot be made until the admin signs in")
    key = Ed25519PrivateKey.generate()
    minted = device_id_of(public_bytes(key.public_key()))
    secret_id = await secrets.seal(_key_bytes(key), master_key)
    kept = await store.put_device_if_absent(minted, secret_id, int(now or time.time()))
    if not kept:
        await secrets.forget(secret_id)
        row = await store.device()
        if row is None:  # pragma: no cover
            raise RuntimeError("the device row vanished")
        return row.device_id
    log.info("swap.device_made")
    return minted


async def device_of(store: SessionStore, secrets: SecretStore, master_key: bytes | None) -> Device:
    await ensure_device(store, secrets, master_key)
    row = await store.device()
    if row is None or master_key is None:
        raise DeviceLocked("the device key is sealed until the admin signs in")
    opened = await secrets.open(row.key_secret_id, master_key)
    if opened is None or len(opened) != 32:
        raise DeviceLocked("the device key cannot be read")
    key = Ed25519PrivateKey.from_private_bytes(opened)
    if device_id_of(public_bytes(key.public_key())) != row.device_id:
        raise DeviceLocked("the device key does not match its id")
    return Device(row.device_id, key)


async def reset(
    store: SessionStore, secrets: SecretStore, master_key: bytes | None, *, now: int | None = None
) -> str:
    if master_key is None:
        raise DeviceLocked("the device id cannot be reset until the admin signs in")
    before = await store.device()
    if before is None:
        return await ensure_device(store, secrets, master_key, now=now)
    key = Ed25519PrivateKey.generate()
    minted = device_id_of(public_bytes(key.public_key()))
    secret_id = await secrets.seal(_key_bytes(key), master_key)
    await store.replace_device(minted, secret_id, int(now or time.time()))
    await secrets.forget(before.key_secret_id)
    log.info("swap.device_reset")
    return minted
