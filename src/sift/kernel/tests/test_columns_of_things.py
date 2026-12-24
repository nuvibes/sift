# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel under one Site or one person reads off the counts kept under it: every column
and its Has row the same as the files give, for every way a viewer and a vault can stand (a hidden
person, a restricted Site, a Site hidden above another, a vaulted file); the same after every kind
of write; filled after start-up; reading as many rows at two library sizes, by a seek."""

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Concealment,
    Repository,
    Viewer,
    Where,
    visibility,
)
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access import visibility_by_thing as bt
from sift.kernel.access.repository.asset_facets import BY_THING_COLUMNS, BY_THING_PRESENCE
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.db import Database
from sift.kernel.db_two_texts import Choosing
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.tests.test_columns_of_files import _filed, _Shelf, files_of
from sift.kernel.tests.test_columns_of_kinds import (
    _ALWAYS,
    _file,
    _Heard,
    _link,
    _nothing_differs,
    _person,
    _steps,
    _ways,
)
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.anyio

_PANEL = ("people", "in", "media", "tags", "sites", "collections", "filetype")


class _Things:
    """`files_of`'s shelf, given tags, collections of one name and the people of `library`."""

    def __init__(self, shelf: _Shelf, people: list[str], tags: list[str]) -> None:
        self.shelf, self.people, self.tags = shelf, people, tags


async def _tag(db: Database, name: str) -> str:
    tag_id = new_id()
    await db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        (tag_id, name, sort_key(name)),
    )
    return tag_id


async def _collection(db: Database, name: str) -> str:
    collection_id = new_id()
    await db.execute(
        "INSERT INTO collections (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        (collection_id, name, sort_key(name)),
    )
    return collection_id


async def _things(db: Database, access: Repository, world: World, actors: Actors) -> _Things:
    """Tags on files under several Sites, one hidden by the guest; two collections of one name
    sharing a file; and a person hidden by both users on files in the admin's vault."""
    shelf = await files_of(db, access, world, actors)
    files = shelf.files
    tags = [await _tag(db, name) for name in ("dune", "reef", "kelp")]
    for index in (0, 1, 2, 3, 6):
        await db.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (files[index], tags[0])
        )
    for index in (0, 4, 7, 9):
        await db.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (files[index], tags[1])
        )
    await db.execute("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (files[5], tags[2]))
    await hide(db, "tag", tags[2], actors.guest.id)
    twins = [await _collection(db, "Twin") for _ in range(2)]
    for collection, indexes in zip(twins, ((0, 1, 3), (3, 5)), strict=True):
        for index in indexes:
            await db.execute(
                "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
                (collection, files[index]),
            )
    people = [str(row["id"]) for row in await db.fetch_all("SELECT id FROM people ORDER BY name")]
    return _Things(shelf, people, tags)


def _asked(things: _Things) -> list[Where]:
    """One term per Site (a network, a hidden one, one under a hidden network) and per person
    (a hidden one among them), and one naming nothing."""
    sites = [Where("sites", (site,)) for site in things.shelf.sites.values()]
    people = [Where("people", (person,)) for person in things.people]
    return [*sites, *people, Where("sites", (new_id(),))]


async def columns_agree(access: Repository, actors: Actors, things: _Things) -> None:
    """Every column under each thing, read off its counts, equals the one the files give."""
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for term in _asked(things):
                read = await access.facet_columns(
                    viewer, _PANEL, asset_filter=AssetFilter(where=term), hidden_only=hidden_only
                )
                walked = await access.facet_columns(
                    viewer,
                    _PANEL,
                    asset_filter=AssetFilter(where=AllOf((term, _ALWAYS))),
                    hidden_only=hidden_only,
                )
                assert read == walked, (
                    term,
                    viewer.role,
                    viewer.show_hidden,
                    viewer.concealment,
                    hidden_only,
                )


async def _sent(temp_db: Database, viewer: Viewer, term: Where) -> list[str]:
    heard = _Heard(temp_db.path)
    try:
        await FileReads(cast(Any, heard), cast(Any, None)).facet_columns(
            viewer, _PANEL, asset_filter=AssetFilter(where=term)
        )
    finally:
        heard.connection.close()
    return heard.sent


def _walked(sent: list[str]) -> bool:
    """Whether a read went through the files: the panel's walk, or a Has row counted from them."""
    return any("facet_key" in one or "fxa.asset_id = a.id" in one for one in sent)


async def test_the_columns_under_a_thing_are_the_counted_columns_for_every_viewer(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    things = await _things(temp_db, access, world, actors)
    shut = await access.facet_columns(
        actors.admin,
        _PANEL,
        asset_filter=AssetFilter(where=Where("sites", (things.shelf.sites["network"],))),
    )
    # Under the network, the Sites within it; a file filed twice under one Site counts once.
    assert {one.value for one in shut["sites"]} == {"any", "Near", "Far"}
    assert [(one.value, one.count) for one in shut["collections"]][2:] == [("Twin", 2)]
    await columns_agree(access, actors, things)


async def test_the_columns_under_a_thing_read_the_kept_counts_and_no_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    things = await _things(temp_db, access, world, actors)
    # Each viewer asked of a Site they hide nothing above, so no column is empty.
    for viewer, site in (
        (actors.admin, "near"),
        (actors.guest, "lone"),
        (replace(actors.admin, show_hidden=True), "lone"),
    ):
        for thing, term in (
            ("site", Where("sites", (things.shelf.sites[site],))),
            ("person", Where("people", (things.people[1],))),
        ):
            sent = await _sent(temp_db, viewer, term)
            theirs = not viewer.is_admin
            missing = [
                f
                for f in _PANEL
                if stored_for(BY_THING_COLUMNS[thing][f], theirs=theirs) not in sent
            ]
            assert not missing, (thing, viewer.role, viewer.show_hidden, missing)
            presence = [one for one in BY_THING_PRESENCE[thing].values() if one is not None]
            assert all(one in sent for one in presence)
            assert not _walked(sent)
    # Behind placeholders a Has row leaves out a file whose only names are hidden: walked where
    # the viewer hides one (a person), read off the counts where they hide none (a tag).
    locked = replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    sent = await _sent(temp_db, locked, Where("people", (things.people[1],)))
    assert BY_THING_COLUMNS["person"]["tags"] in sent and _walked(sent)
    assert BY_THING_PRESENCE["person"]["tags"] in sent
    # Two terms: walked.
    both = AllOf(
        (Where("people", (things.people[1],)), Where("sites", (things.shelf.sites["near"],)))
    )
    heard = _Heard(temp_db.path)
    try:
        await FileReads(cast(Any, heard), cast(Any, None)).facet_columns(
            actors.admin, _PANEL, asset_filter=AssetFilter(where=both)
        )
    finally:
        heard.connection.close()
    assert not any(one in heard.sent for one in BY_THING_COLUMNS["person"].values())


async def test_the_counts_under_each_thing_are_the_facts_after_every_kind_of_write(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    things = await _things(temp_db, access, world, actors)
    files, names, sites = things.shelf.files, things.shelf.names, things.shelf.sites
    newcomer = await _person(temp_db, "Teo Larkin")
    writes: list[tuple[str, tuple[Any, ...]]] = [
        # A person linked and unlinked, on a file under a Site and one under none.
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (files[0], newcomer)),
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (files[12], newcomer)),
        ("DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?", (files[0], newcomer)),
        # A file filed under a Username, and taken off one.
        (
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (files[12], names["near_a"]),
        ),
        (
            "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?",
            (files[3], names["near_a"]),
        ),
        # A tag put on and taken off.
        ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (files[12], things.tags[2])),
        ("DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?", (files[0], things.tags[0])),
        # A collection given a file, and a kind and a type changed.
        (
            "INSERT INTO collection_items (collection_id, asset_id, added_at)"
            " SELECT id, ?, 0 FROM collections WHERE name = 'Twin' LIMIT 1",
            (files[12],),
        ),
        ("UPDATE assets SET media_type = 'video' WHERE id = ?", (files[1],)),
        ("UPDATE assets SET container = 'MKV' WHERE id = ?", (files[2],)),
        # A copy added under another folder, a folder renamed, a copy taken away.
        (
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, 'top/mid/y.jpg', 'y.jpg', 0, 0)",
            (new_id(), files[0], world.root, world.mid),
        ),
        ("UPDATE folders SET name = 'leaf' WHERE id = ?", (world.mid,)),
        ("DELETE FROM asset_locations WHERE asset_id = ? AND folder_id = ?", (files[0], world.mid)),
        # A Username moved to another Site, a Site moved out of its network, a file deleted.
        ("UPDATE usernames SET site_id = ? WHERE id = ?", (sites["lone"], names["near_b"])),
        ("UPDATE sites SET parent_id = NULL WHERE id = ?", (sites["far"],)),
        ("DELETE FROM assets WHERE id = ?", (files[4],)),
        ("DELETE FROM people WHERE id = ?", (newcomer,)),
    ]
    for statement, params in writes:
        await temp_db.execute(statement, params)
        await _nothing_differs(temp_db)
    await hide(temp_db, "asset", files[5], actors.guest.id)
    await hide(temp_db, "person", things.people[1], actors.admin.id)
    await hide(temp_db, "site", sites["near"], actors.guest.id)
    await hide(temp_db, "folder", world.other, actors.admin.id)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors, things)


async def _refill(temp_db: Database) -> None:
    """The counts under each thing as an upgraded library has them: none, the fill not begun."""
    async with temp_db.write() as connection:
        for kind in bm.BY_THING.sources:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await connection.execute("UPDATE visibility_by_thing SET upto = '', done = 0")


async def test_the_fill_goes_on_after_a_stop_and_is_exact_when_done(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    things = await _things(temp_db, access, world, actors)
    near = Where("sites", (things.shelf.sites["near"],))
    await _refill(temp_db)
    assert BY_THING_COLUMNS["site"]["tags"] not in await _sent(temp_db, actors.admin, near)
    async with temp_db.write() as connection:
        assert await bm.fill_page(connection, limit=6, fill=bm.BY_THING) is True
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_thing")
    assert int(held["done"]) == 0 and str(held["upto"]) > ""
    files = things.shelf.files
    await _filed(temp_db, files[0], things.shelf.names["lone"])
    await _filed(temp_db, files[13], things.shelf.names["near_a"])
    await _link(temp_db, files[13], things.people[0])
    await _nothing_differs(temp_db)
    await columns_agree(access, actors, things)
    await bm.fill_in_background(temp_db)
    (held,) = await temp_db.fetch_all("SELECT done FROM visibility_by_thing")
    assert int(held["done"]) == 1
    await _nothing_differs(temp_db)
    await columns_agree(access, actors, things)
    assert BY_THING_COLUMNS["site"]["tags"] in await _sent(temp_db, actors.admin, near)


async def test_a_library_at_version_twenty_four_keeps_its_counts_and_fills_after_start(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version 25 step: the triggers rewritten, nothing rebuilt, the marker at nothing held,
    and run again it changes nothing; the panel walks until the fill makes the counts whole."""
    things = await _things(temp_db, access, world, actors)
    # This test pages the fill itself: the step leaves the fourth set stale.
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    async with temp_db.write() as connection:
        for kind in bt.KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE visibility_by_thing")
        # Nor had it the folder column's set, which keeps the folder column under each thing.
        await connection.execute("DROP TABLE visibility_by_column")
        # Nor the sets that keep what files with anyone, or any Site, carry.
        for later in bm.BY_LINK_FILLS:
            for kind in later.sources:
                await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
            # nosemgrep: sift-no-string-built-sql (a module constant's name)
            await connection.execute(f"DROP TABLE {later.marker}")
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 24)
    monkeypatch.undo()
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    present = await temp_db.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
    )
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert {str(r["name"]): visibility._body_of(str(r["sql"])) for r in present} == wanted
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_thing")
    assert (str(held["upto"]), int(held["done"])) == ("", 0)
    near = Where("sites", (things.shelf.sites["near"],))
    assert _walked(await _sent(temp_db, actors.admin, near))
    await _nothing_differs(temp_db)
    await columns_agree(access, actors, things)
    await bm.fill_in_background(temp_db)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors, things)
    assert not _walked(await _sent(temp_db, actors.admin, near))


def _statements() -> list[str]:
    return [
        *(one for columns in BY_THING_COLUMNS.values() for one in columns.values()),
        *(
            one
            for presence in BY_THING_PRESENCE.values()
            for one in presence.values()
            if one is not None
        ),
    ]


async def test_the_columns_under_a_thing_read_no_more_rows_in_a_larger_library(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Files under other Sites and people added twice over: each column under one Site and one
    person reads the same rows each time."""
    things = await _things(temp_db, access, world, actors)
    other = await _person(temp_db, "Orla Finch")
    sizes = []
    for thing_id in (things.shelf.sites["near"], things.people[1]):
        params: dict[str, object] = {
            "viewer": actors.guest.id,
            "thing": thing_id,
            "reveal": 0,
            "reveal_named": 0,
            "hidden_only": 0,
            "limit": 24,
        }
        for _ in range(2):
            for index in range(150):
                asset_id = await _file(temp_db, "image", (world.root_two, None, f"t{new_id()}.jpg"))
                await temp_db.execute(
                    "UPDATE assets SET container = 'jpg' WHERE id = ?", (asset_id,)
                )
                await _filed(temp_db, asset_id, things.shelf.names["lone" if index % 2 else "far"])
                await _link(temp_db, asset_id, other)
                await temp_db.execute(
                    "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                    (asset_id, things.tags[0]),
                )
            await _nothing_differs(temp_db)
            sizes.append(
                [await _steps(temp_db.path, statement, params) for statement in _statements()]
            )
        assert sizes[-2] == sizes[-1]


async def test_the_columns_under_a_thing_seek_their_range_under_a_real_librarys_statistics(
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
        for statement in _statements():
            plan = " | ".join(
                str(row[3])
                for row in connection.execute(
                    # nosemgrep: sift-no-string-built-sql
                    "EXPLAIN QUERY PLAN " + statement,
                    {
                        "viewer": "x",
                        "thing": "y",
                        "reveal": 0,
                        "reveal_named": 0,
                        "hidden_only": 0,
                        "limit": 1,
                    },
                )
            )
            assert "SCAN c" not in plan, plan
            assert (
                "SEARCH c USING PRIMARY KEY (user_id=? AND kind=? AND object_id>? AND object_id<?)"
                in plan
                or "SEARCH c USING PRIMARY KEY (user_id=? AND kind=? AND object_id=?)" in plan
            ), plan
    finally:
        connection.close()


#: A library of 20,000 files whose Collections hold sixteen: the statistics that once had a write
#: walk every row of `collection_items` and of `assets` for each file it touched.
_FEW_IN_COLLECTIONS = (
    ("collection_items", "sqlite_autoindex_collection_items_1", "16 2 1"),
    ("collection_items", "ix_collection_items_asset", "16 1"),
    ("asset_people", "sqlite_autoindex_asset_people_1", "14080 1 1"),
    ("asset_people", "ix_asset_people_person", "14080 401"),
    ("assets", "sqlite_autoindex_assets_1", "20000 1"),
)


async def test_a_write_reads_the_counts_under_a_thing_from_the_files_it_names(
    access: Repository, temp_db: Database
) -> None:
    """Each kind kept under a thing, read for named files, seeks the thing's rows by file and
    walks no table whole, however few rows the column's table holds."""
    await temp_db.execute("ANALYZE")
    for table, index, stat in _FEW_IN_COLLECTIONS:
        await temp_db.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
        await temp_db.execute("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", (table, index, stat))
    connection = sqlite3.connect(temp_db.path, factory=Choosing)
    try:
        connection.execute("ANALYZE sqlite_schema")
        for kind, (source, _file) in bt.SOURCES.items():
            members = source.replace("<<KEPT>>", "")
            # nosemgrep: sift-no-string-built-sql
            asked = (
                f"SELECT * FROM {members} m WHERE m.asset_id IN (SELECT value FROM json_each(?))"  # noqa: S608
            )
            plan = " | ".join(
                str(row[3])
                # nosemgrep: sift-no-string-built-sql
                for row in connection.execute("EXPLAIN QUERY PLAN " + asked, ('["x"]',))
            )
            # The thing's tables are `bt*`, the column's `bc*`: none of them walked whole.
            assert re.search(r"\bSCAN b[ct]", plan) is None, (kind, plan)
    finally:
        connection.close()
