# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tables one statement joins row for row are analysed together, by the boot's form and by the
timer's, so the planner never weighs a fresh count of one against a stale count of the other."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel import db_boot
from sift.kernel.db import ANALYSED_TOGETHER, Database

pytestmark = [pytest.mark.usefixtures("clean_registry"), pytest.mark.unit]

_TABLES = (
    "CREATE TABLE assets (id TEXT PRIMARY KEY, added_at INTEGER)",
    "CREATE TABLE viewer_assets (user_id TEXT, asset_id TEXT, PRIMARY KEY (user_id, asset_id))"
    " WITHOUT ROWID",
    "CREATE TABLE other (id INTEGER PRIMARY KEY, n INTEGER)",
)


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "together.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            for statement in _TABLES:
                await connection.execute(statement)
        await _grow(database, "assets", 0, 100)
        await _grow(database, "viewer_assets", 0, 100)
        await _grow(database, "other", 0, 100)
        async with database.write() as connection:
            await connection.execute("ANALYZE")
        yield database
    finally:
        await database.close()


async def _grow(database: Database, table: str, start: int, count: int) -> None:
    rows = range(start, start + count)
    statement, bound = {
        "assets": ("INSERT INTO assets VALUES (?, ?)", [(f"a{n}", n) for n in rows]),
        "viewer_assets": ("INSERT INTO viewer_assets VALUES ('u', ?)", [(f"a{n}",) for n in rows]),
        "other": ("INSERT INTO other (n) VALUES (?)", [(n,) for n in rows]),
    }[table]
    async with database.write() as connection:
        await connection.executemany(statement, bound)  # nosemgrep: sift-no-string-built-sql


async def _counted(database: Database) -> dict[str, int]:
    rows = await database.fetch_all("SELECT tbl, stat FROM sqlite_stat1")
    told: dict[str, int] = {}
    for row in rows:
        told[str(row[0])] = max(told.get(str(row[0]), 0), int(str(row[1]).split()[0]))
    return told


def test_the_pair_the_page_joins_is_analysed_together() -> None:
    assert ("assets", "viewer_assets") in ANALYSED_TOGETHER
    assert db_boot._with_partners(["assets", "other"]) == ["assets", "other", "viewer_assets"]
    assert db_boot._with_partners(["other"]) == ["other"]
    assert db_boot._partners_left({"assets": "1"}, {"assets": "2"}) == ["viewer_assets"]
    assert db_boot._partners_left({"assets": "1"}, {"assets": "1"}) == []


async def test_the_boot_analyses_a_partner_of_a_stale_table(database: Database) -> None:
    # `assets` grows past the stale factor; its partner only half again, not stale on its own.
    await _grow(database, "assets", 100, 300)
    await _grow(database, "viewer_assets", 100, 50)
    await _grow(database, "other", 100, 50)
    await database.refresh_statistics(reason="test", every_table=True, force=True)
    assert await _counted(database) == {"assets": 400, "viewer_assets": 150, "other": 100}


async def test_the_timer_analyses_the_partner_of_a_table_it_analysed(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _grow(database, "assets", 100, 300)
    await _grow(database, "viewer_assets", 100, 50)
    # What `PRAGMA optimize` may do: analyse one table of the pair and leave the other.
    monkeypatch.setattr(db_boot, "_ANALYZE_WHAT_MOVED", 'ANALYZE "assets"')
    await database.refresh_statistics(reason="test", force=True)
    assert await _counted(database) == {"assets": 400, "viewer_assets": 150, "other": 100}


async def test_no_statistics_at_all_reads_as_nothing_told(tmp_path: Path) -> None:
    database = Database(tmp_path / "bare.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            assert await db_boot._told_of_partners(connection) == {}
    finally:
        await database.close()
