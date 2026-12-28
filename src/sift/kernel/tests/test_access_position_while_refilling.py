# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's place while the viewer's kept counts refill (`visibility_refill`): those counts read
low until the refill ends, so a place counted from the far end of the wall would come out short of
the first row. The place is the ranked one all the same, and a page opened at it is served."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access import Repository, visibility_refill
from sift.kernel.access.repository import read_file_positions
from sift.kernel.access.repository.assets import KEYED_FIRST, SEEKABLE_SORTS
from sift.kernel.db import Database
from sift.kernel.tests.test_access_counted_position import _keyed
from sift.kernel.tests.test_columns_of_kinds import library
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("counted", ["none of them", "all but one"])
async def test_a_place_counted_while_the_counts_refill_is_the_ranked_place(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    counted: str,
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    files = await library(temp_db, access, world, actors)
    await _keyed(temp_db, files)
    every = [str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM assets")]
    guest = actors.guest

    async def ranked(**asked: Any) -> int | None:
        with monkeypatch.context() as patched:
            patched.setattr(read_file_positions, "SEEKABLE_SORTS", frozenset())
            patched.setattr(read_file_positions, "_KEYED_COUNTED", frozenset())
            patched.setattr(read_file_positions, "_KEYED_IN_MEMORY", frozenset())
            return await access.position_of(**asked)

    # A guest whose counts are owed: read as none at first, then as those the refill has reached.
    await temp_db.execute(
        "INSERT INTO visibility_refill (user_id, after) VALUES (?, '')", (guest.id,)
    )
    if counted == "none of them":
        await temp_db.execute("DELETE FROM viewer_stats WHERE user_id = ?", (guest.id,))
    else:
        await temp_db.execute(
            "UPDATE viewer_stats SET permitted = permitted - 1 WHERE user_id = ?", (guest.id,)
        )
    for sort in sorted(SEEKABLE_SORTS | set(KEYED_FIRST)):
        for asset_id in every:
            asked: dict[str, Any] = {"viewer": guest, "asset_id": asset_id, "sort": sort, "seed": 5}
            at = await access.position_of(**asked)
            assert at == await ranked(**asked), (sort, asset_id)
            if at is not None:
                page = await access.visible_assets(guest, limit=2, offset=at, sort=sort, seed=5)
                assert page.items and page.items[0].asset.id == asset_id, (sort, asset_id)
