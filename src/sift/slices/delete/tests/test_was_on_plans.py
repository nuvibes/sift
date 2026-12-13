# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a delete reads before the links go starts from the files going, whatever the planner was
told: under the synthetic library's statistics (few collection and song rows, many people rows)
SQLite 3.54 walked `collection_items` end to end in its own index order to skip a sort."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.delete.service import _SONG_OF, _WAS_ON

pytestmark = pytest.mark.anyio

#: The synthetic library's figures at 80,000 files (`sift.testing.statement_ledger`), one row per
#: index: the skew a link table and its lookups really have there.
_TOLD = (
    ("asset_people", "ix_asset_people_person", "55952 401"),
    ("asset_people", "sqlite_autoindex_asset_people_1", "55952 1 1"),
    ("asset_tags", "ix_asset_tags_tag", "1425 134"),
    ("asset_tags", "sqlite_autoindex_asset_tags_1", "1425 1 1"),
    ("asset_usernames", "ix_asset_usernames_username", "7592 401"),
    ("asset_usernames", "sqlite_autoindex_asset_usernames_1", "7592 1 1"),
    ("collection_items", "ix_collection_items_asset", "53 1"),
    ("collection_items", "ix_collection_items_first", "53 5 5 1"),
    ("collection_items", "sqlite_autoindex_collection_items_1", "53 5 1"),
    ("song_files", "ix_song_files_song", "106 3 1"),
    ("song_files", "sqlite_autoindex_song_files_1", "106 1"),
    ("people", "sqlite_autoindex_people_1", "692 1"),
    ("tags", "sqlite_autoindex_tags_1", "64 1"),
    ("usernames", "sqlite_autoindex_usernames_1", "107 1"),
    ("sites", "sqlite_autoindex_sites_1", "54 1"),
    ("collections", "sqlite_autoindex_collections_1", "16 1"),
    ("songs", "sqlite_autoindex_songs_1", "99 1"),
)


async def _plan(temp_db: Database, sql: str) -> list[str]:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE")
        await connection.execute("DELETE FROM sqlite_stat1")
        await connection.executemany(
            "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", _TOLD
        )
        await connection.execute("ANALYZE sqlite_schema")
    async with temp_db.read() as reader:
        rows = await reader.execute_fetchall(
            "EXPLAIN QUERY PLAN " + sql,  # nosemgrep: sift-no-string-built-sql
            ('["f1", "f2"]',),
        )
    return [str(row[3]) for row in rows]


@pytest.mark.parametrize("sql", [_WAS_ON, _SONG_OF], ids=["was_on", "song_of"])
async def test_every_link_is_sought_by_the_files_going(temp_db: Database, sql: str) -> None:
    plan = await _plan(temp_db, sql)
    links = [step for step in plan if step.split(" ")[:2] in (["SCAN", "link"], ["SEARCH", "link"])]
    assert links, plan
    assert all(step.startswith("SEARCH link") and "(asset_id=?)" in step for step in links), plan
    walked = [step for step in plan if step.startswith("SCAN") and "json_each" not in step]
    assert walked == [], plan
