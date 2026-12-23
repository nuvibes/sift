# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `secrets` table: values sealed under a master key only a password unwraps."""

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

#: A key that was changed, to the key that took its place. In memory only: a request that took the
#: old key before the change seals and opens under the new one.
_REPLACED_BY: dict[bytes, bytes] = {}


def replaced(old_key: bytes, new_key: bytes) -> None:
    """Say that every secret the old key sealed is now sealed under the new one."""
    _REPLACED_BY[old_key] = new_key


def _current(key: bytes) -> bytes:
    while key in _REPLACED_BY:
        key = _REPLACED_BY[key]
    return key


async def reseal_all(
    connection: Connection, old_key: bytes, new_key: bytes, *, now: int
) -> tuple[int, int]:
    """Seal every secret the old key opens under the new one, on the caller's own write.

    Returns how many were sealed again, and how many neither key opens; one the new key already
    opens is left as it is and counted in neither.
    """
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
    """Seal, open and forget secrets; the master key is always passed in, never reached for."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def seal(self, plaintext: bytes, master_key: bytes) -> str:
        """Seal a value under the master key and store it. Returns the new secret's id."""
        async with self._db.write() as connection:
            return await self.seal_on(connection, plaintext, master_key)

    @staticmethod
    async def seal_on(connection: Connection, plaintext: bytes, master_key: bytes) -> str:
        """`seal` on the caller's own write, so a secret is never stored with nothing naming it."""
        ciphertext, nonce = seal_secret(_current(master_key), plaintext)
        secret_id = new_id()
        now = int(time.time())
        await connection.execute(_SEAL_SQL, (secret_id, ciphertext, nonce, now, now))
        return secret_id

    async def open(self, secret_id: str, master_key: bytes) -> bytes | None:
        """Recover a stored value with the master key, or None if it is gone or the key is wrong."""
        row = await self._db.fetch_one(_OPEN_SQL, (secret_id,))
        if row is None:
            return None
        return open_secret(_current(master_key), row["ciphertext"], row["nonce"])

    async def forget(self, secret_id: str) -> None:
        """Delete a stored secret. Used when a site login is replaced or removed."""
        async with self._db.write() as connection:
            await self.forget_on(connection, secret_id)

    @staticmethod
    async def forget_on(connection: Connection, secret_id: str) -> None:
        """`forget` on the caller's own write, with the row that named it."""
        await connection.execute(_FORGET_SQL, (secret_id,))
