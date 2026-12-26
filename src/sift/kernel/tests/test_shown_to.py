# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who a write concerns, read from what each user is shown: the users shown some files or a
thing, and the users whose own files a write moved."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.audience import EVERY_VIEW
from sift.kernel.changes import About, ChangeBus, announce_arrival
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, create_user

pytestmark = [pytest.mark.integration]


@pytest.fixture
async def bus() -> AsyncIterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    try:
        yield listening
    finally:
        changes.listens(None)


@pytest.fixture
async def stranger(temp_db: Database, access: Repository, actors: Actors, world: World) -> str:
    """A second guest, given nothing; the first is given one person and so shown her files."""
    await access.grant(ObjectType.PERSON, world.person, actors.guest.id, Effect.SHARE)
    return (await create_user(temp_db, Role.GUEST)).id


async def _kept_file(database: Database, root: str) -> str:
    """A file imported and shared with nobody."""
    asset_id = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, title, added_at)"
            " VALUES (?, ?, 'video', '', 0)",
            (asset_id, f"digest-{asset_id}"),
        )
        await connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, 'f.mp4', 0, 0)",
            (new_id(), asset_id, root, asset_id),
        )
        announce_arrival()
    return asset_id


async def test_a_file_is_resolved_to_the_users_shown_it_and_every_admin(
    temp_db: Database, actors: Actors, world: World, stranger: str
) -> None:
    kept = await _kept_file(temp_db, world.root)
    async with temp_db.write() as connection:
        seen = await changes.who_may_see_these_files(connection, [world.solo, kept])
        unseen = await changes.who_may_see_these_files(connection, [kept])
        as_a_kind = await changes.who_may_see_this_thing(connection, changes.A_FILE, world.solo)

    assert seen.users == as_a_kind.users == frozenset({actors.guest.id})
    assert seen.every_admin and not seen.every_view
    assert unseen.users == frozenset() and unseen.every_admin


async def test_a_thing_is_resolved_to_the_users_shown_it(
    temp_db: Database, actors: Actors, world: World, stranger: str
) -> None:
    async with temp_db.write() as connection:
        person = await changes.who_may_see_this_thing(connection, "person", world.person)
        nothing = await changes.who_may_see_this_thing(connection, "person", new_id())
        told = await changes.whoever_sees("person", world.person)(connection)

    assert person.users == told.users == frozenset({actors.guest.id})
    assert nothing.users == frozenset() and nothing.every_admin


async def test_a_kind_nobody_counts_names_nobody(temp_db: Database, world: World) -> None:
    """Told to admins alone and fresh for everyone, never taken for a thing no guest is shown."""
    async with temp_db.write() as connection:
        told = await changes.who_may_see_this_thing(connection, "no such kind", world.person)

    assert told == EVERY_VIEW


async def test_a_file_nobody_was_given_tells_no_guest_and_moves_no_mark_of_theirs(
    temp_db: Database, actors: Actors, world: World, stranger: str, bus: ChangeBus
) -> None:
    admin, guest = bus.subscribe(actors.admin.id), bus.subscribe(actors.guest.id)
    marks = [bus.mark_for(one, admin=False) for one in (actors.guest.id, stranger)]

    await _kept_file(temp_db, world.root)

    assert admin.take(as_admin=True).about == (About.ARRIVALS,)
    assert guest.take(as_admin=False).about == ()
    assert [bus.mark_for(one, admin=False) for one in (actors.guest.id, stranger)] == marks


async def test_a_file_that_went_is_told_to_the_users_who_were_shown_it(
    temp_db: Database,
    content_store: ContentStore,
    actors: Actors,
    world: World,
    stranger: str,
    bus: ChangeBus,
) -> None:
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    marks = [bus.mark_for(one, admin=False) for one in (actors.guest.id, stranger)]
    places = await temp_db.fetch_all(
        "SELECT id FROM asset_locations WHERE asset_id = ?", (world.solo,)
    )

    ended = await content_store.forget_locations([str(row["id"]) for row in places])

    assert ended == [world.solo]
    assert guest.take(as_admin=False).about == (About.ARRIVALS,)
    assert other.take(as_admin=False).about == ()
    assert bus.mark_for(actors.guest.id, admin=False) != marks[0]
    assert bus.mark_for(stranger, admin=False) == marks[1]


async def test_a_write_that_announces_nothing_still_lets_go_what_it_moved(
    temp_db: Database, actors: Actors, world: World, stranger: str, bus: ChangeBus
) -> None:
    """A file put under the person a guest was given, by a write that tells nobody: the guest's
    kept answers are let go all the same, and nobody else's."""
    kept = await _kept_file(temp_db, world.root)
    guest = bus.subscribe(actors.guest.id)
    marks = [bus.mark_for(one, admin=False) for one in (actors.guest.id, stranger)]

    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (kept, world.person)
        )

    assert bus.mark_for(actors.guest.id, admin=False) != marks[0]
    assert bus.mark_for(stranger, admin=False) == marks[1]
    assert guest.take(as_admin=False).about == ()


async def test_a_long_list_of_files_is_resolved_a_page_at_a_time(
    temp_db: Database,
    actors: Actors,
    world: World,
    stranger: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept = [await _kept_file(temp_db, world.root) for _ in range(3)]
    monkeypatch.setattr(changes, "FILES_PER_RESOLVE", 2)

    seen = await changes.who_may_see_many_files(temp_db, [*kept, world.solo])
    unseen = await changes.who_may_see_many_files(temp_db, kept)

    assert seen.users == frozenset({actors.guest.id}) and seen.every_admin
    assert unseen.users == frozenset() and unseen.every_admin
    monkeypatch.setattr(changes, "_OF_FILES", None)
    assert await changes.who_may_see_many_files(temp_db, kept) == EVERY_VIEW


async def test_a_write_that_touched_no_file_and_no_thing_is_told_to_admins_alone(
    temp_db: Database, stranger: str
) -> None:
    async with temp_db.write() as connection:
        files = await changes.who_may_see_these_files(connection, [])
        things = await changes.who_may_see_this_thing(connection, "person")

    for told in (files, things):
        assert told.users == frozenset()
        assert told.every_admin and not told.every_view
