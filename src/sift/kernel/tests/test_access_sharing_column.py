# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sharing status says what the tile's mark says, by any route a grant reaches a file, and each of
its counts is the files choosing it leaves on the wall."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest

from sift.kernel.access import Effect, GrantMark, ObjectType, Repository, Role, Viewer, shared_files
from sift.kernel.access.constraints import NO_FILTER, AllOf, AssetFilter, Not, Where
from sift.kernel.access.repository.facet_column import sharing_apart
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, create_user, hide, plain_files

pytestmark = pytest.mark.integration

#: What `sharing:` reads each value as (`test_parser.py`).
_VALUES: dict[str, Where | AllOf] = {
    "shared": Where("shared"),
    "restricted": Where("restricted"),
    "none": AllOf((Not(Where("shared")), Not(Where("restricted")))),
}
_LINKS = (
    ("tag", "INSERT INTO asset_tags (tag_id, asset_id) VALUES (?, ?)"),
    ("person", "INSERT INTO asset_people (person_id, asset_id) VALUES (?, ?)"),
    ("username", "INSERT INTO asset_usernames (username_id, asset_id) VALUES (?, ?)"),
)


async def _reached(db: Database, world: World) -> dict[ObjectType, str | None]:
    """One thing of every kind a grant can be made on, each over some files and not others."""
    network = new_id()
    async with db.write() as c:
        await c.execute(
            "INSERT INTO sites (id, name, created_at) VALUES (?, 'Harborlight', 0)", (network,)
        )
        await c.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (network, world.site))
        await c.execute(
            "INSERT INTO songs (id, name, created_at) VALUES (?, 'reef', 0)", (world.song,)
        )
        await c.execute(
            "INSERT INTO song_files (asset_id, song_id) VALUES (?, ?)", (world.twin, world.song)
        )
        for name, statement in _LINKS:
            await c.execute(statement, (getattr(world, name), world.twin))
    await plain_files(db, world.mid, 3)
    await plain_files(db, world.other, 4)
    return {
        ObjectType.GLOBAL: None,
        ObjectType.ROOT: world.root_two,
        ObjectType.FOLDER: world.mid,
        ObjectType.ITEM: world.loose,
        ObjectType.TAG: world.tag,
        ObjectType.PERSON: world.person,
        ObjectType.COLLECTION: world.collection,
        ObjectType.SITE: network,
        ObjectType.PHOTO_SET: world.photo_set,
        ObjectType.SONG: world.song,
    }


async def _files(access: Repository, viewer: Viewer, asked: AssetFilter) -> set[str]:
    wall = await access.visible_assets(viewer, limit=100, asset_filter=asked)
    assert len(wall.items) == wall.total
    return {one.asset.id for one in wall.items}


async def _agrees(access: Repository, viewer: Viewer, said: object) -> dict[str, GrantMark]:
    """Every file under exactly the values its mark says, on the wall and in the column."""
    every = await _files(access, viewer, NO_FILTER)
    marks = await access.visible_marks(viewer, ObjectType.ITEM, sorted(every))
    marked = {file: one for file, one in marks.items() if one.shared or one.restricted}
    wanted = {
        "shared": {file for file, one in marked.items() if one.shared},
        "restricted": {file for file, one in marked.items() if one.restricted},
        "none": every - set(marked),
    }
    for value in _VALUES:
        asked = AssetFilter(where=_VALUES[value])
        assert await _files(access, viewer, asked) == wanted[value], (said, value)
    column = await access.facet_counts(viewer, "sharing", limit=50)
    assert {one.value: one.count for one in column} == {
        value: len(files) for value, files in wanted.items() if files
    }, said
    return marked


async def test_the_column_and_the_filter_say_what_the_mark_says_by_every_route(
    access: Repository, actors: Actors, temp_db: Database, world: World
) -> None:
    reached = await _reached(temp_db, world)
    assert set(reached) == set(ObjectType), "a grant can be made on a kind this never tries"
    other = await create_user(temp_db, Role.GUEST)
    assert await _agrees(access, actors.admin, "nothing decided") == {}
    for kind, thing in reached.items():
        await access.grant(kind, thing, actors.guest.id, Effect.SHARE)
        alone = await _agrees(access, actors.admin, (kind, "shared"))
        assert alone, kind
        await access.grant(kind, thing, other.id, Effect.RESTRICT)
        both = await _agrees(access, actors.admin, (kind, "shared and restricted"))
        assert all(one.shared and one.restricted for one in both.values()), kind
        await access.revoke(kind, thing, actors.guest.id, Effect.SHARE)
        kept = await _agrees(access, actors.admin, (kind, "restricted"))
        assert set(kept) == set(alone), kind
        assert not any(one.shared for one in kept.values()), kind
        await access.revoke(kind, thing, other.id, Effect.RESTRICT)
    # One guest's share under their own restrict: withheld, and shared with nobody.
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, Effect.RESTRICT)
    marks = await _agrees(access, actors.admin, "a restrict within a share")
    assert marks[world.solo].restricted
    assert not marks[world.solo].shared


@pytest.mark.parametrize("abreast", [16, 1], ids=["stepped", "asked"])
async def test_the_guests_lists_stepped_through_count_what_listing_them_counts(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    abreast: int,
) -> None:
    """Three guests, some files withheld and some in Hidden, with Hidden shut, locked and open."""
    await _reached(temp_db, world)
    guests = [actors.guest, *[await create_user(temp_db, Role.GUEST) for _ in range(2)]]
    for guest, folder in zip(guests, (world.mid, world.other, world.mid), strict=True):
        await access.grant(ObjectType.FOLDER, folder, guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, world.twin, guests[1].id, Effect.RESTRICT)
    await access.grant(ObjectType.TAG, world.tag, guests[2].id, Effect.SHARE)
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    monkeypatch.setattr(shared_files, "_ABREAST", abreast)
    shared = AssetFilter(where=_VALUES["shared"])
    said: dict[int, list[object]] = {}
    for one_in in (1_000, 0):
        monkeypatch.setattr(shared_files, "_ONE_IN", one_in)
        access._kept_totals = None
        said[one_in] = []
        for viewer in (
            actors.admin,
            replace(actors.admin, concealment=Concealment.PLACEHOLDER),
            replace(actors.admin, show_hidden=True),
        ):
            kept = await shared_files.sharing_counts(temp_db, viewer.id, 0)
            assert (kept is None) == (one_in == 0)
            said[one_in].append(await access.facet_counts(viewer, "sharing"))
            wall = await access.visible_assets(viewer, limit=1, asset_filter=shared)
            assert wall.total > 1, "a wall of one page counts nothing"
            said[one_in].append((wall.total, wall.total_bytes))
    assert said[0] == said[1_000]
    assert {one.value for one in await access.facet_counts(actors.admin, "sharing")} == set(_VALUES)


async def test_the_guests_lists_are_stepped_through_and_none_is_sorted(
    access: Repository,
    temp_db: Database,
) -> None:
    del access
    asked = {"viewer": "", "reveal": 0, "guests": "[]", "others": None}
    # nosemgrep: sift-no-string-built-sql (a module constant)
    plan = await temp_db.fetch_all(f"EXPLAIN QUERY PLAN {shared_files._SHARING_COUNTS}", asked)
    said = [str(row["detail"]) for row in plan]
    assert said.count("MERGE (EXCEPT)") == shared_files._ABREAST
    assert "USE TEMP B-TREE FOR ORDER BY" not in said


async def test_a_guest_whose_sign_in_is_off_still_counts(
    access: Repository, actors: Actors, temp_db: Database, world: World
) -> None:
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, world.twin, actors.guest.id, Effect.RESTRICT)
    before = await _agrees(access, actors.admin, "on")
    await temp_db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (actors.guest.id,))
    after = await _agrees(access, actors.admin, "off")
    assert {file: replace(one, guests_off=False) for file, one in after.items()} == before
    assert before[world.solo].shared


@pytest.mark.parametrize("facet", ["sharing", "rating"])
async def test_each_count_is_the_wall_its_value_opens(
    access: Repository, actors: Actors, temp_db: Database, world: World, facet: str
) -> None:
    """Over every filter, and with Hidden shut, locked and open."""
    await _reached(temp_db, world)
    other = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.FOLDER, world.mid, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, world.twin, other.id, Effect.RESTRICT)
    await access.grant(ObjectType.ITEM, world.loose, other.id, Effect.RESTRICT)
    for file, rating in ((world.solo, 8), (world.twin, 8), (world.loose, 3)):
        await temp_db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, rating, updated_at)"
            " VALUES (?, ?, ?, 0)",
            (file, actors.admin.id, rating),
        )
    # A row with no stars is a file not rated, and another User's stars are not this viewer's.
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, rating, favorite, updated_at)"
        " SELECT id, ?, NULL, 1, 0 FROM assets WHERE id NOT IN (?, ?, ?) LIMIT 2",
        (actors.admin.id, world.solo, world.twin, world.loose),
    )
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, rating, updated_at)"
        " SELECT id, ?, 9, 0 FROM assets",
        (other.id,),
    )
    await hide(temp_db, "asset", world.twin, actors.admin.id)
    shut = actors.admin
    viewers = (
        shut,
        replace(shut, concealment=Concealment.PLACEHOLDER),
        replace(shut, show_hidden=True),
    )
    filters = (
        NO_FILTER,
        AssetFilter(where=Where("media_type", ("video",))),
        AssetFilter(where=Where("media_type", ("image",))),
        AssetFilter(where=Where("tags", (world.tag,))),
        AssetFilter(where=Where("favorite")),
    )

    def chosen(value: str) -> AssetFilter:
        if facet == "sharing":
            return AssetFilter(where=_VALUES[value])
        if value == "none":
            return AssetFilter(where=Not(Where("rated")))
        stars = (Where("rating_min", (int(value),)), Where("rating_max", (int(value),)))
        return AssetFilter(where=AllOf(stars))

    for viewer in viewers:
        for asked in filters:
            column = await access.facet_counts(viewer, facet, asset_filter=asked, limit=50)
            panel = await access.facet_columns(
                viewer, [facet, "media", "tags"], asset_filter=asked, limit=50
            )
            assert panel[facet] == column
            whole = await _files(access, viewer, asked)
            seen: set[str] = set()
            for one in column:
                kept = await _files(access, viewer, asked.also(chosen(one.value).where))
                assert len(kept) == one.count, (viewer, asked, one)
                seen |= kept
            assert seen == whole, (viewer, asked)
    if facet == "rating":
        first = await access.facet_counts(shut, facet, limit=50)
        total = len(await _files(access, shut, NO_FILTER))
        assert {one.value: one.count for one in first} == {"none": total - 2, "8": 1, "3": 1}


async def test_a_file_hidden_behind_a_shut_hidden_is_absent_from_every_count(
    access: Repository, actors: Actors, temp_db: Database, world: World
) -> None:
    """The one shared file, hidden: no Shared row, not one of nought."""
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    column = await access.facet_counts(actors.admin, "sharing", limit=50)
    assert [(one.value, one.count) for one in column] == [("none", 2)]
    shared = AssetFilter(where=_VALUES["shared"])
    assert await _files(access, actors.admin, shared) == set()


@pytest.mark.parametrize("limit", [1, 2, 3])
async def test_a_short_column_is_the_top_of_the_whole_one(
    access: Repository, actors: Actors, temp_db: Database, world: World, limit: int
) -> None:
    """Not shared is the most files read as one word, and Shared the most once a file both shared
    and restricted is counted under each: the column is cut after that."""
    other = await create_user(temp_db, Role.GUEST)
    await plain_files(temp_db, world.other, 4)
    added = await temp_db.fetch_all("SELECT id FROM assets WHERE identity LIKE 'plain-%'")
    both = (world.solo, world.twin)
    for file in (*both, *(str(row["id"]) for row in added[:2])):
        await access.grant(ObjectType.ITEM, file, actors.guest.id, Effect.SHARE)
    for file in both:
        await access.grant(ObjectType.ITEM, file, other.id, Effect.RESTRICT)
    for asked in (NO_FILTER, AssetFilter(where=Not(Where("favorite")))):
        cut = await access.facet_counts(actors.admin, "sharing", asset_filter=asked, limit=limit)
        assert [(one.value, one.count) for one in cut] == [
            ("shared", 4),
            ("none", 3),
            ("restricted", 2),
        ][:limit]


@pytest.mark.parametrize(
    ("read", "said"),
    [
        ((), ()),
        ((("none", 5),), (("none", 5),)),
        ((("both", 2),), (("restricted", 2), ("shared", 2))),
        (
            (("none", 9), ("shared", 4), ("both", 3), ("restricted", 1)),
            (("none", 9), ("shared", 7), ("restricted", 4)),
        ),
    ],
)
def test_a_file_shared_and_restricted_is_under_both(
    read: Sequence[tuple[str, int]], said: Sequence[tuple[str, int]]
) -> None:
    rows = [{"facet_value": value, "files": files} for value, files in read]
    assert [(one["facet_value"], one["files"]) for one in sharing_apart(rows)] == list(said)


def test_a_condition_asked_twice_is_written_once() -> None:
    once, _ = AssetFilter(where=AllOf((_VALUES["none"],))).predicate()
    often, _ = AssetFilter(where=AllOf((_VALUES["none"],) * 9)).predicate()
    assert often == once


async def test_the_shared_wall_is_counted_file_by_file_while_the_counts_are_filled(
    access: Repository, actors: Actors, temp_db: Database, world: World
) -> None:
    await access.grant(ObjectType.FOLDER, world.mid, actors.guest.id, Effect.SHARE)
    shared = AssetFilter(where=Where("shared"))
    whole = await access.visible_assets(actors.admin, limit=50, asset_filter=shared)
    assert whole.total == len(whole.items) > 0
    await temp_db.execute("INSERT INTO visibility_refill (user_id) VALUES (?)", (actors.admin.id,))
    filling = await access.visible_assets(actors.admin, limit=50, asset_filter=shared)
    assert filling.total == whole.total
