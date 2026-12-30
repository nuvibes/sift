# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whom a move would bring files into sight for: the folder as a whole, and the files a Move takes,
which may be held by more than their folder."""

from __future__ import annotations

from dataclasses import replace

import pytest

# Imported for its tables: hiding a file writes the ledger, which the application always has.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.access.into_sight import (
    FilesIntoSight,
    IntoSight,
    Place,
    between_folders,
    held_inside,
)
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, create_user, hide

pytestmark = pytest.mark.integration

FOLDERS = (
    ("a-top", "a", None, ""),
    ("kept", "a", "a-top", "kept"),
    ("deep", "a", "kept", "kept/deep"),
    ("beside", "a", "a-top", "beside"),
    ("b-top", "b", None, ""),
    ("shelf", "b", "b-top", "shelf"),
)
DEEP, BESIDE, SHELF = Place("a", "deep"), Place("a", "beside"), Place("b", "shelf")
NOBODY = IntoSight()


@pytest.fixture
async def db(temp_db: Database, actors: Actors) -> Database:
    async with temp_db.write() as c:
        for root in ("a", "b"):
            await c.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
                (root, root, f"/{root}"),
            )
        for folder in FOLDERS:
            await c.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?1, ?2, ?3, ?4, ?1)",
                folder,
            )
        await _file(c, "clip", "deep", "kept/deep/clip")
    return temp_db


async def _file(c: object, asset: str, folder: str, path: str, *, copy: str | None = None) -> None:
    await c.execute(  # type: ignore[attr-defined]
        "INSERT OR IGNORE INTO assets (id, identity, media_type, added_at)"
        " VALUES (?1, ?1, 'image', 0)",
        (asset,),
    )
    await c.execute(  # type: ignore[attr-defined]
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, 'a', ?, ?, ?, 0, 0)",
        (copy or f"copy-{asset}", asset, folder, path, asset),
    )


def _open(viewer: Viewer) -> Viewer:
    return replace(viewer, show_hidden=True)


async def _name(db: Database, viewer: Viewer) -> str:
    row = await db.fetch_one("SELECT username FROM users WHERE id = ?", (viewer.id,))
    assert row is not None
    return str(row["username"])


async def _of_clip(
    db: Database, viewer: Viewer, target: Place, *, copy: str | None = None
) -> IntoSight:
    asked = await FilesIntoSight.to(db, viewer, target)
    if asked.anybody:
        await asked.page(["clip"], copy=copy)
    return asked.answer


async def _both(db: Database, viewer: Viewer, target: Place) -> IntoSight:
    """The folder's answer, which is also the answer of the one file in it."""
    of_folder = await between_folders(db, viewer, [(DEEP, target)])
    assert await _of_clip(db, viewer, target) == of_folder
    return of_folder


@pytest.mark.parametrize(("kind", "held"), [("folder", "deep"), ("folder", "kept"), ("root", "a")])
async def test_a_hide_on_the_folder_above_it_or_on_its_library_folder_is_left(
    kind: str, held: str, db: Database, actors: Actors
) -> None:
    assert await _both(db, _open(actors.admin), SHELF) == NOBODY
    await hide(db, kind, held, actors.admin.id)

    assert await _both(db, _open(actors.admin), SHELF) == IntoSight(yours=True)


async def test_a_folder_held_the_same_way_brings_nothing_into_sight(
    db: Database, actors: Actors
) -> None:
    await hide(db, "folder", "kept", actors.admin.id)
    await hide(db, "folder", "shelf", actors.admin.id)

    assert await _both(db, _open(actors.admin), SHELF) == NOBODY
    assert await _both(db, _open(actors.admin), BESIDE) == IntoSight(yours=True)


async def test_another_users_hidden_and_a_locked_one_of_your_own_are_told_apart_by_nothing(
    db: Database, actors: Actors
) -> None:
    await hide(db, "folder", "kept", actors.admin.id)
    locked = await _both(db, actors.admin, SHELF)
    other = await create_user(db, Role.ADMIN)
    await hide(db, "folder", "kept", actors.admin.id, hidden=False)
    await hide(db, "folder", "kept", other.id)

    assert await _both(db, _open(actors.admin), SHELF) == locked == IntoSight(someones=True)


async def test_a_guest_restricted_is_named_where_the_other_folder_is_shared_with_them(
    db: Database, actors: Actors, access: Repository
) -> None:
    guest = actors.guest
    await access.grant(ObjectType.FOLDER, "kept", guest.id, Effect.RESTRICT)
    assert await _both(db, actors.admin, SHELF) == NOBODY  # not shared, so still not seen

    await access.grant(ObjectType.ROOT, "b", guest.id, Effect.SHARE)
    named = IntoSight(guests=(await _name(db, guest),))
    assert await _both(db, actors.admin, SHELF) == named

    await access.grant(ObjectType.FOLDER, "shelf", guest.id, Effect.RESTRICT)
    assert await _both(db, actors.admin, SHELF) == NOBODY


#: Each way a share reaches a file but its own folder: the thing shared, and the rows that put the
#: file `clip` under it.
SHARED_BY = {
    "folder": (ObjectType.FOLDER, "shelf", ()),
    "library folder": (ObjectType.ROOT, "b", ()),
    "file": (ObjectType.ITEM, "clip", ()),
    "tag": (
        ObjectType.TAG,
        "sea",
        (
            "INSERT INTO tags (id, name, created_at) VALUES ('sea', 'sea', 0)",
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES ('clip', 'sea')",
        ),
    ),
    "collection": (
        ObjectType.COLLECTION,
        "tides",
        (
            "INSERT INTO collections (id, name, created_at) VALUES ('tides', 'tides', 0)",
            "INSERT INTO collection_items (collection_id, asset_id) VALUES ('tides', 'clip')",
        ),
    ),
    "person": (
        ObjectType.PERSON,
        "keeper",
        (
            "INSERT INTO people (id, name, created_at) VALUES ('keeper', 'keeper', 0)",
            "INSERT INTO asset_people (asset_id, person_id) VALUES ('clip', 'keeper')",
        ),
    ),
    "site": (
        ObjectType.SITE,
        "pier",
        (
            "INSERT INTO sites (id, name) VALUES ('pier', 'pier.example')",
            "INSERT INTO usernames (id, name, site_id, created_at)"
            " VALUES ('gull', 'gull', 'pier', 0)",
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES ('clip', 'gull')",
        ),
    ),
}


@pytest.mark.parametrize("by", sorted(SHARED_BY))
async def test_a_guest_restricted_is_named_by_every_kind_of_share_that_shows_the_file(
    by: str, db: Database, actors: Actors, access: Repository
) -> None:
    """The folder gone to need not be shared with them: any share that reaches the file is
    enough, and a restrict on the folder gone to still holds it."""
    guest = actors.guest
    await access.grant(ObjectType.FOLDER, "kept", guest.id, Effect.RESTRICT)
    assert await _both(db, actors.admin, SHELF) == NOBODY  # nothing shows them the file

    kind, thing, rows = SHARED_BY[by]
    async with db.write() as c:
        for row in rows:
            await c.execute(row)
    await access.grant(kind, thing, guest.id, Effect.SHARE)
    named = IntoSight(guests=(await _name(db, guest),))
    assert await _both(db, actors.admin, SHELF) == named

    await access.grant(ObjectType.FOLDER, "shelf", guest.id, Effect.RESTRICT)
    assert await _both(db, actors.admin, SHELF) == NOBODY


async def test_a_guests_hidden_counts_only_where_the_guest_may_see_the_other_folder(
    db: Database, actors: Actors, access: Repository
) -> None:
    await hide(db, "folder", "kept", actors.guest.id)
    assert await _both(db, actors.admin, SHELF) == NOBODY

    await access.grant(ObjectType.ROOT, "b", actors.guest.id, Effect.SHARE)
    assert await _both(db, actors.admin, SHELF) == IntoSight(someones=True)


async def test_a_file_held_by_more_than_its_folder_is_not_said_to_come_into_sight(
    db: Database, actors: Actors, access: Repository
) -> None:
    guest = actors.guest
    await access.grant(ObjectType.ROOT, "b", guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, "kept", guest.id, Effect.RESTRICT)
    await hide(db, "folder", "kept", actors.admin.id)
    admin = _open(actors.admin)
    assert await _of_clip(db, admin, SHELF) == IntoSight(True, guests=(await _name(db, guest),))

    await hide(db, "asset", "clip", actors.admin.id)
    await access.grant(ObjectType.ITEM, "clip", guest.id, Effect.RESTRICT)

    assert await _of_clip(db, admin, SHELF) == NOBODY


async def test_of_a_file_in_two_folders_the_copy_named_is_the_one_that_moves(
    db: Database, actors: Actors
) -> None:
    async with db.write() as c:
        await _file(c, "clip", "beside", "beside/clip", copy="open")
    await hide(db, "folder", "kept", actors.admin.id)
    admin = _open(actors.admin)

    assert await _of_clip(db, admin, SHELF) == NOBODY  # a Move with no copy named leaves it
    assert await _of_clip(db, admin, SHELF, copy="open") == NOBODY
    assert await _of_clip(db, admin, SHELF, copy="copy-clip") == IntoSight(yours=True)

    await hide(db, "folder", "beside", actors.admin.id)
    assert await _of_clip(db, admin, SHELF, copy="copy-clip") == NOBODY  # the other holds it


async def test_the_folders_held_inside_one_are_those_with_a_hide_or_a_restrict_of_their_own(
    db: Database, actors: Actors, access: Repository
) -> None:
    await hide(db, "folder", "deep", actors.admin.id)
    await access.grant(ObjectType.FOLDER, "beside", actors.guest.id, Effect.RESTRICT)
    await access.grant(ObjectType.FOLDER, "kept", actors.guest.id, Effect.SHARE)

    assert [one.folder_id for one in await held_inside(db, "a-top")] == ["beside", "deep"]
    assert await held_inside(db, "deep") == []
