# SPDX-License-Identifier: AGPL-3.0-or-later
"""A merge of Sites, and a large merge carried out a page a write, change the one kept: whoever
is shown it is told, whichever files moved."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role, by_user
from sift.kernel.access.catalog.people import attribute_to_person
from sift.kernel.access.catalog.usernames import file_asset_under_username
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.tests.test_shown_to import _kept_file
from sift.slices.people import merge_paged, site_merge
from sift.slices.people.merge_paged import PERSON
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


async def _site_of(db: Database, actors: Actors, asset_id: str, name: str) -> str:
    """A Site made by filing one file under a username of it."""
    await file_asset_under_username(
        db, asset_id=asset_id, site=name, name=f"{name} one", made=by_user(actors.admin.id)
    )
    row = await db.fetch_one("SELECT id FROM sites WHERE name = ?", (name,))
    assert row is not None
    return str(row["id"])


async def test_a_guest_shown_only_the_site_kept_is_told_of_a_merge_into_it(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus
) -> None:
    """None of the files that move is the guest's: only the Site they are shown changed."""
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    stranger = (await create_user(temp_db, Role.GUEST)).id
    keeping = await _site_of(temp_db, actors, world.solo, "Harbour")
    going = await _site_of(temp_db, actors, await _kept_file(temp_db, world.root), "Harbor")
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)

    merged = await site_merge.merge_many(
        temp_db, access, losing=[going], keeping=keeping, actor=Actor.user(actors.admin.id)
    )

    assert merged is not None
    assert guest.take(as_admin=False).about == (About.LIBRARY,)
    assert other.take(as_admin=False).about == ()


async def test_a_guest_shown_only_the_person_kept_is_told_as_a_large_merge_ends(
    temp_db: Database, access: Repository, actors: Actors, world: World, bus: ChangeBus
) -> None:
    """The press takes the one going out of her panel, so she is told then and as it ends."""
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    stranger = (await create_user(temp_db, Role.GUEST)).id
    going = await attribute_to_person(
        temp_db,
        asset_id=await _kept_file(temp_db, world.root),
        name="Ada Byron",
        create_if_unknown=True,
        made=by_user(actors.admin.id),
    )
    assert going is not None
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)

    async def moved(_rows: int) -> None:
        return None

    weighed = await merge_paged.begin_people(
        temp_db, losing=[going], keeping=world.person, actor=Actor.user(actors.admin.id)
    )
    assert weighed is not None
    assert guest.take(as_admin=False).about == (About.LIBRARY,)

    assert await merge_paged.carry_out(temp_db, access, PERSON, world.person, moved=moved) == 1

    assert guest.take(as_admin=False).about == (About.LIBRARY,)
    assert other.take(as_admin=False).about == ()
