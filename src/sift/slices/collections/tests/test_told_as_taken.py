# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file taken out of a shared Collection is told as taken to the guest who lost it, and one put in is
told as a change like any other, except to a guest the Collection is restricted for."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.collections.service import CollectionService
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


async def test_only_the_file_going_is_told_as_taken(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus
) -> None:
    stranger = (await create_user(temp_db, Role.GUEST)).id
    admin = Actor.user(actors.admin.id)
    service = CollectionService(temp_db, access)
    made = (await service.create("Kept", owner_id=actors.admin.id, actor=admin)).id
    await access.grant(ObjectType.COLLECTION, made, actors.guest.id, Effect.SHARE)
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)

    await service.add(made, [world.solo], actor=admin)
    assert guest.take(as_admin=False).about == (About.LIBRARY,)
    await service.remove(made, [world.solo], actor=admin)
    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
    assert other.take(as_admin=False).about == ()


async def test_a_file_put_in_a_restricted_collection_is_told_as_taken(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus
) -> None:
    admin = Actor.user(actors.admin.id)
    service = CollectionService(temp_db, access)
    made = (await service.create("Kept", owner_id=actors.admin.id, actor=admin)).id
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.COLLECTION, made, actors.guest.id, Effect.RESTRICT)
    guest = bus.subscribe(actors.guest.id)
    guest.take(as_admin=False)

    await service.add(made, [world.solo], actor=admin)

    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
