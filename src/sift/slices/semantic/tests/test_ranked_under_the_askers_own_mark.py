# SPDX-License-Identifier: AGPL-3.0-or-later
"""A ranking kept for somebody who is not an admin is ranked again when a file they are shown is
described, and stands whatever is described among the files they are not shown."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from sift.kernel import changes
from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.changes import ChangeBus
from sift.kernel.db import Database
from sift.kernel.tests.test_shown_to import _kept_file
from sift.slices.semantic.search import SemanticSearch
from sift.slices.semantic.store import Neighbour, VectorStore
from sift.slices.semantic.tests.test_store import REVISION, unit
from sift.testing.fixtures import Actors, World

pytestmark = [pytest.mark.integration]


class _Ranking:
    """The feature as the search surface asks it, counting each ranking the index is asked for."""

    def __init__(self) -> None:
        self.ranked = 0

    async def describe_query(self, text: str) -> list[float]:
        return [1.0]

    async def nearest(self, vector: Any, *, limit: int, asker: Any = None) -> list[Neighbour]:
        self.ranked += 1
        return [Neighbour("A", 0, 0.1)]


@pytest.fixture
async def bus() -> AsyncIterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    try:
        yield listening
    finally:
        changes.listens(None)


@pytest.fixture
async def store(temp_db: Database) -> VectorStore:
    await temp_db.initialize_schema()
    return VectorStore(temp_db)


async def test_a_file_described_moves_only_the_rankings_of_those_shown_it(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    world: World,
    store: VectorStore,
    bus: ChangeBus,
) -> None:
    await access.grant(ObjectType.PERSON, world.person, actors.guest.id, Effect.SHARE)
    unseen = await _kept_file(temp_db, world.root)
    index = _Ranking()
    searching = SemanticSearch(index)  # type: ignore[arg-type]
    for asker in (actors.guest, actors.admin):
        await searching.neighbours("a pier at dusk", asker=asker)
    assert index.ranked == 2

    await store.put(unseen, [(0, unit(1.0))], revision=REVISION)
    await searching.neighbours("a pier at dusk", asker=actors.guest)

    assert index.ranked == 2, "a file the guest is not shown was described, and they ranked again"
    await searching.neighbours("a pier at dusk", asker=actors.admin)
    assert index.ranked == 3

    await store.put(world.solo, [(0, unit(1.0))], revision=REVISION)
    await searching.neighbours("a pier at dusk", asker=actors.guest)

    assert index.ranked == 4, "a file the guest is shown was described, and their ranking stood"

    await store.forget(world.solo)
    await searching.neighbours("a pier at dusk", asker=actors.guest)

    assert index.ranked == 5


async def test_a_whole_set_cleared_moves_every_ranking(
    actors: Actors, store: VectorStore, bus: ChangeBus
) -> None:
    index = _Ranking()
    searching = SemanticSearch(index)  # type: ignore[arg-type]
    await store.put("clip", [(0, unit(1.0))], revision=REVISION)
    await searching.neighbours("a pier at dusk", asker=actors.guest)

    await store.clear_revision(REVISION)
    await searching.neighbours("a pier at dusk", asker=actors.guest)

    assert index.ranked == 2
