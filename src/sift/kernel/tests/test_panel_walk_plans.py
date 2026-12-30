# SPDX-License-Identifier: AGPL-3.0-or-later
"""The filter panel under one thing walks that thing's files once: every column, the ones read
from their own links among them, is an arm of one statement over the kept files, and under a real
library's statistics each arm reaches its links from the file, never the link table whole, and
reads no verdict or file row the walk already kept."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any

import pytest

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.db import Database, HeldRead
from sift.kernel.db_held import table_for
from sift.kernel.db_two_texts import Choosing
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _ways, library
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

_PANEL = ("people", "in", "media", "tags", "sites", "collections", "filetype")

#: A real library's statistics (309,205 files) for every table the panel's walk reads.
_REAL = (
    ("assets", "sqlite_autoindex_assets_1", "309205 1"),
    ("assets", "ix_assets_media", "309205 201"),
    ("viewer_assets", "viewer_assets", "309205 401 1"),
    ("asset_people", "sqlite_autoindex_asset_people_1", "142314 2 1"),
    ("asset_people", "ix_asset_people_person", "142314 201"),
    ("people", "sqlite_autoindex_people_1", "426 1"),
    ("asset_locations", "ix_loc_asset", "366212 2"),
    ("asset_locations", "ix_loc_folder_files", "366212 267 2"),
    ("folders", "sqlite_autoindex_folders_1", "1014 1"),
    ("asset_usernames", "sqlite_autoindex_asset_usernames_1", "49562 1 1"),
    ("asset_usernames", "ix_asset_usernames_username", "49562 411"),
    ("usernames", "sqlite_autoindex_usernames_1", "115 1"),
    ("sites", "sqlite_autoindex_sites_1", "6 1"),
    ("asset_tags", "sqlite_autoindex_asset_tags_1", "8 1 1"),
    ("asset_tags", "ix_asset_tags_tag", "8 2"),
    ("tags", "sqlite_autoindex_tags_1", "3 1"),
    ("collection_items", "sqlite_autoindex_collection_items_1", "377 189 1"),
    ("collection_items", "ix_collection_items_asset", "377 2"),
    ("collections", "sqlite_autoindex_collections_1", "2 1"),
)


async def _site_library(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> list[str]:
    """The kinds library with every file filed under the world's Site, and one tag on one file:
    fewer files carry a tag than the Site holds, so the tags column is read from its own links."""
    files = await library(temp_db, access, world, actors)
    for asset_id in files:
        await temp_db.execute(
            "INSERT OR IGNORE INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (asset_id, world.username),
        )
    await temp_db.execute(
        "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (files[4], world.tag)
    )
    return files


async def _walked(
    temp_db: Database,
    access: Repository,
    viewer: Any,
    world: World,
    monkeypatch: Any,
    asked: Where | None = None,
) -> list[tuple[str | HeldRead, Any]]:
    """The statements one panel sends that group files, with their binds: under `asked`, else
    under the Site and a second Site. Under one Site alone the columns are read off the counts
    kept under it; under two, no kept count holds the answer and the files are walked."""
    sent: list[tuple[str | HeldRead, Any]] = []
    fetch_all, fetch_held = temp_db.fetch_all, temp_db.fetch_held

    async def heard(sql: Any, *args: Any, **kwargs: Any) -> Any:
        sent.append((str(getattr(sql, "sql", sql)), args[0] if args else None))
        return await fetch_all(sql, *args, **kwargs)

    async def held_once(held: HeldRead, params: Any) -> Any:
        sent.append((held, params))
        return await fetch_held(held, params)

    with monkeypatch.context() as patched:
        patched.setattr(temp_db, "fetch_all", heard)
        patched.setattr(temp_db, "fetch_held", held_once)
        await access.facet_columns(
            viewer,
            list(_PANEL),
            asset_filter=AssetFilter(where=asked or Where("sites", (world.site, new_id()))),
        )
    return [(one, params) for one, params in sent if "facet_value" in str(getattr(one, "sql", one))]


async def test_a_panel_under_a_site_is_one_walk_of_its_files(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The columns read from their own links ride the walk the others make: one statement. The
    admin's three ways: the guest is refused the Site, so nothing of theirs is walked."""
    await _site_library(temp_db, access, world, actors)
    for viewer in _ways(actors)[:3]:
        grouped = await _walked(temp_db, access, viewer, world, monkeypatch)
        assert len(grouped) == 1, grouped
        assert isinstance(grouped[0][0], HeldRead)


async def test_a_panel_under_a_tag_is_one_walk_of_its_files(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fewer files are in a Collection than carry the tag, so that column could be read from its
    own links; beside columns that walk the tag's files it joins their walk."""
    for asset_id in await library(temp_db, access, world, actors):
        await temp_db.execute(
            "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
            (asset_id, world.tag),
        )
    asked = Where("tags", (world.tag,))
    for viewer in _ways(actors)[:3]:
        grouped = await _walked(temp_db, access, viewer, world, monkeypatch, asked)
        assert len(grouped) == 1, grouped


async def test_each_arm_walks_its_links_from_the_kept_files_under_real_statistics(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _site_library(temp_db, access, world, actors)
    [(held, params)] = await _walked(temp_db, access, actors.admin, world, monkeypatch)
    assert isinstance(held, HeldRead)
    connection = sqlite3.connect(temp_db.path, factory=Choosing)
    try:
        connection.execute("ANALYZE")
        for table, index, stat in _REAL:
            connection.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
            connection.execute("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", (table, index, stat))
        connection.commit()
        connection.execute("ANALYZE sqlite_schema")
        table_for(connection, held)
        plans = [
            # nosemgrep: sift-no-string-built-sql
            [str(row[3]) for row in connection.execute("EXPLAIN QUERY PLAN " + sql, params)]
            for sql in (held.fill, held.read)
        ]
    finally:
        connection.close()
    # A link table read whole is a walk of the library's links per column, and the kept files
    # sought through an index built for them means the walk started from the links.
    links = ("SCAN fxa", "SCAN fxl", "SCAN fxc", "SEARCH a USING AUTOMATIC")
    kept, read = plans
    assert not [step for step in kept + read if step.startswith(links)], plans
    # The verdict and the file's row are read once, where the files are kept, and by no arm.
    for once in ("SEARCH v ", "SEARCH a "):
        assert sum(step.startswith(once) for step in kept) == 1, kept
        assert not [step for step in read if step.startswith(once)], read
    # Every arm walks the kept files once: the columns, their Has rows, the folders, the total.
    arms = held.read.split("\nUNION ALL\n")
    walks = [step for step in read if step in ("SCAN a", "SCAN kept")]
    assert len(walks) == len(arms) == 12, read
