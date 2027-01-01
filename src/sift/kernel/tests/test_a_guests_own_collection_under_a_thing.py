# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.access import AllOf, AssetFilter, Repository, Viewer, Where
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.tests.test_columns_of_kinds import _ALWAYS, _ways
from sift.kernel.tests.test_columns_of_things import _asked, _things, columns_agree
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

_COLUMN = ("collections",)


async def _shelved(db: Database, owner: str | None, file: str) -> None:
    collection = new_id()
    await db.execute(
        "INSERT INTO collections (id, name, name_sort, owner_id, created_at) VALUES (?, ?, ?, ?, 0)",
        (collection, "Shelf", sort_key("Shelf"), owner),
    )
    await db.execute(
        "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
        (collection, file),
    )


async def _told(
    access: Repository, viewers: list[Viewer], terms: list[Where], *, walked: bool
) -> list[object]:
    told: list[object] = []
    for viewer in viewers:
        for term in terms:
            asked = AllOf((term, _ALWAYS)) if walked else term
            column = await access.facet_columns(
                viewer, _COLUMN, asset_filter=AssetFilter(where=asked)
            )
            told.append(
                [
                    (one.value, one.count)
                    for one in column["collections"]
                    if one.value in ("any", "none")
                ]
            )
    return told


@pytest.mark.parametrize("walked", [False, True], ids=["kept", "counted"])
async def test_a_guests_own_collection_moves_no_count_under_any_thing(
    walked: bool, access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    things = await _things(temp_db, access, world, actors)
    viewers, terms = _ways(actors), _asked(things)
    lonely = things.shelf.files[8]
    before = await _told(access, viewers, terms, walked=walked)

    await _shelved(temp_db, actors.guest.id, lonely)

    assert await _told(access, viewers, terms, walked=walked) == before
    await columns_agree(access, actors, things)

    await _shelved(temp_db, None, lonely)
    assert await _told(access, viewers, terms, walked=walked) != before
