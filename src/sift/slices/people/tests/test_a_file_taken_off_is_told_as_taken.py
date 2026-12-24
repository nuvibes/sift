# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file taken by hand off a person, a Site or a username shared with a guest is told to them as
taken, and to nobody else."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.test_off_files import _built, _Told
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
        await service.unfile_from_sites([world.solo], [world.site], actor=admin)
    else:
        assert await service.unfile_from_username(world.solo, world.username, actor=admin)

    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
    assert other.take(as_admin=False).about == ()
