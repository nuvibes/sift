# SPDX-License-Identifier: AGPL-3.0-or-later
"""What one User has been granted, read back against what the visibility read lets them see."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

# Imported for the tables the stored counts are kept over, as every install has them.
import sift.slices.faces.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.access.granted import (
    LISTED_KINDS,
    GrantedThing,
    granted_things,
    granted_to,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.testing.fixtures import Actors, create_user, hide

pytestmark = [pytest.mark.unit]

_EPOCH = 1_700_000_000


@dataclass(frozen=True, slots=True)
class Granted:
    """A library folder shared with a folder inside it restricted, a folder of another library
    folder, People, a tag the guest hid, a Collection and one file."""

    root: str
    root_folder: str
    inner: str
    other_folder: str
    person: str
    second_person: str
    tag: str
    collection: str
    item: str
    every_file: tuple[str, ...]
    under: dict[str, tuple[str, ...]]


async def _folder(db: Database, root: str, parent: str | None, path: str, name: str) -> str:
    folder_id = new_id()
    await db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (folder_id, root, parent, path, name),
    )
    return folder_id


async def _root(db: Database, name: str) -> tuple[str, str]:
    root = new_id()
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root, name, f"/library/{root}", _EPOCH),
    )
    return root, await _folder(db, root, None, "", name)


async def _file(db: Database, root: str, folder: str, path: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, original_filename,"
        " added_at) VALUES (?, ?, 1, 'video', ?, ?)",
        (asset_id, f"digest-{asset_id}", path.rsplit("/", 1)[-1], _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (new_id(), asset_id, root, folder, path, path.rsplit("/", 1)[-1], _EPOCH, _EPOCH),
    )
    return asset_id


async def _named(db: Database, table: str, name: str) -> str:
    thing = new_id()
    # The table is one of three literals below.
    statement = {
        "people": "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        "tags": "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        "collections": (
            "INSERT INTO collections (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)"
        ),
    }[table]
    await db.execute(statement, (thing, name, sort_key(name), _EPOCH))
    return thing


async def _library(db: Database) -> dict[str, str]:
    """The rows, by name."""
    made: dict[str, str] = {}
    made["root"], made["root_folder"] = await _root(db, "Pictures")
    made["a"] = await _folder(db, made["root"], made["root_folder"], "a", "a")
    made["inner"] = await _folder(db, made["root"], made["a"], "a/inner", "inner")
    made["a1"] = await _file(db, made["root"], made["a"], "a/one.mp4")
    made["a2"] = await _file(db, made["root"], made["a"], "a/two.mp4")
    made["i1"] = await _file(db, made["root"], made["inner"], "a/inner/three.mp4")
    made["t1"] = await _file(db, made["root"], made["root_folder"], "four.mp4")
    made["root_two"], made["root_two_folder"] = await _root(db, "Videos")
    made["x"] = await _folder(db, made["root_two"], made["root_two_folder"], "x", "x")
    made["x1"] = await _file(db, made["root_two"], made["x"], "x/five.mp4")
    made["x2"] = await _file(db, made["root_two"], made["x"], "x/six.mp4")
    for one in ("y1", "y2", "y3", "y4", "y5", "y6"):
        made[one] = await _file(db, made["root_two"], made["root_two_folder"], f"{one}.mp4")
    made["person"] = await _named(db, "people", "Ada Fennimore")
    made["second_person"] = await _named(db, "people", "Brannock Hale")
    made["tag"] = await _named(db, "tags", "beach")
    made["collection"] = await _named(db, "collections", "Summer")
    links = (
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", "y1", "person"),
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", "y5", "second_person"),
        ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", "y2", "tag"),
        (
            "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
            "collection",
            "y3",
        ),
    )
    for statement, first, second in links:
        await db.execute(statement, (made[first], made[second]))
    return made


@pytest.fixture
async def granted(temp_db: Database, access: Repository, actors: Actors) -> Granted:
    made = await _library(temp_db)
    guest = actors.guest.id
    for kind, thing, effect in (
        (ObjectType.ROOT, made["root"], Effect.SHARE),
        (ObjectType.FOLDER, made["inner"], Effect.RESTRICT),
        (ObjectType.FOLDER, made["x"], Effect.SHARE),
        (ObjectType.PERSON, made["person"], Effect.SHARE),
        (ObjectType.PERSON, made["second_person"], Effect.SHARE),
        (ObjectType.TAG, made["tag"], Effect.SHARE),
        (ObjectType.COLLECTION, made["collection"], Effect.SHARE),
        (ObjectType.ITEM, made["y4"], Effect.SHARE),
    ):
        await access.grant(kind, thing, guest, effect)
    await hide(temp_db, "tag", made["tag"], guest)
    files = ("a1", "a2", "i1", "t1", "x1", "x2", "y1", "y2", "y3", "y4", "y5", "y6")
    return Granted(
        root=made["root"],
        root_folder=made["root_folder"],
        inner=made["inner"],
        other_folder=made["x"],
        person=made["person"],
        second_person=made["second_person"],
        tag=made["tag"],
        collection=made["collection"],
        item=made["y4"],
        every_file=tuple(made[one] for one in files),
        under={
            made["root"]: tuple(made[one] for one in ("a1", "a2", "i1", "t1")),
            made["x"]: (made["x1"], made["x2"]),
            made["person"]: (made["y1"],),
            made["second_person"]: (made["y5"],),
            made["tag"]: (made["y2"],),
            made["collection"]: (made["y3"],),
            made["y4"]: (made["y4"],),
        },
    )


#: An admin with Hidden open: what is read here is the User's grants, not the reader's Hidden.
_READER = Viewer(id="reader", role=Role.ADMIN, show_hidden=True)


async def _sees(access: Repository, user: Viewer, asset_ids: tuple[str, ...]) -> int:
    """How many of these files the User can see with their Hidden shut, by the real read."""
    loaded = await access.load_viewer(user.id)
    assert loaded is not None
    return len(await access.visible_of(loaded, asset_ids))


async def _one(
    db: Database, user: str, kind: ObjectType, effect: Effect = Effect.SHARE
) -> list[GrantedThing]:
    return await granted_things(db, _READER, user, kind, effect, limit=100, offset=0)


async def test_the_total_is_what_the_guest_can_actually_see(
    temp_db: Database, access: Repository, actors: Actors, granted: Granted
) -> None:
    found = await granted_to(temp_db, actors.guest.id)
    assert found is not None
    assert found.role is Role.GUEST
    seen = await _sees(access, actors.guest, granted.every_file)
    # The restricted folder's file and the hidden tag's file are out; y6 was never shared.
    assert found.files == seen == 9
    assert found.hidden_files == 1


async def test_the_kinds_are_counted_by_share_and_restrict(
    temp_db: Database, actors: Actors, granted: Granted
) -> None:
    found = await granted_to(temp_db, actors.guest.id)
    assert found is not None
    counted = {one.kind: (one.shared, one.restricted) for one in found.kinds}
    assert counted == {
        ObjectType.ROOT: (1, 0),
        ObjectType.FOLDER: (1, 1),
        ObjectType.ITEM: (1, 0),
        ObjectType.TAG: (1, 0),
        ObjectType.PERSON: (2, 0),
        ObjectType.COLLECTION: (1, 0),
    }


async def test_each_things_count_is_what_the_read_admits(
    temp_db: Database, access: Repository, actors: Actors, granted: Granted
) -> None:
    guest = actors.guest
    for kind in (ObjectType.ROOT, ObjectType.FOLDER, ObjectType.PERSON, ObjectType.ITEM):
        for thing in await _one(temp_db, guest.id, kind):
            assert thing.id is not None, kind
            assert thing.files == await _sees(access, guest, granted.under[thing.id]), kind
    (root,) = await _one(temp_db, guest.id, ObjectType.ROOT)
    assert (root.name, root.place, root.files) == ("Pictures", granted.root_folder, 3)
    (folder,) = await _one(temp_db, guest.id, ObjectType.FOLDER)
    assert (folder.name, folder.within, folder.place) == ("x", "Videos", granted.other_folder)
    (item,) = await _one(temp_db, guest.id, ObjectType.ITEM)
    assert (item.name, item.files) == ("y4.mp4", 1)
    (collection,) = await _one(temp_db, guest.id, ObjectType.COLLECTION)
    assert (collection.name, collection.files) == ("Summer", 1)


async def test_a_restrict_inside_a_share_is_said_on_the_share_and_listed(
    temp_db: Database, actors: Actors, granted: Granted
) -> None:
    (root,) = await _one(temp_db, actors.guest.id, ObjectType.ROOT)
    assert root.restricted is True
    (folder,) = await _one(temp_db, actors.guest.id, ObjectType.FOLDER)
    assert folder.restricted is False
    (restricted,) = await _one(temp_db, actors.guest.id, ObjectType.FOLDER, Effect.RESTRICT)
    assert (restricted.id, restricted.name, restricted.within) == (
        granted.inner,
        "inner",
        "Pictures",
    )
    assert restricted.restricted is False


async def test_a_restrict_above_a_shared_folder_and_on_everything_is_said(
    temp_db: Database, access: Repository, actors: Actors, granted: Granted
) -> None:
    await access.grant(ObjectType.ROOT, granted.root, actors.guest.id, Effect.RESTRICT)
    await access.grant(ObjectType.FOLDER, granted.inner, actors.guest.id, Effect.SHARE)
    shared = await _one(temp_db, actors.guest.id, ObjectType.FOLDER)
    assert {(one.id, one.restricted, one.files) for one in shared} >= {(granted.inner, True, 0)}
    (person, _second) = await _one(temp_db, actors.guest.id, ObjectType.PERSON)
    assert person.restricted is False
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.RESTRICT)
    people = await _one(temp_db, actors.guest.id, ObjectType.PERSON)
    assert all(one.restricted and one.files == 0 for one in people)


async def test_a_thing_they_hid_is_said(
    temp_db: Database, actors: Actors, granted: Granted
) -> None:
    (tag,) = await _one(temp_db, actors.guest.id, ObjectType.TAG)
    assert (tag.name, tag.hidden, tag.files, tag.hidden_files) == ("beach", True, 0, 1)
    (person, _second) = await _one(temp_db, actors.guest.id, ObjectType.PERSON)
    assert person.hidden is False


async def test_a_kind_pages_newest_first_without_repeating(
    temp_db: Database, actors: Actors, granted: Granted
) -> None:
    pages = [
        await granted_things(
            temp_db, _READER, actors.guest.id, ObjectType.PERSON, Effect.SHARE, limit=1, offset=at
        )
        for at in (0, 1, 2)
    ]
    assert [len(page) for page in pages] == [1, 1, 0]
    assert {pages[0][0].id, pages[1][0].id} == {granted.person, granted.second_person}


async def test_an_admin_sees_everything_and_nobody_is_nothing(
    temp_db: Database, access: Repository, actors: Actors, granted: Granted
) -> None:
    found = await granted_to(temp_db, actors.admin.id)
    assert found is not None
    assert found.role is Role.ADMIN
    assert found.files == await _sees(access, actors.admin, granted.every_file) == 12
    assert found.kinds == ()
    # One User's page never lists what was granted to another.
    assert await _one(temp_db, actors.admin.id, ObjectType.PERSON) == []
    assert await granted_to(temp_db, new_id()) is None


async def test_everything_lists_nothing_and_a_new_guest_has_nothing(
    temp_db: Database, actors: Actors, granted: Granted
) -> None:
    assert ObjectType.GLOBAL not in LISTED_KINDS
    assert await _one(temp_db, actors.guest.id, ObjectType.GLOBAL) == []
    fresh = await create_user(temp_db, Role.GUEST)
    found = await granted_to(temp_db, fresh.id)
    assert found is not None
    assert (found.files, found.hidden_files, found.kinds) == (0, 0, ())
