# SPDX-License-Identifier: AGPL-3.0-or-later
"""A ranked page holds the files its walk kept in its own connection's temporary table."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace

import pytest

from sift.kernel.access import RELEVANCE, AssetFilter, Repository, Viewer, Where
from sift.kernel.db import Database, HeldRead, Params, Row
from sift.kernel.tests.test_access_closest_page_total import matched as matched
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration


async def _held(db: Database) -> list[int]:
    """How many rows each read connection still holds, of those that made the table."""
    left = []
    async with db.read() as one, db.read() as other:
        for connection in (one, other):
            try:
                async with connection.execute("SELECT COUNT(*) FROM temp.kept_files") as rows:
                    left += [int(row[0]) for row in await rows.fetchall()]
            except sqlite3.OperationalError:
                continue
    return left


async def _wall(access: Repository, viewer: Viewer, word: str) -> tuple[int, int, list[str]]:
    asked = AssetFilter(where=Where("text_match"), text=word)
    page = await access.visible_assets(viewer, sort=RELEVANCE, limit=6, asset_filter=asked)
    return page.total, page.total_bytes, [item.asset.id for item in page.items]


async def test_two_walls_read_at_once_each_answer_their_own(
    access: Repository, actors: Actors, temp_db: Database, matched: list[str]
) -> None:
    """Each of two connections holds its own files, and neither is left holding one."""
    asks = ((actors.admin, "harbour"), (actors.guest, "plain"), (actors.guest, "harbour"))
    async with temp_db.read(), temp_db.read():
        pass  # Both are open from here on, and the walls read at once are shared between them.
    alone = [await _wall(access, *ask) for ask in asks]
    assert [total for total, _, _ in alone] == [30, 10, 10]
    for _ in range(5):
        together = await asyncio.gather(*(_wall(access, *ask) for ask in asks * 2))
        assert together == alone * 2
    left = await _held(temp_db)
    assert len(left) == 2, "two connections read these walls"
    assert not any(left)


async def test_a_wall_that_fails_leaves_no_file_held(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    matched: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held_read = temp_db.fetch_held

    async def failing(held: HeldRead, params: Params) -> list[Row]:
        broken = held.read + ", abs(-9223372036854775807 - 1)"
        return await held_read(replace(held, read=broken), params)

    with monkeypatch.context() as patched:
        patched.setattr(temp_db, "fetch_held", failing)
        with pytest.raises(sqlite3.Error, match="overflow"):
            await _wall(access, actors.admin, "harbour")
    assert not any(await _held(temp_db))
    assert (await _wall(access, actors.admin, "harbour"))[0] == 30
