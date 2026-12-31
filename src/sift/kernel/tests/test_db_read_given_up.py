# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read whose asker has gone stops where it is, and its connection serves the next one whole."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (its error, raised by hand)
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel import db_readers
from sift.kernel.db import Database
from sift.kernel.db_held import HeldRead

pytestmark = pytest.mark.anyio

#: Counts for the better part of a minute when nothing stops it.
_ENDLESS = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 200000000) SELECT COUNT(*) FROM n"

#: The same numbers, a row each.
_ROWS = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 200000000) SELECT x FROM n"

#: The same as the rows a held read keeps.
_HELD = HeldRead(
    name="given_up",
    table=("x",),
    columns=("x",),
    given="WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 200000000)",
    select="\nSELECT x FROM n WHERE x < 0",
    read="\nSELECT x FROM temp.given_up",
)


async def _given_up(read: asyncio.Task[object]) -> float:
    """Leave this read once it is under way: the seconds until its connection is free again."""
    await asyncio.sleep(0.2)
    began = time.monotonic()
    read.cancel()
    await asyncio.wait({read}, timeout=20)
    assert read.cancelled()
    return time.monotonic() - began


@pytest.fixture
async def one_reader(tmp_path: Path) -> AsyncIterator[Database]:
    """A library with one read connection, so the next read is on the one given up."""
    database = Database(tmp_path / "one.sqlite3", readers=1)
    await database.connect()
    try:
        yield database
    finally:
        await database.close()


@pytest.mark.parametrize("ask", ["fetch_all", "fetch_one", "fetch_held"])
async def test_a_read_given_up_leaves_its_connection_free(one_reader: Database, ask: str) -> None:
    db = one_reader
    if ask == "fetch_held":
        read = asyncio.ensure_future(db.fetch_held(_HELD, ()))
    else:
        read = asyncio.ensure_future(getattr(db, ask)(_ENDLESS))

    assert await _given_up(read) < 5

    async with asyncio.timeout(5):
        rows = await db.fetch_all("SELECT 7 AS seven")
        async with db.read() as connection:
            assert not connection.in_transaction, "the next reader is held to an older library"
    assert [row["seven"] for row in rows] == [7]


async def test_a_transaction_left_open_by_a_read_given_up_is_closed(one_reader: Database) -> None:
    async def hold() -> None:
        async with one_reader.read() as connection:
            await connection.execute("BEGIN")
            await asyncio.Event().wait()

    await _given_up(asyncio.ensure_future(hold()))

    async with one_reader.read() as connection:
        assert not connection.in_transaction


async def test_a_read_given_up_between_two_rows_does_not_stop_the_next(
    one_reader: Database,
) -> None:
    """Its cursor lives as long as whoever left it, and SQLite stops every statement beside it."""
    left = []

    async def one_row() -> None:
        async with one_reader.read() as connection:
            cursor = await connection.execute(_ROWS)
            left.append(cursor)
            await cursor.fetchone()
            await asyncio.Event().wait()

    await _given_up(asyncio.ensure_future(one_row()))

    for _ in range(3):
        assert [row["seven"] for row in await one_reader.fetch_all("SELECT 7 AS seven")] == [7]
    await one_reader.execute("CREATE TABLE later (x)")
    assert await one_reader.fetch_all("SELECT x FROM later") == []


async def test_a_read_that_cannot_be_stopped_still_gives_its_connection_back(
    one_reader: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(_connection: object) -> bool:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(db_readers, "read_stopped", refuse)

    async def hold() -> None:
        async with one_reader.read():
            await asyncio.Event().wait()

    await _given_up(asyncio.ensure_future(hold()))

    async with asyncio.timeout(5):
        assert [row["seven"] for row in await one_reader.fetch_all("SELECT 7 AS seven")] == [7]


async def test_an_asker_canceled_again_leaves_the_connection_whole(one_reader: Database) -> None:
    """As a task group cancels: on every turn of the loop until its task has ended."""

    async def in_a_transaction() -> None:
        async with one_reader.read() as connection:
            await connection.execute("BEGIN")
            await connection.execute_fetchall("SELECT COUNT(*) FROM sqlite_schema")
            await connection.execute_fetchall(_ENDLESS)

    read = asyncio.ensure_future(in_a_transaction())
    await asyncio.sleep(0.2)
    while not read.done():
        read.cancel()
        await asyncio.sleep(0)

    async with asyncio.timeout(5), one_reader.read() as connection:
        assert not connection.in_transaction, "the next reader is held to an older library"
