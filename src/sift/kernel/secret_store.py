# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time

from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.secrets import open_secret, seal_secret

_SEAL_SQL = (
    "INSERT INTO secrets (id, ciphertext, nonce, created_at, updated_at) VALUES (?, ?, ?, ?, ?)"
)
_OPEN_SQL = "SELECT ciphertext, nonce FROM secrets WHERE id = ?"
_FORGET_SQL = "DELETE FROM secrets WHERE id = ?"
_EVERY_SQL = "SELECT id, ciphertext, nonce FROM secrets"
_RESEAL_SQL = "UPDATE secrets SET ciphertext = ?, nonce = ?, updated_at = ? WHERE id = ?"

_REPLACED_BY: dict[bytes, bytes] = {}


def replaced(old_key: bytes, new_key: bytes) -> None:
    _REPLACED_BY[old_key] = new_key


def _current(key: bytes) -> bytes:
    while key in _REPLACED_BY:
        key = _REPLACED_BY[key]
    return key


async def reseal_all(
    connection: Connection, old_key: bytes, new_key: bytes, *, now: int
) -> tuple[int, int]:
    sealed = unreadable = 0
    for row in list(await connection.execute_fetchall(_EVERY_SQL, ())):
        plaintext = open_secret(old_key, row["ciphertext"], row["nonce"])
        if plaintext is None:
            if open_secret(new_key, row["ciphertext"], row["nonce"]) is None:
                unreadable += 1
            continue
        ciphertext, nonce = seal_secret(new_key, plaintext)
        await connection.execute(_RESEAL_SQL, (ciphertext, nonce, now, row["id"]))
        sealed += 1
    return sealed, unreadable


class SecretStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def seal(self, plaintext: bytes, master_key: bytes) -> str:
        async with self._db.write() as connection:
            return await self.seal_on(connection, plaintext, master_key)

    @staticmethod
    async def seal_on(connection: Connection, plaintext: bytes, master_key: bytes) -> str:
        ciphertext, nonce = seal_secret(_current(master_key), plaintext)
        secret_id = new_id()
        now = int(time.time())
        await connection.execute(_SEAL_SQL, (secret_id, ciphertext, nonce, now, now))
        return secret_id

    async def open(self, secret_id: str, master_key: bytes) -> bytes | None:
        row = await self._db.fetch_one(_OPEN_SQL, (secret_id,))
        if row is None:
            return None
        return open_secret(_current(master_key), row["ciphertext"], row["nonce"])

    async def forget(self, secret_id: str) -> None:
        async with self._db.write() as connection:
            await self.forget_on(connection, secret_id)

    @staticmethod
    async def forget_on(connection: Connection, secret_id: str) -> None:
        await connection.execute(_FORGET_SQL, (secret_id,))
