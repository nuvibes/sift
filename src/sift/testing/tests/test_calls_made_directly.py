# SPDX-License-Identifier: AGPL-3.0-or-later
"""A call made directly answers as one handed to a thread does, on the thread that asks, and every
other task still gets its turn."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import threading
from pathlib import Path

import pytest

from sift.kernel.db import Database

pytestmark = pytest.mark.integration


async def _whose_thread(database: Database) -> int:
    async with database.write() as connection:
        await connection.create_function("whose", 0, threading.get_ident)
        rows = list(await connection.execute_fetchall("SELECT whose()"))
    return int(rows[0][0])


async def test_without_it_a_call_runs_on_its_connections_thread(temp_db: Database) -> None:
    assert await _whose_thread(temp_db) != threading.get_ident()


@pytest.mark.usefixtures("calls_made_directly")
async def test_with_it_a_call_runs_where_it_is_asked(temp_db: Database) -> None:
    assert await _whose_thread(temp_db) == threading.get_ident()


@pytest.mark.usefixtures("calls_made_directly")
async def test_writes_reads_refusals_and_a_write_put_back(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE put_here (id TEXT PRIMARY KEY)")
    await temp_db.execute("INSERT INTO put_here (id) VALUES ('a')")
    with pytest.raises(sqlite3.IntegrityError):
        await temp_db.execute("INSERT INTO put_here (id) VALUES ('a')")
    with pytest.raises(RuntimeError):
        async with temp_db.write() as connection:
            await connection.execute("INSERT INTO put_here (id) VALUES ('b')")
            raise RuntimeError
    assert [row["id"] for row in await temp_db.fetch_all("SELECT id FROM put_here")] == ["a"]


@pytest.mark.usefixtures("calls_made_directly")
async def test_another_task_gets_its_turn_between_two_calls(temp_db: Database) -> None:
    turns = 0

    async def other() -> None:
        nonlocal turns
        while True:
            turns += 1
            await asyncio.sleep(0)

    beside = asyncio.create_task(other())
    for _ in range(10):
        await temp_db.fetch_one("SELECT 1")
    beside.cancel()
    assert turns >= 10


@pytest.mark.usefixtures("calls_made_directly")
async def test_it_leaves_no_thread_and_no_file_held(tmp_path: Path) -> None:
    before = set(threading.enumerate())
    database = Database(tmp_path / "closed.sqlite3")
    await database.connect()
    await database.fetch_one("SELECT 1")
    await database.close()
    left = [one for one in threading.enumerate() if one not in before and not one.daemon]
    for one in left:
        one.join(5)
    assert not [one for one in left if one.is_alive() and "asyncio" not in one.name]
    (tmp_path / "closed.sqlite3").unlink()
