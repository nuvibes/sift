# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's Sites and type columns read off stored counts: whole, per kind of file and
per viewer's views, the same columns the files give after every kind of write, for every viewer;
filled after start-up from where a stop left them; reading as many rows at two library sizes."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import AllOf, AssetFilter, Repository, Viewer, Where, visibility
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access.repository.asset_facets import (
    BY_VIEWED_COLUMNS,
    BY_VIEWED_PRESENCE,
    STORED_COLUMNS,
)
from sift.kernel.access.repository.facets_by_kind import BY_KIND_COLUMNS, BY_KIND_PRESENCE
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.access.visibility_by_viewed import VIEWED_FILE_KINDS
from sift.kernel.db import Database
from sift.kernel.db_two_texts import Choosing
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.tests.test_columns_of_kinds import (
    _ALWAYS,
    _KIND_SETS,
    _file,
    _Heard,
    _nothing_differs,
    _steps,
    _ways,
    library,
)
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.anyio

_FACETS = ("sites", "filetype")

#: The resume setting the reads bind.
_MINIMUM = 60_000

_VIEW = (
    "INSERT INTO asset_user_state (asset_id, user_id, view_count, last_viewed_at, updated_at)"
    " VALUES (?, ?, 1, ?, 0) ON CONFLICT (asset_id, user_id) DO UPDATE"
    " SET view_count = view_count + 1, last_viewed_at = excluded.last_viewed_at"
)


async def _site(db: Database, name: str, parent: str | None = None) -> str:
    site_id = new_id()
    await db.execute(
        "INSERT INTO sites (id, name, name_sort, parent_id, created_at) VALUES (?, ?, ?, ?, 0)",
        (site_id, name, sort_key(name), parent),
    )
    return site_id


async def _username(db: Database, site: str | None, name: str) -> str:
    username_id = new_id()
    await db.execute(
        "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, ?, ?, 0)",
        (username_id, site, name, sort_key(name)),
    )
    return username_id


async def _filed(db: Database, asset_id: str, *usernames: str) -> None:
    for username_id in usernames:
        await db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (asset_id, username_id),
        )


class _Shelf:
    """What `files_of` made: the files, the Sites and the usernames."""

    def __init__(self, files: list[str], sites: dict[str, str], names: dict[str, str]) -> None:
        self.files, self.sites, self.names = files, sites, names


async def files_of(db: Database, access: Repository, world: World, actors: Actors) -> _Shelf:
    """`library`'s files given types and Sites: a network over two Sites, a Site hidden by the
    admin and one under a hidden network for the guest, a file filed twice under one Site, a
    username on no Site, an empty and a mixed-case type."""
    files = await library(db, access, world, actors)
    network = await _site(db, "Net")
    sites = {
        "near": await _site(db, "Near", network),
        "far": await _site(db, "Far", network),
        "lone": await _site(db, "Lone"),
    }
    names = {
        "near_a": await _username(db, sites["near"], "na"),
        "near_b": await _username(db, sites["near"], "nb"),
        "far": await _username(db, sites["far"], "fa"),
        "lone": await _username(db, sites["lone"], "lo"),
        "none": await _username(db, None, "nowhere"),
    }
    for index, asset_id in enumerate(files):
        kind = ("JPG", "png", "", "jpg", None)[index % 5]
        await db.execute("UPDATE assets SET container = ? WHERE id = ?", (kind, asset_id))
    await db.execute("UPDATE assets SET container = 'gif' WHERE id = ?", (world.loose,))
    await _filed(db, files[0], names["near_a"], names["near_b"])
    await _filed(db, files[1], names["far"])
    await _filed(db, files[2], names["lone"], names["far"])
    for index in (3, 4, 5):
        await _filed(db, files[index], names["near_a"])
    await _filed(db, files[6], names["none"])
    await _filed(db, files[7], names["lone"])
    await _filed(db, world.loose, names["far"])
    await hide(db, "site", sites["lone"], actors.admin.id)
    await hide(db, "site", network, actors.guest.id)
    for asset_id in files[:8]:
        await db.execute(_VIEW, (asset_id, actors.admin.id, 5))
    for asset_id in files[2:6]:
        await db.execute(_VIEW, (asset_id, actors.guest.id, 6))
    return _Shelf(files, sites | {"network": network}, names)


def _opened(*more: Any) -> AssetFilter:
    asked = Where("opened") if not more else AllOf((Where("opened"), *more))
    return AssetFilter(where=asked, resume_min_ms=_MINIMUM)


async def columns_agree(access: Repository, actors: Actors) -> None:
    """Each column of Sites and of types read its own way equals the one the counted statement gives:
    unfiltered, under each set of kinds and under what the viewer opened."""
    asked: list[tuple[AssetFilter, AssetFilter]] = [
        (AssetFilter(), AssetFilter(where=_ALWAYS)),
        (_opened(), _opened(_ALWAYS)),
    ]
    for kinds in _KIND_SETS:
        kind = Where("media_type", kinds)
        asked.append((AssetFilter(where=kind), AssetFilter(where=AllOf((kind, _ALWAYS)))))
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for kept, counted in asked:
                for facet in _FACETS:
                    read = await access.facet_counts(
                        viewer, facet, asset_filter=kept, hidden_only=hidden_only
                    )
                    walked = await access.facet_counts(
                        viewer, facet, asset_filter=counted, hidden_only=hidden_only
                    )
                    assert read == walked, (
                        facet,
                        kept.where,
                        viewer.role,
                        viewer.show_hidden,
                        viewer.concealment,
                        hidden_only,
                    )


async def _sent(temp_db: Database, viewer: Viewer, facet: str, asked: AssetFilter) -> list[str]:
    heard = _Heard(temp_db.path)
    try:
        await FileReads(cast(Any, heard), cast(Any, None)).facet_counts(
            viewer, facet, asset_filter=asked
        )
    finally:
        heard.connection.close()
    return heard.sent


async def test_the_columns_are_the_counted_columns_for_every_viewer(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    shelf = await files_of(temp_db, access, world, actors)
    got = await access.facet_counts(actors.admin, "sites")
    # Shut, the admin's hidden Site is left out, and the vaulted file filed twice under one Site.
    assert ("Near", 3) in [(one.value, one.count) for one in got]
    assert "Lone" not in [one.value for one in got]
    # Open, a file filed twice under one Site counts once.
    shown = await access.facet_counts(replace(actors.admin, show_hidden=True), "sites")
    assert ("Near", 4) in [(one.value, one.count) for one in shown]
    types = await access.facet_counts(actors.admin, "filetype")
    assert "" not in [one.value for one in types] and "jpg" in [one.value for one in types]
    assert shelf.files
    await columns_agree(access, actors)


async def test_the_columns_read_the_kept_counts_and_no_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await files_of(temp_db, access, world, actors)
    for viewer in (actors.admin, actors.guest):
        theirs = not viewer.is_admin
        for facet in _FACETS:
            whole = await _sent(temp_db, viewer, facet, AssetFilter())
            assert stored_for(STORED_COLUMNS[facet], theirs=theirs) in whole
            kinds = await _sent(
                temp_db, viewer, facet, AssetFilter(where=Where("media_type", ("image",)))
            )
            assert stored_for(BY_KIND_COLUMNS[facet], theirs=theirs) in kinds
            opened = await _sent(temp_db, viewer, facet, _opened())
            assert stored_for(BY_VIEWED_COLUMNS[facet], theirs=theirs) in opened
            for sent in (whole, kinds, opened):
                assert not any("asset_usernames fxa" in one or "kept(" in one for one in sent)
    images = AssetFilter(where=Where("media_type", ("image",)))
    assert BY_KIND_PRESENCE["sites"] in await _sent(temp_db, actors.admin, "sites", images)
    assert BY_VIEWED_PRESENCE["sites"] in await _sent(temp_db, actors.admin, "sites", _opened())


async def test_the_counts_are_the_facts_after_every_kind_of_write(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    shelf = await files_of(temp_db, access, world, actors)
    files, names, sites = shelf.files, shelf.names, shelf.sites
    writes: list[tuple[str, tuple[Any, ...]]] = [
        ("UPDATE assets SET container = 'WEBM' WHERE id = ?", (files[0],)),
        ("UPDATE assets SET container = '' WHERE id = ?", (files[1],)),
        ("UPDATE assets SET container = NULL WHERE id = ?", (files[3],)),
        ("UPDATE assets SET media_type = 'video' WHERE id = ?", (files[2],)),
        ("UPDATE assets SET media_type = 'gif', container = 'gif' WHERE id = ?", (files[5],)),
        (
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (files[9], names["far"]),
        ),
        (
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (files[3], names["near_b"]),
        ),
        (
            "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?",
            (files[0], names["near_a"]),
        ),
        ("UPDATE usernames SET site_id = ? WHERE id = ?", (sites["lone"], names["near_b"])),
        ("UPDATE usernames SET site_id = ? WHERE id = ?", (sites["far"], names["none"])),
        ("UPDATE usernames SET site_id = NULL WHERE id = ?", (names["lone"],)),
        ("UPDATE sites SET parent_id = NULL WHERE id = ?", (sites["far"],)),
        ("UPDATE sites SET name = 'Farther' WHERE id = ?", (sites["far"],)),
        (_VIEW, (files[11], actors.guest.id, 9)),
        ("UPDATE asset_user_state SET last_viewed_at = NULL WHERE asset_id = ?", (files[2],)),
        ("DELETE FROM usernames WHERE id = ?", (names["far"],)),
        ("DELETE FROM assets WHERE id = ?", (files[4],)),
        ("DELETE FROM sites WHERE id = ?", (sites["network"],)),
    ]
    for statement, params in writes:
        await temp_db.execute(statement, params)
        await _nothing_differs(temp_db)
    await hide(temp_db, "asset", files[7], actors.guest.id)
    await hide(temp_db, "site", sites["lone"], actors.admin.id, hidden=False)
    await hide(temp_db, "site", sites["near"], actors.guest.id)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)


async def _refill(temp_db: Database) -> None:
    """The counts of the second set as an upgraded library has them: none, the fill not begun."""
    async with temp_db.write() as connection:
        for kind in bm.BY_FILE_KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await connection.execute("UPDATE visibility_by_file SET upto = '', done = 0")


async def test_the_fill_goes_on_after_a_stop_and_is_exact_when_done(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    shelf = await files_of(temp_db, access, world, actors)
    await _refill(temp_db)
    images = AssetFilter(where=Where("media_type", ("image",)))
    assert STORED_COLUMNS["sites"] not in await _sent(temp_db, actors.admin, "sites", AssetFilter())
    async with temp_db.write() as connection:
        assert await bm.fill_page(connection, limit=6, fill=bm.BY_FILE) is True
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_file")
    assert int(held["done"]) == 0 and str(held["upto"]) > ""
    await temp_db.execute(
        "UPDATE assets SET media_type = 'gif', container = 'MOV' WHERE id = ?", (shelf.files[13],)
    )
    await _filed(temp_db, shelf.files[0], shelf.names["far"])
    await _filed(temp_db, shelf.files[12], shelf.names["far"])
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    await bm.fill_in_background(temp_db)
    (held,) = await temp_db.fetch_all("SELECT done FROM visibility_by_file")
    assert int(held["done"]) == 1
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    assert BY_KIND_COLUMNS["filetype"] in await _sent(temp_db, actors.admin, "filetype", images)


async def test_a_library_at_version_twenty_two_keeps_its_counts_and_fills_after_start(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version 23 step: the triggers rewritten, nothing rebuilt, the views counted, the marker
    at nothing held, and run again it changes nothing; the fill makes the counts whole."""
    await files_of(temp_db, access, world, actors)
    async with temp_db.write() as connection:
        for kind in (*bm.BY_FILE_KINDS, *VIEWED_FILE_KINDS):
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE visibility_by_file")
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 22)
    monkeypatch.undo()
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    present = await temp_db.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
    )
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert {str(r["name"]): visibility._body_of(str(r["sql"])) for r in present} == wanted
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_file")
    assert (str(held["upto"]), int(held["done"])) == ("", 0)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    await bm.fill_in_background(temp_db)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)


async def test_the_columns_read_no_more_rows_in_a_larger_library(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    shelf = await files_of(temp_db, access, world, actors)
    params: dict[str, object] = {
        "viewer": actors.guest.id,
        "kinds": '["image"]',
        "reveal": 0,
        "reveal_named": 0,
        "hidden_only": 0,
        "limit": 24,
        "resume_min_ms": _MINIMUM,
    }
    statements = [
        *(STORED_COLUMNS[facet] for facet in _FACETS),
        *(BY_KIND_COLUMNS[facet] for facet in _FACETS),
        BY_KIND_PRESENCE["sites"],
        *(BY_VIEWED_COLUMNS[facet] for facet in _FACETS),
        BY_VIEWED_PRESENCE["sites"],
    ]
    sizes = []
    for _ in range(2):
        for index in range(150):
            asset_id = await _file(temp_db, "image", (world.root_two, None, f"s{new_id()}.jpg"))
            await temp_db.execute("UPDATE assets SET container = 'jpg' WHERE id = ?", (asset_id,))
            await _filed(temp_db, asset_id, shelf.names["near_a" if index % 2 else "lone"])
        await _nothing_differs(temp_db)
        sizes.append([await _steps(temp_db.path, statement, params) for statement in statements])
    assert sizes[0] == sizes[1]


async def test_the_columns_seek_their_counts_under_a_real_librarys_statistics(
    access: Repository, temp_db: Database
) -> None:
    await temp_db.execute("ANALYZE")
    await temp_db.execute("DELETE FROM sqlite_stat1 WHERE tbl = 'viewer_entity_counts'")
    await temp_db.execute(
        "INSERT INTO sqlite_stat1 VALUES ('viewer_entity_counts', 'viewer_entity_counts',"
        " '29706 29706 400 1')"
    )
    connection = sqlite3.connect(temp_db.path, factory=Choosing)
    try:
        connection.execute("ANALYZE sqlite_schema")
        statements = [
            *(STORED_COLUMNS[facet] for facet in _FACETS),
            *(BY_KIND_COLUMNS[facet] for facet in _FACETS),
            BY_KIND_PRESENCE["sites"],
        ]
        for statement in statements:
            plan = " | ".join(
                str(row[3])
                for row in connection.execute(
                    # nosemgrep: sift-no-string-built-sql
                    "EXPLAIN QUERY PLAN " + statement,
                    {
                        "viewer": "x",
                        "kinds": "[]",
                        "reveal": 0,
                        "reveal_named": 0,
                        "hidden_only": 0,
                        "limit": 1,
                    },
                )
            )
            assert "SCAN c" not in plan and "SEARCH c USING PRIMARY KEY" in plan, plan
    finally:
        connection.close()
