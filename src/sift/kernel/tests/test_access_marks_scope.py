# SPDX-License-Identifier: AGPL-3.0-or-later
"""A viewer's own marks on files no longer shared with them: the files are neither shown nor
counted, under any mark and in any column of marks."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.kernel.tests.test_access_column_scope import _file
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

_MARKS = ("favorite", "rated", "pinned", "opened", "o_counted")
_COLUMNS = ("fav", "rating", "o_count", "viewed")
_MARK = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, o_count, last_viewed_at,"
    " view_count, pinned, updated_at) VALUES (?, ?, 1, 7, 2, 1700000000, 1, 1, 0)"
)


@pytest.fixture
async def library(access: Repository, actors: Actors, temp_db: Database) -> dict[str, list[str]]:
    """Twelve files shared with the guest, six of them marked, and eight more shared for now."""
    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root, "root", "/library", _EPOCH),
    )
    stays = [await _file(temp_db, root) for _ in range(12)]
    leaves = [await _file(temp_db, root) for _ in range(8)]
    for asset_id in stays + leaves:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    for asset_id in stays[:6]:
        await temp_db.execute(_MARK, (asset_id, actors.guest.id))
    return {"stays": stays, "leaves": leaves}


async def _read(db: Database, viewer: Viewer) -> dict[str, tuple[int, Any]]:
    """Steps and answer of a page under each mark, and of each column of marks."""
    found: dict[str, tuple[int, Any]] = {}
    counted = Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        for mark in _MARKS:
            asked, began = AssetFilter(where=AllOf((Where(mark),))), counted.steps
            page = await reads.visible_assets(viewer, limit=50, asset_filter=asked)
            shown = sorted(item.asset.id for item in page.items)
            found[mark] = (counted.steps - began, (shown, page.total))
        for column in _COLUMNS:
            began = counted.steps
            rows = await reads.facet_counts(viewer, column)
            found[column] = (counted.steps - began, [(row.value, row.count) for row in rows])
    finally:
        counted.connection.close()
    return found


async def test_marks_left_on_files_taken_back_show_and_count_nothing(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    for asset_id in library["leaves"]:
        await access.revoke(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    never_marked = await _read(temp_db, actors.guest)
    assert never_marked["favorite"][1] == (sorted(library["stays"][:6]), 6)

    for asset_id in library["leaves"]:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
        await temp_db.execute(_MARK, (asset_id, actors.guest.id))
    assert (await _read(temp_db, actors.guest))["favorite"][1][1] == 14
    for asset_id in library["leaves"]:
        await access.revoke(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)

    marked_then_taken_back = await _read(temp_db, actors.guest)
    assert {name: read[1] for name, read in marked_then_taken_back.items()} == {
        name: read[1] for name, read in never_marked.items()
    }
