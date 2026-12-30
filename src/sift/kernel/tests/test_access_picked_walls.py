# SPDX-License-Identifier: AGPL-3.0-or-later
"""The collections and songs one file is in are read from that file: under the synthetic library's
statistics (few collection and song rows) SQLite 3.54 walked the link table end to end in its own
index order, testing each row against the file asked about."""

from __future__ import annotations

import re

import pytest

from sift.kernel.access.related import related_filter
from sift.kernel.access.repository.wall_collections import collections_query
from sift.kernel.access.repository.wall_songs import songs_query
from sift.kernel.db import Database

pytestmark = pytest.mark.anyio

#: The synthetic library's figures at 80,000 files (`sift.testing.statement_ledger`), one row per
#: index of the tables these statements read.
_TOLD = (
    ("asset_people", "ix_asset_people_person", "55952 401"),
    ("asset_people", "sqlite_autoindex_asset_people_1", "55952 1 1"),
    ("asset_tags", "ix_asset_tags_tag", "1425 134"),
    ("asset_tags", "sqlite_autoindex_asset_tags_1", "1425 1 1"),
    ("collection_items", "ix_collection_items_asset", "53 1"),
    ("collection_items", "ix_collection_items_first", "53 5 5 1"),
    ("collection_items", "sqlite_autoindex_collection_items_1", "53 5 1"),
    ("song_files", "ix_song_files_song", "106 3 1"),
    ("song_files", "sqlite_autoindex_song_files_1", "106 1"),
    ("collections", "sqlite_autoindex_collections_1", "16 1"),
    ("songs", "sqlite_autoindex_songs_1", "99 1"),
)

_LINKS = {"collections": ("ci", collections_query), "songs": ("sf", songs_query)}


async def _plan(temp_db: Database, sql: str, params: dict[str, object]) -> list[str]:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE")
        await connection.execute("DELETE FROM sqlite_stat1")
        await connection.executemany(
            "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", _TOLD
        )
        await connection.execute("ANALYZE sqlite_schema")
        # On the connection that was told: another keeps the statistics it opened with.
        rows = await connection.execute_fetchall(
            "EXPLAIN QUERY PLAN " + sql,  # nosemgrep: sift-no-string-built-sql
            params,
        )
    return [str(row[3]) for row in rows]


@pytest.mark.parametrize("wall", sorted(_LINKS))
async def test_the_walls_one_file_is_in_seek_its_links_by_the_file(
    temp_db: Database, wall: str
) -> None:
    alias, query = _LINKS[wall]
    where, bound = related_filter(asset="f1").predicate()
    sql = query(where)
    # Driven from the file, which SQLite 3.50 finds on its own and 3.54 does not.
    assert f"pick CROSS JOIN {'collection_items' if wall == 'collections' else 'song_files'}" in sql
    names = {name.lstrip(":") for name in re.findall(r":\w+", sql)}
    plan = await _plan(temp_db, sql, {name: bound.get(name) for name in names})
    links = [step for step in plan if step.split(" ")[:2] in (["SCAN", alias], ["SEARCH", alias])]
    assert links, plan
    assert all(step.startswith(f"SEARCH {alias}") and "(asset_id=?)" in step for step in links)
