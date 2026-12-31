# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read whose asker has gone stops where it is, and its connection serves the next one whole."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.kernel.db_held import HeldRead

pytestmark = pytest.mark.anyio

#: Counts for the better part of a minute when nothing stops it.
_ENDLESS = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 200000000) SELECT COUNT(*) FROM n"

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
