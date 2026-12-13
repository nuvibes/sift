# SPDX-License-Identifier: AGPL-3.0-or-later
"""A word too short for the index, typed beside one the index holds, is tested on that word's
matches alone: the page and its total cost steps with the files matched, not with the library."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.constraints import AllOf, AssetFilter, Where, fts_contains, fts_match
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.search_index import index_assets
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration


class _Stepped:
    """A plain connection counting the statement steps of every read."""

    def __init__(self, path: Path) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _add(temp_db: Database, root_id: str, names: list[str], start: int) -> None:
    async with temp_db.write() as c:
        for index, name in enumerate(names, start):
            asset_id = new_id()
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                " VALUES (?, ?, 'video', ?, ?)",
                (asset_id, f"digest-short-{index}", name, index),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
                (new_id(), asset_id, root_id, name, name),
            )
    await index_assets(temp_db, rebuild=True)


def _words(text: str) -> AllOf:
    """The words as the search compiles them: the half the index holds, the half it does not."""
    halves = (("text_match", fts_match(text)), ("text_contains", fts_contains(text)))
    return AllOf(tuple(Where(key) for key, words in halves if words is not None))


def _read(path: Path, viewer: Any, text: str) -> tuple[int, list[str], int]:
    stepped = _Stepped(path)
    try:
        page = asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).visible_assets(
                viewer,
                asset_filter=AssetFilter(where=_words(text), text=text),
                limit=20,
            )
        )
        return stepped.steps, [item.asset.id for item in page.items], page.total
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("who", ["admin", "guest"])
async def test_a_short_word_beside_an_indexed_one_costs_with_the_matches(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path, who: str
) -> None:
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root_id,),
    )
    await temp_db.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'root', ?, ?, 'share', 0)",
        (new_id(), root_id, actors.guest.id),
    )
    matched = [f"harbour {'ab' if index % 2 else 'cd'} {index}.mp4" for index in range(30)]
    await _add(temp_db, root_id, matched, 0)
    await _add(temp_db, root_id, [f"walk ab {index}.mp4" for index in range(300)], 100)
    viewer = getattr(actors, who)
    path = tmp_path / "test.sqlite3"
    small, shown, total = await asyncio.to_thread(_read, path, viewer, "harbour ab")
    alone, _, _ = await asyncio.to_thread(_read, path, viewer, "harbour")
    assert (len(shown), total) == (15, 15)
    await _add(temp_db, root_id, [f"walk ab {index}.mp4" for index in range(300, 1200)], 1000)
    large, again, total = await asyncio.to_thread(_read, path, viewer, "harbour ab")
    alone_large, _, _ = await asyncio.to_thread(_read, path, viewer, "harbour")
    assert (again, total) == (shown, 15)
    # The short word's own share: what it adds to the indexed word's read.
    added, added_large = small - alone, large - alone_large
    assert added_large < 1.5 * added + 500, f"it added {added} steps, then {added_large}"
    if who == "admin":
        # A guest's word is read over the files the guest may see (`per viewer` in the ledger).
        assert large < 1.5 * small, f"{small} steps over 330 files, {large} over 1,230"
