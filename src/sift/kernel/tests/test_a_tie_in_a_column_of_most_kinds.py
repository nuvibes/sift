# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two people on as many images as each other keep one order in the People column of images,
whether the counts kept per kind are filled or still filling, however many videos either is on."""

from __future__ import annotations

import pytest

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_access_shuffle_walk import _shelf
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.integration


async def test_a_tie_reads_in_one_order_while_the_counts_fill_and_after(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    kinds = await _shelf(temp_db, world, 60)
    first, second = sorted((new_id(), new_id()))
    for person, name in ((first, "Bryn Calloway"), (second, "Elina Sorrel")):
        await temp_db.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person, name)
        )
    images = [asset_id for asset_id, kind in kinds.items() if kind == "image"]
    videos = [asset_id for asset_id, kind in kinds.items() if kind == "video"]
    on = [(one, (first, second)[n % 2]) for n, one in enumerate(images)]
    # Over every file the second is on more, so the column of every file has them the other way.
    for asset_id, person in [*on, *((one, second) for one in videos)]:
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
            " VALUES (?, ?, 'manual', 0)",
            (asset_id, person),
        )

    asked = AssetFilter(where=Where("media_type", ("image",)))

    async def column() -> list[tuple[str, int]]:
        rows = await access.facet_counts(actors.admin, "people", asset_filter=asked, limit=200)
        return [(one.value, one.count) for one in rows if one.value in (first, second)]

    # Filled counts are remembered as filled, so the filling ones are read first.
    await temp_db.execute("UPDATE visibility_by_media SET done = 0")
    await temp_db.execute("UPDATE visibility_by_column SET done = 0")
    assert await column() == [(first, 20), (second, 20)]
    await temp_db.execute("UPDATE visibility_by_media SET done = 1")
    await temp_db.execute("UPDATE visibility_by_column SET done = 1")
    assert await column() == [(first, 20), (second, 20)]
