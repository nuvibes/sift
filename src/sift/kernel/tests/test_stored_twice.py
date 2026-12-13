# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kept list of files stored more than once equals a fresh grouping of every copy after every
kind of write, and its reads cost the same however many files the library holds."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from contextlib import closing
from typing import Any

import pytest

from sift.kernel.content import stored_twice
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Database
from sift.kernel.tests.test_duplicates import add_asset, add_location

pytestmark = pytest.mark.unit

_EPOCH = 1_700_000_000

_FRESH = """
SELECT asset_id, COALESCE(SUM(size_bytes), 0) - COALESCE(MAX(size_bytes), 0) AS extra
  FROM asset_locations
 WHERE status = 'present'
 GROUP BY asset_id
HAVING COUNT(*) > 1
 ORDER BY asset_id
"""


@pytest.fixture
async def db(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        ("root", "root", "/library/root", _EPOCH),
    )
    return temp_db


async def _agree(db: Database) -> tuple[int, int]:
    fresh = [(row["asset_id"], row["extra"]) for row in await db.fetch_all(_FRESH)]
    kept = [
        (row["asset_id"], row["extra"])
        for row in await db.fetch_all("SELECT asset_id, extra FROM stored_twice ORDER BY asset_id")
    ]
    assert kept == fresh
    totals = await DuplicateReads(db).redundant_totals()
    assert (totals.assets, totals.reclaimable_bytes) == (len(fresh), sum(e for _, e in fresh))
    return totals.assets, totals.reclaimable_bytes


async def test_a_library_at_the_current_version_is_left_as_it_is(db: Database) -> None:
    await add_asset(db, "a")
    await add_location(db, "a", "x/a1.mp4", size_bytes=100)
    await add_location(db, "a", "y/a2.mp4", size_bytes=300)
    async with db.write() as connection:
        await connection.execute("DELETE FROM stored_twice")
        await stored_twice.initialize(connection, on_disk=1)
    assert await db.fetch_all("SELECT asset_id FROM stored_twice") == []


async def test_the_kept_list_is_a_fresh_grouping_after_every_kind_of_write(db: Database) -> None:
    for one in ("a", "b", "c"):
        await add_asset(db, one)
    first = await add_location(db, "a", "x/a1.mp4", size_bytes=100)
    assert await _agree(db) == (0, 0)
    await add_location(db, "a", "y/a2.mp4", size_bytes=300)
    assert await _agree(db) == (1, 100)
    await add_location(db, "a", "z/a3.mp4", size_bytes=None)
    await add_location(db, "b", "x/b1.mp4", size_bytes=50)
    gone = await add_location(db, "b", "y/b2.mp4", size_bytes=50, status="missing")
    assert await _agree(db) == (1, 100)

    await db.execute("UPDATE asset_locations SET status = 'present' WHERE id = ?", (gone,))
    assert await _agree(db) == (2, 150)
    await db.execute("UPDATE asset_locations SET size_bytes = 500 WHERE id = ?", (first,))
    assert await _agree(db) == (2, 350)
    await db.execute("UPDATE asset_locations SET status = 'missing' WHERE id = ?", (gone,))
    assert await _agree(db) == (1, 300)
    # The copy moves to another file: "a" keeps two copies, one of no known size, so it frees 0.
    await db.execute("UPDATE asset_locations SET asset_id = 'c' WHERE id = ?", (first,))
    await add_location(db, "c", "x/c1.mp4", size_bytes=10)
    assert await _agree(db) == (2, 10)
    await db.execute("DELETE FROM asset_locations WHERE id = ?", (first,))
    assert await _agree(db) == (1, 0)

    # A file leaving takes its copies by cascade.
    await add_location(db, "b", "z/b3.mp4", size_bytes=70)
    assert await _agree(db) == (2, 50)
    await db.execute("DELETE FROM assets WHERE id = 'b'")
    assert await _agree(db) == (1, 0)


async def test_a_trigger_gone_is_put_back_at_boot_and_the_list_taken_again(db: Database) -> None:
    await add_asset(db, "a")
    await db.execute("DROP TRIGGER stored_twice_copy_added")
    await add_location(db, "a", "x/a1.mp4", size_bytes=100)
    await add_location(db, "a", "y/a2.mp4", size_bytes=100)
    assert (await DuplicateReads(db).redundant_totals()).assets == 0

    async with db.write() as connection:
        await stored_twice.keep_the_list(connection)
    assert await _agree(db) == (1, 100)
    await add_location(db, "a", "z/a3.mp4", size_bytes=100)
    assert await _agree(db) == (1, 200)

    async with db.write() as connection:
        await stored_twice.keep_the_list(connection)
    assert await _agree(db) == (1, 200)


def _steps(path: Any, sql: str, params: dict[str, Any]) -> int:
    counted = [0]

    def step() -> int:
        counted[0] += 1
        return 0

    with closing(sqlite3.connect(path)) as connection:
        connection.set_progress_handler(step, 1)
        connection.execute(sql, params).fetchall()
    return counted[0]


async def _library(db: Database, start: int, files: int) -> None:
    """Files with one copy each, and every tenth stored twice."""
    async with db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
            [(f"f{n:06d}", f"digest-{n}", _EPOCH) for n in range(start, start + files)],
        )
        await connection.executemany(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, size_bytes,"
            " status, first_seen_at, last_seen_at) VALUES (?, ?, 'root', ?, ?, 10, 'present', ?, ?)",
            [
                (f"l{n:06d}-{k}", f"f{n:06d}", f"{k}/{n}.mp4", f"{n}.mp4", _EPOCH, _EPOCH)
                for n in range(start, start + files)
                for k in range(2 if n % 10 == 0 else 1)
            ],
        )


async def test_the_totals_and_the_first_page_cost_the_same_on_a_library_four_times_the_size(
    db: Database,
) -> None:
    from sift.kernel.content.duplicates import _REDUNDANCIES_PAGE, _REDUNDANT_TOTALS

    asked: tuple[tuple[str, dict[str, Any]], ...] = (
        (_REDUNDANT_TOTALS, {}),
        (stored_twice.PAGE, {"limit": 1, "offset": 0}),
        (_REDUNDANCIES_PAGE, {"limit": 1, "offset": 0}),
        (stored_twice.POSITION, {"asset_id": "f000000"}),
    )
    await _library(db, 0, 100)
    small = [_steps(db.path, sql, params) for sql, params in asked]
    await _library(db, 100, 300)
    large = [_steps(db.path, sql, params) for sql, params in asked]
    assert await _agree(db) == (40, 400)
    assert large == small
    assert all(small)
