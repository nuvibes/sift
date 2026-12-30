# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tag's own walls reach its files by the tag, not by walking every file any tag is on, where a
library has many tags and one of them is on most of its files."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

#: 500 tags over 80,000 files, one on nine files in ten.
_SKEWED = (
    ("asset_tags", "ix_asset_tags_tag", "101940 204"),
    ("asset_tags", "sqlite_autoindex_asset_tags_1", "101940 2 1"),
    ("tags", "sqlite_autoindex_tags_1", "500 1"),
)


@pytest.mark.parametrize("wall", ["people", "sites", "collections", "photo_sets"])
async def test_a_tags_wall_seeks_the_files_by_the_tag(
    wall: str,
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE")
        await connection.executemany(
            "DELETE FROM sqlite_stat1 WHERE idx = ?", [(index,) for _table, index, _told in _SKEWED]
        )
        await connection.executemany("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", _SKEWED)
        await connection.execute("ANALYZE sqlite_schema")
    sent: list[tuple[str, Any]] = []
    fetch_all = temp_db.fetch_all

    async def heard(sql: str, params: Any = (), **more: Any) -> list[Any]:
        sent.append((sql, params))
        return await fetch_all(sql, params, **more)

    monkeypatch.setattr(temp_db, "fetch_all", heard)
    listed: Any = {
        "people": access.suggest_people,
        "sites": access.list_sites,
        "collections": access.list_collections,
        "photo_sets": access.list_photo_sets,
    }[wall]
    await listed(actors.admin, asset_filter=AssetFilter(where=Where("tags", (world.tag,))))
    ((sql, params),) = sent
    # On the connection that was told: another keeps the statistics it opened with.
    async with temp_db.write() as connection:
        rows = await connection.execute_fetchall(
            "EXPLAIN QUERY PLAN " + sql,  # nosemgrep: sift-no-string-built-sql
            params,
        )
    plan = [str(row[3]) for row in rows]
    assert any(step.startswith("SEARCH t USING INDEX ix_asset_tags_tag") for step in plan), plan
    assert not any(step.split()[:2] == ["SCAN", "t"] for step in plan), plan
