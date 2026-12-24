# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rows held once for a read of many parts: one picture of the library, seen by that read alone,
gone from the connection however the read ends, with the library's file still closed to writes."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.db import Database, HeldRead

pytestmark = pytest.mark.anyio

#: Longer than any wait here takes, so a test that would hang fails instead.
_LONGEST = 20.0


def _read(select: str = "\nSELECT n FROM things", read: str = "") -> HeldRead:
    counted = "\nSELECT COUNT(*) FROM kept\nUNION ALL\nSELECT COUNT(*) FROM kept k WHERE k.n > 1"
    return HeldRead(
        "kept", ("n", "other"), ("n",), "WITH none(x) AS (SELECT 1)", select, read or counted
    )


@pytest.fixture
async def things(tmp_path: Path) -> AsyncIterator[Database]:
    """Three rows, behind one read connection, so each read borrows the one before it gave back."""
    database = Database(tmp_path / "things.sqlite3", readers=1)
    await database.connect()
    try:
        await database.execute("CREATE TABLE things (n INTEGER)")
        await database.execute("INSERT INTO things VALUES (1), (2), (3)")
        yield database
    finally:
        await database.close()


async def _asked(database: Database, sql: str) -> list[Any]:
    async with database.read() as connection:
        return [row[0] for row in await connection.execute_fetchall(sql)]


async def _called(database: Database, name: str, call: Any) -> None:
    async with database.read() as connection:
        await connection.create_function(name, 0, call)


async def _left(database: Database) -> tuple[int, bool]:
    """The rows left in the table, and whether a transaction is open."""
    async with database.read() as connection:
        [(rows,)] = await connection.execute_fetchall("SELECT COUNT(*) FROM temp.kept")
        return rows, connection.in_transaction


async def test_a_held_read_answers_and_leaves_no_row(things: Database) -> None:
    for _ in range(2):
        assert [row[0] for row in await things.fetch_held(_read(), {})] == [3, 2]
        assert await _left(things) == (0, False)
    # The answer of the one statement it stands for.
    assert await _asked(things, _read().sql) == [3, 2]


async def test_the_table_is_made_once_and_its_file_gives_its_pages_back(things: Database) -> None:
    await things.fetch_held(_read(), {})
    made = await _asked(things, "PRAGMA temp.schema_version")
    empty = await _asked(things, "PRAGMA temp.page_count")
    many = "\nSELECT value FROM json_each('[" + ",".join(["7"] * 20_000) + "]')"
    held = "\nSELECT page_count FROM pragma_page_count('temp')"
    [(pages,)] = await things.fetch_held(_read(many, held), {})
    assert pages > 20 + empty[0]
    # A temporary table made again would prepare every statement of the connection again.
    assert await _asked(things, "PRAGMA temp.schema_version") == made
    assert await _asked(things, "PRAGMA temp.page_count") == empty


@pytest.mark.parametrize("fails", ["fill", "read"])
async def test_a_read_that_fails_leaves_no_row(things: Database, fails: str) -> None:
    def refuse() -> int:
        raise ValueError("no")

    await things.fetch_held(_read(), {})
    await _called(things, "refuse", refuse)
    broken = (
        _read("\nSELECT CASE WHEN n = 3 THEN refuse() ELSE n END FROM things")
        if fails == "fill"
        else _read(read="\nSELECT refuse() FROM kept")
    )
    with pytest.raises(sqlite3.OperationalError):
        await things.fetch_held(broken, {})
    assert await _left(things) == (0, False)
    assert [row[0] for row in await things.fetch_held(_read(), {})] == [3, 2]


async def test_a_read_whose_transaction_ended_itself_says_what_ended_it(things: Database) -> None:
    await things.fetch_held(_read(), {})
    async with things.read() as connection:
        await connection.execute(
            "CREATE TEMP TRIGGER ends BEFORE INSERT ON kept"
            " BEGIN SELECT RAISE(ROLLBACK, 'the disk is full'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="the disk is full"):
        await things.fetch_held(_read(), {})
    assert await _left(things) == (0, False)


async def test_a_read_nobody_waits_for_any_more_leaves_no_row(things: Database) -> None:
    reading, go_on = threading.Event(), threading.Event()

    def pause() -> int:
        reading.set()
        return int(go_on.wait(_LONGEST))

    await _called(things, "pause", pause)
    paused = _read(read="\nSELECT pause()\nUNION ALL\nSELECT n FROM kept")
    asked = asyncio.create_task(things.fetch_held(paused, {}))
    assert await asyncio.to_thread(reading.wait, _LONGEST)
    asked.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asked
    # The next borrower's read, asked while the first is still on the connection's thread.
    after = asyncio.create_task(things.fetch_held(_read("\nSELECT 9"), {}))
    await asyncio.sleep(0)
    go_on.set()
    assert [row[0] for row in await after] == [1, 1]
    assert await _left(things) == (0, False)


async def test_a_write_between_the_fill_and_the_last_part_is_in_no_part(things: Database) -> None:
    def land() -> int:
        beside = sqlite3.connect(things.path, timeout=_LONGEST)
        try:
            with beside:
                beside.execute("INSERT INTO things VALUES (4)")
        finally:
            beside.close()
        return -1

    await _called(things, "land", land)
    # Once as the files are held, once as they are read.
    held = _read(
        "\nSELECT n FROM things UNION ALL SELECT land()",
        "\nSELECT COUNT(*) FROM things\nUNION ALL\nSELECT land()\nUNION ALL\n"
        "SELECT COUNT(*) FROM things\nUNION ALL\nSELECT COUNT(*) FROM kept WHERE n > 0",
    )
    assert [row[0] for row in await things.fetch_held(held, {})] == [3, -1, 3, 3]
    # Both landed: the next read holds them, in every part.
    assert [row[0] for row in await things.fetch_held(_read(), {})] == [5, 4]


async def test_two_held_reads_together_never_see_each_others_rows(tmp_path: Path) -> None:
    database = Database(tmp_path / "two.sqlite3", readers=2)
    await database.connect()
    both = threading.Barrier(2, timeout=_LONGEST)
    try:
        async with database.read() as one, database.read() as other:
            for connection in (one, other):
                await connection.create_function("meet", 0, lambda: both.wait() * 0)
        # Each waits for the other between its fill and its count.
        read = "\nSELECT meet()\nUNION ALL\nSELECT n FROM kept"
        fills = ("\nSELECT 11", "\nSELECT 22")
        asked = [database.fetch_held(_read(fill, read), {}) for fill in fills]
        answers = await asyncio.gather(*asked)
        assert [[row[0] for row in rows] for rows in answers] == [[0, 11], [0, 22]]
    finally:
        await database.close()


async def test_the_library_is_still_closed_to_the_connections_writes(things: Database) -> None:
    await things.fetch_held(_read(), {})
    async with things.read() as connection:
        for write in (
            "INSERT INTO things VALUES (5)",
            "CREATE TABLE more (n)",
            "DELETE FROM things",
        ):
            with pytest.raises(sqlite3.OperationalError, match="readonly database"):
                await connection.execute(write)
            await connection.rollback()
    assert await _asked(things, "SELECT COUNT(*) FROM things") == [3]
