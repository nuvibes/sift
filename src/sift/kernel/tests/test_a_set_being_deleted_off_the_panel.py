# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's Photo Sets column, and its typed search, leave out a set being deleted, whose
pictures are still being let go: off the counts kept by name, and off the files themselves."""

from __future__ import annotations

import pytest

from sift.kernel.access import AssetFilter, Repository, Viewer, Where
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.db import Database
from sift.kernel.tests.test_access_photo_sets_deleting import _BEGIN, _a_set, _shared, _ways
from sift.testing.fixtures import Actors, World

_HAS = ("any", "none")
_ASKED = (AssetFilter(), AssetFilter(where=Where("media_type", ("video",))))


async def _column(access: Repository, viewer: Viewer) -> list[object]:
    said: list[object] = []
    for asked in _ASKED:
        column = await access.facet_columns(viewer, ("photo_sets",), asset_filter=asked)
        said.append(
            sorted((one.value, one.count) for one in column["photo_sets"] if one.value not in _HAS)
        )
        found = await access.facet_names_matched(viewer, "photo_sets", "o", asset_filter=asked)
        said.append(sorted((one.value, one.count) for one in found))
    return said


@pytest.mark.parametrize("whole", [True, False])
async def test_a_set_being_deleted_is_no_value_of_the_column(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    whole: bool,
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    await _shared(temp_db, world, actors)
    # Two of one name share a file, so the name stays with the files of the one staying.
    await _a_set(temp_db, "cove", world.solo)
    going = [
        await _a_set(temp_db, "cove", world.solo, world.twin),
        await _a_set(temp_db, "going", world.twin, world.loose),
    ]
    if not whole:
        await temp_db.execute("UPDATE photo_sets SET name = 'Going' WHERE name = 'going'")
    held = await temp_db.fetch_one(bm.SET_NAME_WHOLE_NOW)
    assert held is not None and bool(held["done"]) is whole
    assert "going" in repr(await _column(access, actors.admin)).lower()

    for one in going:
        await temp_db.execute(_BEGIN, (one,))
    names = [("cove", 1), ("photo set", 1)]
    for viewer in _ways(actors):
        assert await _column(access, viewer) == [names] * 4, (viewer.role, whole)
