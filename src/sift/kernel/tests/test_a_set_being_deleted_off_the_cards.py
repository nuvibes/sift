# SPDX-License-Identifier: AGPL-3.0-or-later
"""A card's Photo Sets number leaves out a set being deleted, as the tab it opens does."""

from __future__ import annotations

import pytest

from sift.kernel.access import Repository, related_filter
from sift.kernel.db import Database
from sift.kernel.tests.test_access_photo_sets_deleting import _BEGIN, _a_set, _shared, _ways
from sift.testing.fixtures import Actors, World, hide


@pytest.mark.parametrize("hidden", [False, True])
async def test_a_card_counts_the_sets_its_tab_lists_through_a_delete(
    access: Repository, actors: Actors, world: World, temp_db: Database, hidden: bool
) -> None:
    await _shared(temp_db, world, actors)
    await _a_set(temp_db, "stays", world.solo)
    paired = await _a_set(temp_db, "going", world.solo)
    # Tagged itself, holding a file the tag is not on.
    tagged = await _a_set(temp_db, "tagged", world.twin, tag=world.tag)
    cards = {"person": world.person, "tag": world.tag, "site": world.site}
    counts = {}
    for begun in (False, True):
        if begun:
            for one in (paired, tagged):
                await temp_db.execute(_BEGIN, (one,))
                if hidden:
                    for user in (actors.admin, actors.guest):
                        await hide(temp_db, "photo_set", one, user.id)
        for at, viewer in enumerate(_ways(actors)):
            for kind, card in cards.items():
                number = (await access.card_counts(viewer, kind, [card]))[card]["photo_sets"]
                tab = await access.list_photo_sets(
                    viewer, asset_filter=related_filter(**{kind: card})
                )
                assert number == tab.total, (kind, viewer.role, viewer.show_hidden, begun)
                counts[begun, at, kind] = number
    # The control: an admin's cards before and during.
    assert [counts[False, 0, kind] for kind in cards] == [3, 4, 3]
    if not hidden:
        assert [counts[True, 0, kind] for kind in cards] == [2, 2, 2]
