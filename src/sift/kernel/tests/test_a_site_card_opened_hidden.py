# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Site's card leaves out another User's Loop and another guest's own collection with Hidden
open too, as its tabs do."""

from __future__ import annotations

from dataclasses import replace

from sift.kernel.access import Repository, related_filter
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_access_photo_sets_deleting import _shared
from sift.testing.fixtures import Actors, World, create_user


async def test_a_site_card_with_hidden_open_counts_nobody_elses_loop_or_collection(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _shared(temp_db, world, actors)
    other = await create_user(temp_db, actors.guest.role)
    await temp_db.execute(
        "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_by, created_at)"
        " VALUES (?, ?, 0, 1000, ?, 0)",
        (new_id(), world.solo, other.id),
    )
    shelf = new_id()
    await temp_db.execute(
        "INSERT INTO collections (id, name, name_sort, owner_id, created_at)"
        " VALUES (?, 'own', 'own', ?, 0)",
        (shelf, other.id),
    )
    await temp_db.execute(
        "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
        (shelf, world.solo),
    )
    on_site = related_filter(site=world.site)
    for reveal in (False, True):
        viewer = replace(actors.guest, show_hidden=reveal)
        cells = (await access.card_counts(viewer, "site", [world.site]))[world.site]
        loops = (await access.list_loops(viewer, asset_filter=on_site)).total
        shelves = (await access.list_collections(viewer, asset_filter=on_site)).total
        assert (cells["loops"], cells["collections"]) == (loops, shelves) == (0, 1), reveal
