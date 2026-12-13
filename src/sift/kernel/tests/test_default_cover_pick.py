# SPDX-License-Identifier: AGPL-3.0-or-later
"""The default cover's pick is a seek on its kind's index, stopping at the first file that passes,
and a catalog at version 91 is given the indexes."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel

from sift.kernel.access import default_covers, schema
from sift.kernel.db import Database
from sift.testing.fixtures import World

_INDEXES = ("ix_asset_people_first", "ix_collection_items_first", "ix_psi_first")


async def test_each_kinds_pick_reads_its_index_in_order(temp_db: Database, world: World) -> None:
    for kind, index in zip(default_covers._KINDS, _INDEXES, strict=True):
        pick = default_covers._first(kind)
        # Fixed names from the module: nothing from outside reaches the text.
        plan = await temp_db.fetch_all(
            f"EXPLAIN QUERY PLAN SELECT ({pick}) FROM {kind.table}"  # noqa: S608 # nosemgrep: sift-no-string-built-sql
        )
        steps = [str(row["detail"]) for row in plan]
        assert any(index in step for step in steps), (kind.word, steps)
        assert not any("TEMP B-TREE" in step for step in steps), (kind.word, steps)


#: Statistics a library can carry: the kinds of file read as selective, a person's filings as many.
_STAT = "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)"

_SKEWED = (
    ("assets", "ix_assets_media", "80000 201"),
    ("assets", "sqlite_autoindex_assets_1", "80000 1"),
    ("asset_people", "ix_asset_people_first", "55952 401 401 1"),
    ("asset_people", "ix_asset_people_person", "55952 401"),
    ("asset_people", "sqlite_autoindex_asset_people_1", "55952 1 1"),
    ("collection_items", "ix_collection_items_first", "53000 5000 5000 1"),
    ("photo_set_items", "ix_psi_first", "49190 769 769 769 1"),
    ("asset_locations", "ix_loc_present", "91721 2 2"),
)


async def test_each_pick_walks_its_filings_whatever_the_statistics_say(
    temp_db: Database, world: World
) -> None:
    """Under statistics that make an image look rare, a pick still starts from the entity's own
    filings in order and stops at the first that passes: never from every file of a kind."""
    await temp_db.execute("ANALYZE")
    await temp_db.execute("DELETE FROM sqlite_stat1")
    # Samples of the few files here, where the engine keeps them, would outweigh the statistics.
    if await temp_db.fetch_all("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat4'"):
        await temp_db.execute("DELETE FROM sqlite_stat4")
    for table, index, stat in _SKEWED:
        await temp_db.execute(_STAT, (table, index, stat))
    # A connection of its own, which reads the statistics afresh.
    connection = sqlite3.connect(temp_db.path)
    try:
        connection.execute("ANALYZE sqlite_schema")
        for kind in default_covers._KINDS:
            pick = default_covers._first(kind)
            # Fixed names from the module: nothing from outside reaches the text. As a trigger
            # asks it, for the one row it changes, and as a read of every row.
            for asked in (
                f"UPDATE {kind.table} SET cover_asset_id = ({pick}) WHERE id = 'x'",  # noqa: S608
                f"SELECT ({pick}) FROM {kind.table}",  # noqa: S608
            ):
                # nosemgrep: sift-no-string-built-sql
                plan = connection.execute("EXPLAIN QUERY PLAN " + asked).fetchall()
                steps = [str(row[3]) for row in plan]
                assert not any("ix_assets_media" in step for step in steps), (kind.word, steps)
                assert any(step.startswith("SEARCH m USING") for step in steps), (kind.word, steps)
    finally:
        connection.close()


async def test_a_catalog_at_version_95_has_its_picks_made_again(
    temp_db: Database, world: World
) -> None:
    """A library whose picks join `assets` the planner's way is given the ones its filings drive."""
    picks = (
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
        " AND substr(name, 1, 14) = 'default_cover_' AND sql LIKE ?"
    )
    rows = await temp_db.fetch_all(picks, ("%CROSS JOIN assets a ON a.id = m.asset_id%",))
    assert rows
    for row in rows:
        # The library's own trigger text, read back: nothing from outside reaches it.
        drop = f'DROP TRIGGER "{row["name"]}"'
        await temp_db.execute(drop)  # nosemgrep: sift-no-string-built-sql
        older = str(row["sql"]).replace("CROSS JOIN assets a ON", "JOIN assets a ON")
        await temp_db.execute(older)  # nosemgrep: sift-no-string-built-sql
    async with temp_db.write() as connection:
        await schema.initialize_catalog(connection, 95)
    made = await temp_db.fetch_all(picks, ("%CROSS JOIN assets a ON a.id = m.asset_id%",))
    assert {str(one["name"]) for one in made} == {str(one["name"]) for one in rows}


async def test_a_catalog_at_version_91_is_given_the_picks_indexes(
    temp_db: Database, world: World
) -> None:
    for index in _INDEXES:
        # Fixed names from the module: nothing from outside reaches the text.
        await temp_db.execute(f"DROP INDEX {index}")  # nosemgrep: sift-no-string-built-sql
    for _ in range(2):
        async with temp_db.write() as connection:
            await schema.initialize_catalog(connection, 91)
    found = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE '%_first'"
    )
    assert {str(row["name"]) for row in found} >= set(_INDEXES)
