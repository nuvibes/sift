# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every card's numbers and every wall's total read all through a large merge of people or Sites:
each is the rows it opens on, with the one going in none of them from the press to the end."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository, visibility_refill
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.tests.cards_beside_walls import Shelf, through
from sift.slices.people import merge_paged
from sift.slices.people.merge_paged import PERSON, SITE
from sift.testing.fixtures import Actors

_BEGIN = {PERSON: merge_paged.begin_people, SITE: merge_paged.begin_sites}


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_a_card_and_a_total_say_their_rows_all_through_a_large_merge(
    temp_db: Database, access: Repository, actors: Actors, kind: str
) -> None:
    # What a page leaves owed is counted behind it, as in a Sift that has started.
    await visibility_refill.remember(temp_db)
    shelf = await Shelf(temp_db, kind).build(files=1_200, kept=40, hidden=30, actors=actors)

    async def moved(_rows: int) -> None:
        return None

    samples = await through(
        shelf,
        actors,
        lambda: _BEGIN[kind](
            temp_db, losing=[shelf.going], keeping=shelf.kept, actor=Actor.user(actors.admin.id)
        ),
        lambda: merge_paged.carry_out(temp_db, access, kind, shelf.kept, moved=moved),
    )
    assert samples > 2
