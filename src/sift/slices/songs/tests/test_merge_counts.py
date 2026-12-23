# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every card's numbers and the Music wall's total read all through a large merge of songs: each is
the rows it opens on, with the song going in none of them from the press to the end."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility_refill
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.tests.cards_beside_walls import Shelf, through
from sift.slices.songs import merge_task
from sift.slices.songs.merge_task import SONG
from sift.slices.songs.service import SongService
from sift.testing.fixtures import Actors


@pytest.mark.integration
@pytest.mark.usefixtures("access")
async def test_a_card_and_a_total_say_their_rows_all_through_a_large_merge(
    temp_db: Database, actors: Actors
) -> None:
    # What a page leaves owed is counted behind it, as in a Sift that has started.
    await visibility_refill.remember(temp_db)
    shelf = await Shelf(temp_db, SONG).build(files=1_200, kept=40, hidden=30, actors=actors)
    service, actor = SongService(temp_db), Actor.user(actors.admin.id)

    async def moved(_rows: int) -> None:
        return None

    samples = await through(
        shelf,
        actors,
        lambda: merge_task.begin(
            temp_db, service, into=shelf.kept, going=[shelf.going], actor=actor
        ),
        lambda: merge_task.carry_out(temp_db, shelf.kept, moved=moved),
    )
    assert samples > 2
