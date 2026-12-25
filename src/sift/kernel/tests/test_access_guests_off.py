# SPDX-License-Identifier: AGPL-3.0-or-later
"""A sharing mark says when every guest a thing is shared with has sign-in turned off."""

from __future__ import annotations

import pytest

from sift.kernel.access import Effect, GrantMark, ObjectType, Repository, Role
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, create_user

pytestmark = pytest.mark.integration

#: What is shared, and what the mark is read on: the thing itself, or something it holds.
_READS = (
    (ObjectType.ITEM, "solo", ObjectType.ITEM, "solo"),
    (ObjectType.FOLDER, "leaf", ObjectType.ITEM, "twin"),
    (ObjectType.PERSON, "person", ObjectType.ITEM, "solo"),
    (ObjectType.FOLDER, "top", ObjectType.FOLDER, "leaf"),
    (ObjectType.SITE, "site", ObjectType.SITE, "site"),
    (ObjectType.SITE, "site", ObjectType.SITE, "label"),
    (ObjectType.TAG, "tag", ObjectType.TAG, "tag"),
    (ObjectType.PERSON, "person", ObjectType.PERSON, "person"),
    (ObjectType.COLLECTION, "collection", ObjectType.COLLECTION, "collection"),
    (ObjectType.PHOTO_SET, "photo_set", ObjectType.PHOTO_SET, "photo_set"),
)


async def _turn(db: Database, user_id: str, *, off: bool) -> None:
    await db.execute("UPDATE users SET disabled = ? WHERE id = ?", (int(off), user_id))


@pytest.mark.parametrize(("shared", "holder", "kind", "read"), _READS)
async def test_the_mark_says_so_only_once_every_guest_is_off(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    world: World,
    shared: ObjectType,
    holder: str,
    kind: ObjectType,
    read: str,
) -> None:
    label = new_id()
    await temp_db.execute(
        "INSERT INTO sites (id, name, parent_id, created_at) VALUES (?, 'Harborlight', ?, 0)",
        (label, world.site),
    )
    thing = label if read == "label" else str(world.object_id(read))

    async def mark() -> GrantMark:
        return (await access.visible_marks(actors.admin, kind, [thing]))[thing]

    other = await create_user(temp_db, Role.GUEST)
    kept_out = await create_user(temp_db, Role.GUEST)
    for guest in (actors.guest, other):
        await access.grant(shared, world.object_id(holder), guest.id, Effect.SHARE)
    assert (await mark()).guests_off is False

    await _turn(temp_db, actors.guest.id, off=True)
    assert (await mark()).guests_off is False, "one of the two can still sign in"
    await _turn(temp_db, other.id, off=True)
    before = await mark()
    assert (before.shared, before.guests_off) == (True, True)

    # A guest it is restricted from is nobody it is shared with, whether or not they can sign in.
    await access.grant(shared, world.object_id(holder), kept_out.id, Effect.RESTRICT)
    both = await mark()
    assert (both.shared, both.restricted, both.guests_off) == (True, True, True)

    await _turn(temp_db, other.id, off=False)
    assert (await mark()).guests_off is False


@pytest.mark.parametrize(
    ("kind", "read"),
    [
        (ObjectType.ITEM, "solo"),
        (ObjectType.FOLDER, "leaf"),
        (ObjectType.SITE, "site"),
        (ObjectType.TAG, "tag"),
    ],
)
async def test_a_thing_only_restricted_never_says_it(
    access: Repository, actors: Actors, temp_db: Database, world: World, kind: ObjectType, read: str
) -> None:
    thing = str(world.object_id(read))
    await access.grant(kind, thing, actors.guest.id, Effect.RESTRICT)
    await _turn(temp_db, actors.guest.id, off=True)
    marks = await access.visible_marks(actors.admin, kind, [thing])
    assert (marks[thing].restricted, marks[thing].guests_off) == (True, False)


async def test_a_share_a_restrict_beats_is_not_a_guest_it_reaches(
    access: Repository, actors: Actors, temp_db: Database, world: World
) -> None:
    """The one guest who can sign in is kept out by a restrict, so nobody it reaches can."""
    kept_out = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, world.top, kept_out.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, world.mid, kept_out.id, Effect.RESTRICT)
    await _turn(temp_db, actors.guest.id, off=True)
    for kind, thing in ((ObjectType.FOLDER, world.leaf), (ObjectType.ITEM, world.twin)):
        mark = (await access.visible_marks(actors.admin, kind, [thing]))[thing]
        assert (mark.shared, mark.guests_off) == (True, True), kind
    above = (await access.visible_marks(actors.admin, ObjectType.FOLDER, [world.top]))[world.top]
    assert above.guests_off is False
