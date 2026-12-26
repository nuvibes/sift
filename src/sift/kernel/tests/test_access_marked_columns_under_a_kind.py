# SPDX-License-Identifier: AGPL-3.0-or-later
"""Under one kind of file, a column of the viewer's own marks is read from the files they marked:
four times the files of that kind cost it nothing more."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access.constraints import AssetFilter, Where
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, World, plain_files
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

#: Each column, with the value a marked file holds and the value every other file holds.
_MARKED = {
    "fav": ("yes", "no"),
    "rating": ("8", "none"),
    "o_count": ("1", "0"),
    "viewed": ("done", "none"),
}


def _read(path: Path, viewer: Viewer) -> dict[str, tuple[int, dict[str, int]]]:
    """Each column under Image: the steps it took, and the files under each value."""
    images = AssetFilter(where=Where("media_type", ("image",)))
    said = {}
    for facet in _MARKED:
        counted = Counted(path)
        try:
            reads = FileReads(cast(Any, counted), cast(Any, None))
            column = asyncio.run(reads.facet_columns(viewer, [facet], asset_filter=images))
            said[facet] = counted.steps, {one.value: one.count for one in column[facet]}
        finally:
            counted.connection.close()
    return said


async def test_a_column_of_marks_under_one_kind_costs_the_marked_files_only(
    actors: Actors, temp_db: Database, world: World, tmp_path: Path
) -> None:
    path = tmp_path / "test.sqlite3"
    await plain_files(temp_db, world.mid, 100)
    # One image and one video marked, so the kind still narrows what the column counts.
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, o_count,"
        " last_viewed_at, updated_at)"
        " SELECT MAX(id), ?, 1, 8, 1, 1, 1 FROM assets GROUP BY media_type",
        (actors.admin.id,),
    )
    await temp_db.execute("ANALYZE")
    small = await asyncio.to_thread(_read, path, actors.admin)
    await plain_files(temp_db, world.mid, 400)
    large = await asyncio.to_thread(_read, path, actors.admin)
    for facet, (marked, unmarked) in _MARKED.items():
        few, many = small[facet][1], large[facet][1]
        assert few[marked] == many[marked] == 1, facet
        assert many[unmarked] == few[unmarked] + 200, facet
        assert large[facet][0] == small[facet][0], (facet, small[facet][0], large[facet][0])
