# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.db import DEFAULT_READERS, Database
from sift.testing.opened_as_wanted import STATE

pytestmark = pytest.mark.integration

Opened = Callable[[str], Awaitable[Database]]


@pytest.fixture
async def opened(tmp_path: Path) -> AsyncIterator[Opened]:
    made: list[Database] = []

    async def one(name: str) -> Database:
        database = Database(tmp_path / name)
        made.append(database)
        await database.connect()
        return database

    yield one
    for database in reversed(made):
        await database.close()


async def test_the_other_readers_are_opened_when_they_are_wanted(opened: Opened) -> None:
    database = await opened("readers.sqlite3")
    assert database.readers == DEFAULT_READERS
    opened_first = database._opened
    async with database.read() as first, database.read() as second:
        assert first is not second
    assert opened_first < database._opened == 2


async def test_a_reader_wanted_from_another_event_loop_is_opened_and_not_waited_for(
    opened: Opened,
) -> None:
    database = await opened("two_loops.sqlite3")

    async def asked_elsewhere() -> int:
        async with database.read() as other:
            return len(list(await other.execute_fetchall("SELECT 1")))

    async with database.read(), database.read():
        waiting = asyncio.create_task(database._read_pool.get())
        await asyncio.sleep(0)
        assert await asyncio.to_thread(asyncio.run, asked_elsewhere()) == 1
        waiting.cancel()


async def test_a_library_opened_beside_itself_is_checked_by_the_first_alone(
    opened: Opened, tmp_path: Path
) -> None:
    first = await opened("twice.sqlite3")
    assert first.point_reads_inline
    beside = Database(tmp_path / "twice.sqlite3")
    await beside.connect()
    try:
        await asyncio.wait_for(beside.checked(), 5)
        assert not beside.point_reads_inline
        await beside.execute("CREATE TABLE from_beside (id TEXT)")
    finally:
        await beside.close()
    assert await first.fetch_all("SELECT id FROM from_beside") == []


async def test_a_sweep_opens_its_own_connection_once(opened: Opened) -> None:
    database = await opened("swept.sqlite3")
    async with database.sweep() as first:
        assert (await first.execute_fetchall("PRAGMA query_only")) is not None
    async with database.sweep() as second, database.read() as reader:
        assert first is second is not reader


async def test_the_first_reader_is_the_connection_the_last_sweep_left(opened: Opened) -> None:
    database = await opened("lent.sqlite3")
    async with database.sweep() as sweeper:
        pass
    async with database.read() as reader:
        assert reader is sweeper
        async with database.sweep() as another:
            assert another is not reader
    assert database._opened == 1


async def test_a_sweep_under_way_or_waited_for_keeps_its_connection(opened: Opened) -> None:
    database = await opened("lane.sqlite3")
    seen = []
    sweeping = asyncio.Event()

    async def swept() -> None:
        async with database.sweep() as connection:
            seen.append(connection)
            sweeping.set()
            await asyncio.sleep(0)

    first, second = asyncio.create_task(swept()), asyncio.create_task(swept())
    await sweeping.wait()
    readers = []
    while not second.done():
        async with database.read() as reader:
            readers.append(reader)
    await asyncio.gather(first, second)
    assert seen[0] is seen[1]
    assert seen[0] not in readers


async def test_a_sweep_leaves_the_only_reader_to_who_waits_for_it(tmp_path: Path) -> None:
    database = Database(tmp_path / "one_reader.sqlite3", readers=1)
    await database.connect()

    async def reads() -> int:
        async with database.read() as reader:
            return len(list(await reader.execute_fetchall("SELECT 1")))

    try:
        async with database.read():
            waiting = asyncio.create_task(reads())
            for _ in range(3):
                await asyncio.sleep(0)
        async with database.sweep() as sweeper:
            await sweeper.execute_fetchall("SELECT 1")
        try:
            assert await asyncio.wait_for(waiting, 5) == 1
        finally:
            waiting.cancel()
    finally:
        await database.close()


async def test_the_next_one_opened_beside_a_library_takes_the_last_ones_connections(
    opened: Opened, tmp_path: Path
) -> None:
    first = await opened("kept.sqlite3")
    await first.execute("CREATE TABLE put_here (id TEXT)")
    seen = []
    for turn in range(3):
        beside = Database(first.path, readers=1)
        await beside.connect()
        await beside.execute("INSERT INTO put_here (id) VALUES (?)", (str(turn),))
        assert len(await beside.fetch_all("SELECT id FROM put_here")) == turn + 1
        seen.append(list(beside._open_connections))
        await beside.close()
        assert beside._writer is None
        assert not beside._open_connections
    assert len(seen[0]) == 2
    assert seen[0] == seen[1] == seen[2]
    assert first.path in STATE.kept
    await first.close()
    assert first.path not in STATE.kept
    assert [one.name for one in tmp_path.iterdir()] == ["kept.sqlite3"]


async def test_one_closed_in_the_middle_of_a_write_is_not_kept(opened: Opened) -> None:
    first = await opened("writing.sqlite3")
    await first.execute("CREATE TABLE put_here (id TEXT)")
    beside = Database(first.path)
    await beside.connect()
    assert beside._writer is not None
    await beside._writer.execute("INSERT INTO put_here (id) VALUES ('half')")
    await beside.close()
    assert first.path not in STATE.kept
    assert await first.fetch_all("SELECT id FROM put_here") == []


@pytest.mark.starts_empty
async def test_a_marked_test_opens_every_connection(opened: Opened) -> None:
    first, beside = await opened("marked.sqlite3"), await opened("marked.sqlite3")
    for database in (first, beside):
        assert database._opened == DEFAULT_READERS
        assert database.point_reads_inline
