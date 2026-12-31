# SPDX-License-Identifier: AGPL-3.0-or-later
"""The planner keeps no count of a full-text index's pages. An empty index has two rows there, and
by that count SQLite reads the whole table for each merged segment it removes."""

from __future__ import annotations

from itertools import count

from sift.kernel.db import Database

_COUNTED = "SELECT tbl FROM sqlite_stat1 WHERE tbl LIKE '%\\_data' ESCAPE '\\' ORDER BY tbl"
#: How SQLite removes a segment of the library's index, and of one viewer's own.
_REMOVALS = (
    "EXPLAIN QUERY PLAN DELETE FROM assets_fts_data WHERE id >= ? AND id <= ?",
    "EXPLAIN QUERY PLAN DELETE FROM viewer_words_3_data WHERE id >= ? AND id <= ?",
)
_ASKED = count()


async def _plans(database: Database) -> list[str]:
    """Read on the writer, the connection that removes segments. Each asking has a text of its
    own: the driver keeps a statement by its text, and an EXPLAIN kept is not planned again."""
    asked = " " * next(_ASKED)
    found = []
    async with database.write() as connection:
        for removal in _REMOVALS:
            plan_of = removal + asked  # nosemgrep: sift-no-string-built-sql
            # nosemgrep: sift-no-string-built-sql (this module's own text, padded)
            rows = await connection.execute_fetchall(plan_of, (1, 1))
            found.append(list(rows))
    return [" ".join(str(row[3]).split()[0] for row in rows) for rows in found]


async def _counted(database: Database) -> list[str]:
    return [str(row["tbl"]) for row in await database.fetch_all(_COUNTED)]


async def test_an_index_empty_at_the_first_start_removes_segments_by_a_seek(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    await temp_db.refresh_statistics(reason="boot", every_table=True, force=True)

    async with temp_db.write() as connection:
        for number in range(40):
            await connection.execute(
                "INSERT INTO assets_fts (asset_id, title) VALUES (?, ?)",
                (f"a{number}", f"clip number {number}"),
            )
    # The timer's refresh, on an index that has been written and searched.
    await temp_db.fetch_all("SELECT rowid FROM assets_fts WHERE assets_fts MATCH 'clip'")
    await temp_db.refresh_statistics(reason="daily", force=True)

    assert await _counted(temp_db) == []
    assert await _plans(temp_db) == ["SEARCH", "SEARCH"]


async def test_a_start_drops_the_counts_kept_of_every_index(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE")
    assert {"assets_fts_data", "viewer_words_1_data", "viewer_words_16_data"} <= set(
        await _counted(temp_db)
    )
    async with temp_db.write() as connection:
        await connection.execute("PRAGMA schema_version = 100000")
    assert await _plans(temp_db) == ["SCAN", "SCAN"], (
        "this test must begin with the misleading plan"
    )

    await temp_db.initialize_schema()

    assert await _counted(temp_db) == []
    assert await _plans(temp_db) == ["SEARCH", "SEARCH"]


async def test_a_start_with_nothing_to_drop_leaves_the_schema_as_it_was(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE")
    await temp_db.initialize_schema()
    before = await temp_db.fetch_all("PRAGMA schema_version")

    await temp_db.initialize_schema()

    assert [tuple(row) for row in await temp_db.fetch_all("PRAGMA schema_version")] == [
        tuple(row) for row in before
    ]
