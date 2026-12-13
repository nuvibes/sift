# SPDX-License-Identifier: AGPL-3.0-or-later
"""A connection opened as the database closes, or whose opening is stopped, is closed with it.

Each connection runs on a thread that ends only when the connection closes; one dropped half
opened keeps the whole process from exiting."""

from __future__ import annotations

import asyncio
from pathlib import Path

import aiosqlite  # nosemgrep: sift-no-database-driver-outside-kernel
import pytest

from sift.kernel.db import Database, DatabaseError


class _HeldOpening:
    """`Database._set_up` held at its start until let go, with the connection it was handed."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.reached = asyncio.Event()
        self.let_go = asyncio.Event()
        self.connections: list[aiosqlite.Connection] = []
        real = Database._set_up

        async def held(database: Database, connection: aiosqlite.Connection, **kw: bool) -> None:
            self.connections.append(connection)
            self.reached.set()
            await self.let_go.wait()
            await real(database, connection, **kw)

        monkeypatch.setattr(Database, "_set_up", held)


async def _ended(connection: aiosqlite.Connection) -> bool:
    await asyncio.to_thread(connection._thread.join, 5)
    return not connection._thread.is_alive()


async def test_a_connection_finishing_its_opening_after_the_close_is_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "close.sqlite3", readers=1)
    await database.connect()
    holding = _HeldOpening(monkeypatch)
    opening = asyncio.create_task(database._open())
    await holding.reached.wait()
    await database.close()
    holding.let_go.set()

    with pytest.raises(DatabaseError, match="closed while a connection was being opened"):
        await opening
    assert await _ended(holding.connections[0])


async def test_an_opening_stopped_part_way_closes_its_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "stopped.sqlite3", readers=1)
    await database.connect()
    holding = _HeldOpening(monkeypatch)
    opening = asyncio.create_task(database._open())
    await holding.reached.wait()
    opening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await opening
    assert await _ended(holding.connections[0])
    await database.close()


async def test_work_held_until_close_is_stopped_by_it(tmp_path: Path) -> None:
    database = Database(tmp_path / "held.sqlite3", readers=1)
    await database.connect()

    async def waiting() -> None:
        await asyncio.Event().wait()

    forever = asyncio.create_task(waiting())
    database.stop_on_close(forever)
    finished = asyncio.create_task(asyncio.sleep(0))
    database.stop_on_close(finished)
    await finished

    await database.close()

    assert forever.cancelled()


async def test_a_database_opened_again_after_a_close_opens_connections(tmp_path: Path) -> None:
    database = Database(tmp_path / "again.sqlite3", readers=1)
    await database.connect()
    await database.close()
    await database.connect()
    try:
        assert await database.fetch_one("SELECT 1 AS one") is not None
    finally:
        await database.close()
