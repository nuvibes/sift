# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from pathlib import Path

import aiosqlite  # nosemgrep: sift-no-database-driver-outside-kernel
import pytest

from sift.kernel.access import visibility_refill
from sift.kernel.db import DEFAULT_READERS, Database, DatabaseError


class _HeldOpening:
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


async def test_pages_that_fill_what_users_see_are_stopped_by_the_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "pages.sqlite3", readers=1)
    await database.connect()
    reading = asyncio.Event()

    async def a_long_page(*_: object) -> bool:
        reading.set()
        await asyncio.Event().wait()
        return False

    async def nothing_measured(*_: object) -> bool:
        return False

    monkeypatch.setattr(visibility_refill, "next_page", a_long_page)
    monkeypatch.setattr("sift.kernel.access.visibility_refill.vd.measure", nothing_measured)
    visibility_refill._ASKED.add(database)
    visibility_refill._start(database)
    pages = visibility_refill._RUNNING[database]
    try:
        await reading.wait()
        await database.close()
        assert pages.cancelled()
    finally:
        pages.cancel()


async def test_work_held_until_the_close_is_waited_for_with_what_it_started(tmp_path: Path) -> None:
    database = Database(tmp_path / "held.sqlite3", readers=1)
    done: list[str] = []

    async def second() -> None:
        await asyncio.sleep(0)
        done.append("second")

    async def first() -> None:
        await asyncio.sleep(0)
        database.stop_on_close(asyncio.create_task(second()))
        done.append("first")

    database.stop_on_close(asyncio.create_task(first()))
    await database.left_behind()
    assert done == ["first", "second"]


async def test_a_database_opened_again_after_a_close_opens_connections(tmp_path: Path) -> None:
    database = Database(tmp_path / "again.sqlite3", readers=1)
    await database.connect()
    await database.close()
    await database.connect()
    try:
        assert await database.fetch_one("SELECT 1 AS one") is not None
    finally:
        await database.close()


async def test_a_reader_that_waited_for_an_opening_takes_a_connection_given_back_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "turn.sqlite3", readers=DEFAULT_READERS + 2)
    await database.connect()
    try:
        held = [await database._borrow() for _ in range(DEFAULT_READERS)]
        holding = _HeldOpening(monkeypatch)
        first = asyncio.create_task(database._borrow())
        await holding.reached.wait()
        second = asyncio.create_task(database._borrow())
        await asyncio.sleep(0)
        database._read_pool.put_nowait(held[0])
        holding.let_go.set()

        opened = await first
        assert await second is held[0], "the one given back, not a new one"
        assert holding.connections == [opened], "only the first borrower opened a connection"
        for connection in (opened, *held):
            database._read_pool.put_nowait(connection)
    finally:
        await database.close()
