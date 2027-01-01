# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import functools
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.wiring import DATABASE, part_of_app
from sift.slices.auth.crypto import (
    Hasher,
    derive_csrf_token,
    generate_master_key,
    hash_token,
    new_token,
    resolve_argon2_params,
    wrap_master_key,
)
from sift.testing.library import hide_for

_EPOCH = 1_700_000_000
_TTL = 7 * 24 * 3600

_FIND_USER = "SELECT id FROM users WHERE username = ?"
_INSERT_USER = """
INSERT INTO users
  (id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, mk_kdf_salt,
   created_at, disabled)
VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, 0)
"""
_INSERT_SESSION = """
INSERT INTO sessions (id, user_id, token_hash, created_at, last_seen_at, expires_at)
VALUES (?, ?, ?, ?, ?, ?)
"""


@functools.cache
def _hashed(password: str) -> str:
    return Hasher(resolve_argon2_params(None)).hash(password)


@functools.cache
def _wrapped(password: str) -> tuple[bytes, bytes, bytes]:
    wrapped = wrap_master_key(generate_master_key(), password)
    return wrapped.ciphertext, wrapped.nonce, wrapped.salt


class _OneConnection(Database):
    async def connect(self, *, still_damaged: bool = False) -> None:
        self._writer = await self._first_open()


@asynccontextmanager
async def _one_write(db_path: Path) -> AsyncIterator[Connection]:
    database = _OneConnection(db_path, readers=1)
    await database.connect()
    try:
        async with database.write() as connection:
            yield connection
    finally:
        await database.close()


async def _ensure_user(connection: Connection, role: str, username: str, password: str) -> str:
    for row in await connection.execute_fetchall(_FIND_USER, (username,)):
        return str(row["id"])

    user_id = new_id()
    mk = _wrapped(password) if role == "admin" else (None, None, None)
    await connection.execute(
        _INSERT_USER, (user_id, username, _hashed(password), role, *mk, _EPOCH)
    )
    return user_id


async def _open_session(connection: Connection, user_id: str, token: str) -> None:
    now = int(time.time())
    await connection.execute(
        _INSERT_SESSION,
        (new_id(), user_id, hash_token(token), now, now, now + _TTL),
    )


TEST_PIN = "246810"

_SET_PIN = "UPDATE users SET pin_hash = ? WHERE id = ?"


def give_pin(db_path: Path, user_id: str, pin: str = TEST_PIN) -> str:

    async def run() -> None:
        async with _one_write(db_path) as connection:
            await connection.execute(_SET_PIN, (_hashed(pin), user_id))

    asyncio.run(run())
    return pin


def establish_session(
    db_path: Path, *, role: str, username: str, password: str
) -> tuple[str, str, str]:
    token = new_token()

    async def run() -> str:
        async with _one_write(db_path) as connection:
            user_id = await _ensure_user(connection, role, username, password)
            await _open_session(connection, user_id, token)
            return user_id

    user_id = asyncio.run(run())
    return user_id, token, derive_csrf_token(token)


def second_browser(
    first: TestClient, *, address: tuple[str, int] = ("testclient", 50000)
) -> TestClient:
    other = TestClient(first.app, client=address)
    other.portal = first.portal
    return other


def signed_in_id(client: object) -> str:
    return str(client.get("/api/auth/me").json()["id"])  # type: ignore[attr-defined]


def hide_for_caller(client: object, kind: str, object_id: str, *, hidden: bool = True) -> None:
    app: FastAPI = client.app  # type: ignore[attr-defined]
    database = part_of_app(app, DATABASE)
    hide_for(Path(database.path), kind, object_id, signed_in_id(client), hidden=hidden)


async def user_of_session(service: object, token: str) -> str | None:
    resolved = await service.resolve_session_state(token)  # type: ignore[attr-defined]
    return None if resolved is None else str(resolved.user_id)
