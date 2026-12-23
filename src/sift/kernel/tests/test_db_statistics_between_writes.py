# SPDX-License-Identifier: AGPL-3.0-or-later
"""The refresh behind the start counts a table at a time: a write asked for while it runs waits
for one table, never for all of them."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import Context
from pathlib import Path

import pytest

from sift.kernel.db import Connection, Database

pytestmark = pytest.mark.integration

_MAKE = (
    "CREATE TABLE stale_a (n INTEGER)",
    "CREATE TABLE stale_b (n INTEGER)",
    "CREATE TABLE stale_c (n INTEGER)",
    "CREATE TABLE stale_d (n INTEGER)",
    "CREATE TABLE pressed (n INTEGER)",
    "INSERT INTO stale_a VALUES (1)",
    "INSERT INTO stale_b VALUES (1)",
    "INSERT INTO stale_c VALUES (1)",
    "INSERT INTO stale_d VALUES (1)",
)


async def test_a_write_asked_for_during_the_refresh_waits_for_one_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "s.sqlite3")
    await database.connect()
    turns: list[str] = []
    pressing: list[asyncio.Task[None]] = []
    real = database.write

    async def press() -> None:
        async with real() as connection:
            await connection.execute("INSERT INTO pressed VALUES (1)")
            turns.append("press")

    @asynccontextmanager
    async def counted() -> AsyncIterator[Connection]:
        async with real() as connection:
            turns.append("table")
            if not pressing:
                pressing.append(asyncio.create_task(press(), context=Context()))
                # A turn of the loop, so the press is queued for the writer before it is let go.
                await asyncio.sleep(0)
                await asyncio.sleep(0)
            yield connection

    try:
        async with real() as connection:
            for statement in _MAKE:
                await connection.execute(statement)
        monkeypatch.setattr(database, "write", counted)
        assert await database.refresh_statistics(reason="boot", every_table=True, force=True)
        await pressing[0]
    finally:
        await database.close()

    assert turns.count("table") >= 4
    assert turns[:3] == ["table", "press", "table"]
