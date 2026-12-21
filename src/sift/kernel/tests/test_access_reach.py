# SPDX-License-Identifier: AGPL-3.0-or-later
"""How far a filter reaches is counted no further than asked, at the cost of that many rows."""

from __future__ import annotations

from typing import Any, cast

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World
from sift.testing.steps import Counted


async def _shelf(database: Database, world: World, how_many: int) -> list[str]:
    """Videos, each with a copy, oldest first."""
    made = []
    for index in range(how_many):
        asset_id = new_id()
        await database.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, original_filename,"
            " added_at) VALUES (?, ?, 1, 'video', ?, ?)",
            (asset_id, f"digest-reach-{asset_id}", f"reach {index}.mp4", index),
        )
        await database.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
            (new_id(), asset_id, world.root, f"reach {index}.mp4", f"reach {index}.mp4"),
        )
        made.append(asset_id)
    return made


async def test_a_reach_is_the_count_cut_at_its_bound(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """The files a filter keeps, up to the bound; a guest's no more than they are shown."""
    made = await _shelf(temp_db, world, 30)
    some = AssetFilter(where=Where("assets", tuple(made[:12])))
    assert await access.reaches(actors.admin, some, at_most=5) == 5
    assert await access.reaches(actors.admin, some, at_most=50) == 12
    assert await access.reaches(actors.guest, some, at_most=50) == 0
    page = await access.visible_assets(actors.admin, asset_filter=some, limit=1)
    assert page.total == 12


async def test_a_reach_costs_its_bound_not_the_wall(
    actors: Actors, world: World, temp_db: Database
) -> None:
    """A reach of ten over four hundred files stops at ten of them, where the count reads all."""
    made = await _shelf(temp_db, world, 400)
    counted = Counted(temp_db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        videos = AssetFilter(where=Where("assets", tuple(made)))
        assert await reads.reaches(actors.admin, videos, at_most=10) == 10
        reach = counted.each[-1]
        page = await reads.visible_assets(actors.admin, asset_filter=videos, limit=1)
        whole = counted.each[-1]
    finally:
        counted.connection.close()
    assert page.total == 400
    assert reach * 5 < whole, (reach, whole)
