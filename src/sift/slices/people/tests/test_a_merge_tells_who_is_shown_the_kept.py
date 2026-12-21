# SPDX-License-Identifier: AGPL-3.0-or-later
"""A merge changes the person kept, so whoever is shown her is told, whichever files moved."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role, by_user
from sift.kernel.access.catalog.people import attribute_to_person
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.tests.test_shown_to import _kept_file
from sift.slices.people.merge import merge_many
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


async def test_a_guest_shown_only_the_person_kept_is_told_of_a_merge_into_her(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus
) -> None:
    """None of the files that move is the guest's: only the person they are shown changed."""
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    stranger = (await create_user(temp_db, Role.GUEST)).id
    going = await attribute_to_person(
        temp_db,
        asset_id=await _kept_file(temp_db, world.root),
        name="Odile Varn",
        create_if_unknown=True,
        made=by_user(actors.admin.id),
    )
    assert going is not None
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)
    marks = [bus.mark_for(one, admin=False) for one in (actors.guest.id, stranger)]

    merged = await merge_many(
        temp_db,
        access,
        losing=[going],
        keeping=world.person,
        actor=Actor.user(actors.admin.id),
    )

    assert merged is not None
    assert guest.take(as_admin=False).about == (About.LIBRARY,)
    assert other.take(as_admin=False).about == ()
    assert bus.mark_for(actors.guest.id, admin=False) != marks[0]
    assert bus.mark_for(stranger, admin=False) == marks[1]
