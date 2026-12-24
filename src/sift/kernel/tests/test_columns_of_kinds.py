# SPDX-License-Identifier: AGPL-3.0-or-later
"""A people or folder column under some kinds of file, however it is read (the whole less the
other kinds, the counts kept per kind), is the column the counted statement gives, for every way a
viewer and a vault can stand: a hidden person whose files are in the vault, a restricted Site, two
copies under folders of one name."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Concealment,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility,
    visibility_by_media,
)
from sift.kernel.access.repository.assets import FACETS
from sift.kernel.access.repository.facets_by_kind import BY_KIND_COLUMNS, BY_KIND_PRESENCE
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.content.schema import initialize_user_state
from sift.kernel.db import Database
from sift.kernel.db_two_texts import Choosing
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, hide
from sift.testing.steps import Counted

#: True of every file, and no stored count answers it: the same question asked the counted way.
_ALWAYS = Where("added_from", (0,))

_KIND_SETS = (
    ("image",),
    ("image", "video"),
    ("gif", "image"),
    ("video",),
    ("gif", "video"),
)


def _ways(actors: Actors) -> list[Viewer]:
    return [
        one
        for base in (actors.admin, actors.guest)
        for one in (
            base,
            replace(base, show_hidden=True),
            replace(base, concealment=Concealment.PLACEHOLDER),
        )
    ]


async def _file(db: Database, kind: str, *places: tuple[str, str | None, str]) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, ?, 1, ?, 0)",
        (asset_id, "digest-" + asset_id, kind),
    )
    for root, folder, path in places:
        await db.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
            (new_id(), asset_id, root, folder, path, path.rsplit("/", 1)[-1]),
        )
    return asset_id


async def _person(db: Database, name: str) -> str:
    person_id = new_id()
    await db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, name)
    )
    return person_id


async def _link(db: Database, asset_id: str, *people: str) -> None:
    for person in people:
        await db.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person)
        )


async def library(db: Database, access: Repository, world: World, actors: Actors) -> list[str]:
    """Mostly images: two whose only person is hidden and which are in the admin's vault, one
    with a copy under each of two folders named `leaf`, a gif, and a guest who sees every file
    but a restricted Site's."""
    twin_leaf = new_id()
    await db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (twin_leaf, world.root_two, world.other, "other/leaf", "leaf"),
    )
    hidden, kept, third = [await _person(db, name) for name in ("Ada Lumen", "Bo Quill", "Cy Fen")]
    files = []
    for index in range(14):
        places = [(world.root, world.leaf, f"top/mid/leaf/i{index}.jpg")]
        if index == 6:
            places.append((world.root_two, twin_leaf, f"other/leaf/i{index}.jpg"))
        if index >= 10:
            places = [(world.root_two, world.other, f"other/i{index}.jpg")]
        files.append(await _file(db, "image", *places))
    await _link(db, files[0], hidden)
    await _link(db, files[1], hidden)
    await _link(db, files[2], hidden, kept)
    for index in range(3, 10):
        await _link(db, files[index], kept)
    for index in (5, 10, 11, 12, 13):
        await _link(db, files[index], third)
    await _link(db, world.solo, kept)
    await db.execute("UPDATE assets SET media_type = 'gif' WHERE id = ?", (world.loose,))
    for viewer in (actors.admin, actors.guest):
        await hide(db, "person", hidden, viewer.id)
    for asset_id in (files[0], files[1]):
        await hide(db, "asset", asset_id, actors.admin.id)
    await hide(db, "asset", files[2], actors.guest.id)
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.SITE, world.site, actors.guest.id, Effect.RESTRICT)
    return files


async def columns_agree(access: Repository, actors: Actors) -> None:
    """Every column of kinds read its own way equals the one the counted statement gives."""
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for kinds in _KIND_SETS:
                for facet in ("people", "in"):
                    asked = Where("media_type", kinds)
                    read = await access.facet_counts(
                        viewer,
                        facet,
                        asset_filter=AssetFilter(where=asked),
                        hidden_only=hidden_only,
                    )
                    counted = await access.facet_counts(
                        viewer,
                        facet,
                        asset_filter=AssetFilter(where=AllOf((asked, _ALWAYS))),
                        hidden_only=hidden_only,
                    )
                    assert read == counted, (
                        facet,
                        kinds,
                        viewer.role,
                        viewer.show_hidden,
                        viewer.concealment,
                        hidden_only,
                    )


async def test_a_short_first_page_sums_the_bytes_a_full_one_counts(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A first page that holds the whole wall sums its own bytes; behind a shut vault's
    placeholders a vaulted file's bytes are not in it, as they are not in the counted total."""
    files = await library(temp_db, access, world, actors)
    await temp_db.execute("UPDATE assets SET size_bytes = 1000")
    await temp_db.execute("UPDATE assets SET size_bytes = 7 WHERE id = ?", (files[0],))
    for viewer in _ways(actors):
        short = await access.visible_assets(viewer, limit=200)
        full = await access.visible_assets(viewer, limit=1)
        assert len(short.items) < 200
        assert (short.total, short.total_bytes) == (full.total, full.total_bytes), (
            viewer.role,
            viewer.show_hidden,
            viewer.concealment,
        )


async def test_a_column_of_kinds_is_the_counted_column_for_every_viewer(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await library(temp_db, access, world, actors)
    await columns_agree(access, actors)


# --- the counts kept per kind ------------------------------------------------------------------


class _Heard:
    """A plain connection that keeps every statement a read sends."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path, factory=Choosing)
        self.connection.row_factory = sqlite3.Row
        self.sent: list[str] = []

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        sql = getattr(statement, "sql", statement)
        self.sent.append(sql)
        return self.connection.execute(sql, params).fetchall()

    async def fetch_held(self, held: Any, params: Any) -> list[Any]:
        return await self.fetch_all(held, params)

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _sent(temp_db: Database, viewer: Viewer, facet: str, kinds: tuple[str, ...]) -> list[str]:
    heard = _Heard(temp_db.path)
    try:
        await FileReads(cast(Any, heard), cast(Any, None)).facet_counts(
            viewer, facet, asset_filter=AssetFilter(where=Where("media_type", kinds))
        )
    finally:
        heard.connection.close()
    return heard.sent


async def _nothing_differs(temp_db: Database) -> None:
    # A folder's rename leaves the counts by folder name stale, filled again behind the write.
    if await temp_db.fetch_all("SELECT 1 FROM visibility_by_column WHERE upto = '!'"):
        await visibility_by_media.fill_in_background(temp_db)
    async with temp_db.write() as connection:
        found = await visibility.differences(connection)
    assert found == [], f"the stored counts disagree with the facts: {found[:5]}"


async def _refill(temp_db: Database) -> None:
    """The counts kept per kind as an upgraded library has them: none, the fill not begun."""
    async with temp_db.write() as connection:
        for kind in visibility_by_media.BY_MEDIA_KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await connection.execute("UPDATE visibility_by_media SET upto = '', done = 0")


async def test_a_column_of_kinds_reads_the_counts_kept_per_kind_and_no_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await library(temp_db, access, world, actors)
    for viewer in (actors.admin, actors.guest):
        for facet in ("people", "in"):
            sent = await _sent(temp_db, viewer, facet, ("image", "video"))
            assert stored_for(BY_KIND_COLUMNS[facet], theirs=not viewer.is_admin) in sent
            assert not any("asset_people" in one or "asset_locations" in one for one in sent)
    sent = await _sent(temp_db, actors.admin, "people", ("image",))
    assert BY_KIND_PRESENCE["people"] in sent
    # Behind placeholders too, less the files whose only names are hidden.
    locked = replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    sent = await _sent(temp_db, locked, "people", ("image",))
    assert BY_KIND_PRESENCE["people"] in sent
    await _refill(temp_db)
    sent = await _sent(temp_db, actors.admin, "people", ("image",))
    assert BY_KIND_COLUMNS["people"] not in sent


async def test_the_counts_kept_per_kind_are_the_facts_after_every_kind_of_write(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    files = await library(temp_db, access, world, actors)
    person = await _person(temp_db, "Di Marsh")
    writes: list[tuple[str, tuple[Any, ...]]] = [
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (files[7], person)),
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (files[0], person)),
        ("DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?", (files[7], person)),
        ("UPDATE assets SET media_type = 'video' WHERE id = ?", (files[3],)),
        ("UPDATE assets SET media_type = 'gif' WHERE id = ?", (files[0],)),
        ("UPDATE folders SET name = 'leaf' WHERE id = ?", (world.mid,)),
        (
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, 'top/mid/x.jpg', 'x.jpg', 0, 0)",
            (new_id(), files[6], world.root, world.mid),
        ),
        ("UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (files[12],)),
        ("DELETE FROM asset_locations WHERE asset_id = ? AND folder_id = ?", (files[6], world.mid)),
        ("UPDATE folders SET name = 'mid' WHERE id = ?", (world.mid,)),
    ]
    for statement, params in writes:
        await temp_db.execute(statement, params)
        await _nothing_differs(temp_db)
    await hide(temp_db, "asset", files[4], actors.guest.id)
    await hide(temp_db, "asset", files[0], actors.admin.id, hidden=False)
    await hide(temp_db, "person", person, actors.admin.id)
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.RESTRICT)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    # A hidden folder's name, left out behind placeholders while its files still count.
    for viewer in (actors.admin, actors.guest):
        await hide(temp_db, "folder", world.other, viewer.id)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)


async def test_the_fill_goes_on_after_a_stop_and_is_exact_when_done(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Begun, stopped part-way with writes on both sides of where it stopped, then begun again:
    the columns answer by their files until the counts are whole, and exactly after."""
    files = await library(temp_db, access, world, actors)
    await _refill(temp_db)
    async with temp_db.write() as connection:
        assert await visibility_by_media.fill_page(connection, limit=6) is True
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_media")
    assert int(held["done"]) == 0 and str(held["upto"]) > ""
    late = await _person(temp_db, "Ed Lark")
    for asset_id in (files[0], files[13], world.solo):
        await _link(temp_db, asset_id, late)
    await temp_db.execute("UPDATE assets SET media_type = 'gif' WHERE id = ?", (files[12],))
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    await visibility_by_media.fill_in_background(temp_db)
    (held,) = await temp_db.fetch_all("SELECT done FROM visibility_by_media")
    assert int(held["done"]) == 1
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    assert BY_KIND_COLUMNS["people"] in await _sent(temp_db, actors.admin, "people", ("image",))


async def test_the_background_fill_sizes_each_page_by_what_the_last_one_held(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """From a page of one file, each next page sized by the pacer, and exact when done."""
    await library(temp_db, access, world, actors)
    await _refill(temp_db)
    monkeypatch.setattr(visibility_by_media, "FILL_FIRST_PAGE", 1)
    asked: list[int] = []
    filled = visibility_by_media.fill_page

    async def counted(connection: Any, limit: int, fill: Any) -> bool | None:
        asked.append(limit)
        return await filled(connection, limit, fill)

    monkeypatch.setattr(visibility_by_media, "fill_page", counted)
    await visibility_by_media.fill_in_background(temp_db)
    assert asked[0] == 1 and asked[1] <= 2, "grown at most twofold after a page"
    assert len(asked) >= 4
    (held,) = await temp_db.fetch_all("SELECT done FROM visibility_by_media")
    assert int(held["done"]) == 1
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)


async def _steps(path: Any, statement: str, params: dict[str, object]) -> int:
    """How many steps of SQLite's machine a statement takes, which grows with the rows it reads."""
    counted = Counted(path)
    try:
        await counted.fetch_all(statement, params)
    finally:
        counted.connection.close()
    return counted.steps


async def test_a_column_kept_per_kind_reads_no_more_rows_in_a_larger_library(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await library(temp_db, access, world, actors)
    people = [await _person(temp_db, f"Shelf {n}") for n in range(4)]
    params: dict[str, object] = {
        "viewer": actors.guest.id,
        "kinds": '["image"]',
        "reveal": 0,
        "reveal_named": 0,
        "hidden_only": 0,
        "limit": 24,
    }
    sizes = []
    for _ in range(2):
        for index in range(150):
            asset_id = await _file(temp_db, "image", (world.root_two, None, f"s{new_id()}.jpg"))
            await _link(temp_db, asset_id, people[index % 4])
        await _nothing_differs(temp_db)
        sizes.append(
            [
                await _steps(temp_db.path, BY_KIND_COLUMNS[facet], params)
                for facet in ("people", "in")
            ]
            + [await _steps(temp_db.path, BY_KIND_PRESENCE["people"], params)]
        )
    assert sizes[0] == sizes[1]


async def test_a_column_kept_per_kind_seeks_its_kinds_under_a_real_librarys_statistics(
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
        for statement in (*BY_KIND_COLUMNS.values(), *BY_KIND_PRESENCE.values()):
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
            assert (
                "SCAN c" not in plan and "SEARCH c USING PRIMARY KEY (user_id=? AND kind=?" in plan
            ), plan
    finally:
        connection.close()


async def test_a_column_read_from_its_links_is_never_walked_with_the_others(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Under images, where no file carries a tag, the tags column reads the tags' own links: asked
    beside other columns it is not folded into a walk of every image."""
    await library(temp_db, access, world, actors)
    images = AssetFilter(where=Where("media_type", ("image",)))
    facets = ("tags", "rating", "people")
    for viewer in _ways(actors):
        heard = _Heard(temp_db.path)
        try:
            together = await FileReads(cast(Any, heard), cast(Any, None)).facet_columns(
                viewer, facets, asset_filter=images
            )
        finally:
            heard.connection.close()
        assert not any("facet_key" in one and FACETS["tags"][0] in one for one in heard.sent)
        for facet in facets:
            alone = await access.facet_counts(viewer, facet, asset_filter=images)
            assert together[facet] == alone, (facet, viewer.role, viewer.concealment)


async def test_a_column_read_from_its_links_starts_no_walk_of_its_own(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An admin's column read from its own links rides on a walk the other columns make, and makes
    none for itself where none of them walks the same files. Anybody else is read from their own
    files either way."""
    from sift.kernel.access.repository import read_file_facets

    await library(temp_db, access, world, actors)
    images = AssetFilter(where=Where("media_type", ("image",)))
    walked: list[list[str]] = []
    original = read_file_facets.FileFacets._walked_together

    async def recorded(self: Any, where: str, columns: Any) -> Any:
        walked.append([column.facet for column in columns])
        return await original(self, where, columns)

    monkeypatch.setattr(read_file_facets.FileFacets, "_walked_together", recorded)
    reads = FileReads(cast(Any, temp_db), cast(Any, None))
    for viewer in (one for one in _ways(actors) if one.is_admin):
        together = await reads.facet_columns(
            viewer, ("tags", "rating", "people"), asset_filter=images
        )
        assert together["tags"] == await access.facet_counts(viewer, "tags", asset_filter=images)
    assert walked, "the other columns walk"
    assert not any(group == ["tags"] for group in walked), walked


async def test_a_library_at_version_twenty_keeps_its_counts_and_fills_the_kinds_after_start(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version 21 step: the triggers rewritten, nothing rebuilt, the marker at nothing held,
    and run again it changes nothing; the fill after it makes the counts whole and exact. The
    user state's version 8 step adds the orders' indexes."""
    await library(temp_db, access, world, actors)
    async with temp_db.write() as connection:
        for kind in visibility_by_media.BY_MEDIA_KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE visibility_by_media")
        for index in ("ix_aus_viewed_order", "ix_aus_views", "ix_aus_o_count"):
            await connection.execute("DROP INDEX " + index)  # nosemgrep: sift-no-string-built-sql
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await initialize_user_state(connection, 7)
            await visibility.initialize(connection, 20)
    monkeypatch.undo()
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    present = await temp_db.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
    )
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert {str(r["name"]): visibility._body_of(str(r["sql"])) for r in present} == wanted
    indexes = await temp_db.fetch_all("SELECT name FROM sqlite_master WHERE name LIKE 'ix_aus_%'")
    assert {"ix_aus_viewed_order", "ix_aus_views", "ix_aus_o_count"} <= {
        str(row["name"]) for row in indexes
    }
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_media")
    assert (str(held["upto"]), int(held["done"])) == ("", 0)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    await visibility_by_media.fill_in_background(temp_db)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    theirs = stored_for(BY_KIND_COLUMNS["in"], theirs=True)
    assert theirs in await _sent(temp_db, actors.guest, "in", ("image",))
