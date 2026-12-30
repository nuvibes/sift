# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file taken by hand off a person, a Site or a username shared with a guest is told to them as
taken, and so is one put on a person or a Site they are restricted from; to nobody else."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.people.off_sites import OffSites
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.test_off_files import _built, _Told
from sift.slices.workbench.store import Store as WorkbenchStore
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


@pytest.mark.parametrize("off", ["person", "site", "username"])
async def test_the_guest_who_lost_it_is_told(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus, off: str
) -> None:
    stranger = (await create_user(temp_db, Role.GUEST)).id
    admin = Actor.user(actors.admin.id)
    service = PeopleService(temp_db, access)
    faces, _ledger, _admin, _ada = await _built(temp_db, access, _Told())
    shared = (ObjectType.PERSON, world.person) if off == "person" else (ObjectType.SITE, world.site)
    await access.grant(*shared, actors.guest.id, Effect.SHARE)
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)

    if off == "person":
        await faces.take_off(actors.admin, world.person, "person", [world.solo])
    elif off == "site":
        off_sites = OffSites(temp_db, access, recorder=WorkbenchStore(temp_db), touched=_Told())
        assert (await off_sites.take_off(actors.admin, world.site, "site", [world.solo])).files
    else:
        assert await service.unfile_from_username(world.solo, world.username, actor=admin)

    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
    assert other.take(as_admin=False).about == ()


@pytest.mark.parametrize("on", ["person", "site", "parent", "username"])
async def test_the_guest_a_thing_is_restricted_for_is_told_of_a_file_put_on_it(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus, on: str
) -> None:
    stranger = (await create_user(temp_db, Role.GUEST)).id
    admin = Actor.user(actors.admin.id)
    service = PeopleService(temp_db, access)
    person = await service.create_person(actors.admin, "Somebody Else", notes=None)
    site = await service.create_site(actors.admin, "somewhere.example")
    if on == "parent":
        above = await service.create_site(actors.admin, "network.example")
        async with temp_db.write() as connection:
            await connection.execute(
                "UPDATE sites SET parent_id = ? WHERE id = ?", (above.id, site.id)
            )
    kept = {
        "person": (ObjectType.PERSON, person.id),
        "username": (ObjectType.PERSON, person.id),
        "site": (ObjectType.SITE, site.id),
    }
    of = (ObjectType.SITE, above.id) if on == "parent" else kept[on]
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(*of, actors.guest.id, Effect.RESTRICT)
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)

    if on == "person":
        await service.assign([world.solo], [person.id], actor=admin)
    elif on == "username":
        await service.attach_username(world.username, person_id=person.id, actor=admin)
    else:
        await service.file_under_sites([world.solo], ["somewhere.example"], actor=admin)

    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
    assert other.take(as_admin=False).about == ()


async def test_a_username_taken_off_a_shared_person_takes_its_files(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus
) -> None:
    admin = Actor.user(actors.admin.id)
    service = PeopleService(temp_db, access)
    person = await service.create_person(actors.admin, "Somebody Else", notes=None)
    await service.attach_username(world.username, person_id=person.id, actor=admin)
    await access.grant(ObjectType.PERSON, person.id, actors.guest.id, Effect.SHARE)
    guest = bus.subscribe(actors.guest.id)
    guest.take(as_admin=False)

    assert await service.detach_username(world.username, actor=admin)

    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
