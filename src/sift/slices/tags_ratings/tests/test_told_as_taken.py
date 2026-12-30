# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file somebody takes off a tag, or puts under one, is told as taken to the guest the tag is
shared with or kept from; what a pass tags is told as a change like any other, but to the guest
the tag is kept from, whose file it takes."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.tags_ratings.service import TagService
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


@pytest.mark.parametrize("effect", [Effect.SHARE, Effect.RESTRICT])
async def test_a_press_is_told_as_taken_and_what_a_pass_tags_only_where_it_takes(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    world: World,
    bus: ChangeBus,
    effect: Effect,
) -> None:
    """Off a shared tag, or under one kept from the guest: the write does not read which."""
    stranger = (await create_user(temp_db, Role.GUEST)).id
    admin = Actor.user(actors.admin.id)
    service = TagService(temp_db, access)
    if effect is Effect.RESTRICT:
        await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, effect)
    await service.assign([world.solo], [world.tag], add=False, actor=admin)
    guest, other = bus.subscribe(actors.guest.id), bus.subscribe(stranger)
    guest.take(as_admin=False), other.take(as_admin=False)

    async def told(**how: object) -> tuple[About, ...]:
        assert await service.assign([world.solo], [world.tag], actor=admin, **how) == 1  # type: ignore[arg-type]
        return guest.take(as_admin=False).about

    by_a_pass = (About.LIBRARY, About.TAKEN) if effect is Effect.RESTRICT else (About.LIBRARY,)
    assert await told(add=True, source="stash_box") == by_a_pass
    assert await told(add=False) == (About.LIBRARY, About.TAKEN)
    assert await told(add=True) == (About.LIBRARY, About.TAKEN)
    assert other.take(as_admin=False).about == ()
