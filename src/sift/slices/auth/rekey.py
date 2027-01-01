# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sift.kernel.db import Database, Row
from sift.kernel.log import security_event
from sift.kernel.secret_store import replaced, reseal_all
from sift.slices.auth.crypto import (
    WrappedKey,
    generate_master_key,
    unwrap_master_key,
    wrap_master_key,
)
from sift.slices.auth.errors import MasterKeyCorrupted, MasterKeyShared, NoMasterKey
from sift.slices.auth.keys import MasterKeyStore

_REWRAP = "UPDATE users SET mk_wrapped = ?, mk_nonce = ?, mk_kdf_salt = ? WHERE id = ?"

_OTHER_HOLDERS = "SELECT COUNT(*) AS n FROM users WHERE mk_wrapped IS NOT NULL AND id != ?"


@dataclass(frozen=True, slots=True)
class Rekeyed:
    sealed: int
    unreadable: int


class MasterKeyChange:
    def __init__(
        self,
        database: Database,
        master_keys: MasterKeyStore,
        *,
        hashed: Callable[..., Awaitable[Any]],
        now: Callable[[], int],
    ) -> None:
        self._db = database
        self._master_keys = master_keys
        self._hashed = hashed
        self._now = now

    async def change(self, row: Row, password: str) -> Rekeyed:
        user_id = str(row["id"])
        if row["mk_wrapped"] is None:
            raise NoMasterKey("this user holds no key")
        held = WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])
        old: bytes | None = await self._hashed(unwrap_master_key, held, password)
        if old is None:
            raise MasterKeyCorrupted("the stored key could not be opened")
        new = generate_master_key()
        wrapped: WrappedKey = await self._hashed(wrap_master_key, new, password)
        async with self._db.write() as connection:
            others = list(await connection.execute_fetchall(_OTHER_HOLDERS, (user_id,)))
            if others[0]["n"]:
                raise MasterKeyShared("another user holds the key as well")
            sealed, unreadable = await reseal_all(connection, old, new, now=self._now())
            await connection.execute(
                _REWRAP, (wrapped.ciphertext, wrapped.nonce, wrapped.salt, user_id)
            )
        replaced(old, new)
        self._master_keys.store(user_id, new)
        async with self._db.write() as connection:
            late, _ = await reseal_all(connection, old, new, now=self._now())
        security_event(
            "master_key.changed", user_id=user_id, sealed=sealed + late, unreadable=unreadable
        )
        return Rekeyed(sealed=sealed + late, unreadable=unreadable)
