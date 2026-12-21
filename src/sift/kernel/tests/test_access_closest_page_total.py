# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page ordered by how well its words matched counts the files its own walk kept: its total is
the one a count reads, from one walk instead of two, and a wall whose pins were read apart from
the walk is still counted whole."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import (
    RELEVANCE,
    SIMILARITY,
    AllOf,
    AnyOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.search_index import index_assets
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_FILES = 30


@pytest.fixture
async def matched(access: Repository, actors: Actors, temp_db: Database) -> list[str]:
    """Files holding the word, every other one twice, the first ten shared with the guest; and
    as many again that hold it not."""
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root_id,),
    )
    made = []
    for index in range(2 * _FILES):
        asset_id = new_id()
        word = "harbour " if index < _FILES else "plain "
        name = f"{word}{word if index % 2 else ''}walk {index}.mp4"
        await temp_db.execute(
            "INSERT INTO assets (id, identity, media_type, original_filename, size_bytes,"
            " added_at) VALUES (?, ?, 'video', ?, ?, ?)",
            (asset_id, f"digest-total-{index}", name, 100 + index, index),
        )
        await temp_db.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
            " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
            (new_id(), asset_id, root_id, name, name),
        )
        made.append(asset_id)
    await index_assets(temp_db, rebuild=True)
    for asset_id in (*made[:10], *made[_FILES : _FILES + 10]):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    return made[:_FILES]


def _asked(sort: str, made: list[str]) -> AssetFilter:
    """The word as the search box writes it; by meaning, the model's two files, or the word's."""
    words = Where("text_match")
    if sort == SIMILARITY:
        named = Where("assets", (made[-1], made[0]))
        near = ((made[-1], 0.1), (made[0], 0.2))
        return AssetFilter(where=AnyOf((named, words)), text="harbour", neighbours=near)
    return AssetFilter(where=AllOf((words,)), text="harbour")


async def _page(
    db: Database, viewer: Viewer, asked: AssetFilter, sort: str, **more: Any
) -> tuple[int, int, int, list[str]]:
    counted = Counted(db.path)
    try:
        page = await FileReads(cast(Any, counted), cast(Any, None)).visible_assets(
            viewer, asset_filter=asked, sort=sort, **more
        )
        return page.total, page.total_bytes, len(page.items), counted.texts
    finally:
        counted.connection.close()


@pytest.mark.parametrize("sort", [RELEVANCE, SIMILARITY])
@pytest.mark.parametrize("who", ["admin", "guest"])
async def test_a_ranked_pages_total_is_its_own_walks(
    actors: Actors, matched: list[str], temp_db: Database, sort: str, who: str
) -> None:
    viewer = actors.admin if who == "admin" else actors.guest
    files = _FILES if who == "admin" else 10
    asked = _asked(sort, matched)
    total, size, shown, texts = await _page(temp_db, viewer, asked, sort, limit=4)
    newest = await _page(temp_db, viewer, asked, "newest", limit=4)
    assert (total, shown) == (files, 4)
    assert (total, size) == newest[:2] == (files, sum(range(100, 100 + files)))
    assert not any("AS total_count" in text for text in texts)
    deep = await _page(temp_db, viewer, asked, sort, limit=4, offset=files - 1)
    past = await _page(temp_db, viewer, asked, sort, limit=4, offset=files + 3)
    assert deep[:3] == (files, size, 1) and past[:3] == (files, size, 0)


async def test_a_ranked_wall_with_its_pins_read_apart_is_counted_whole(
    actors: Actors, matched: list[str], temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, pinned, updated_at) VALUES (?, ?, 1, 0)",
        (matched[3], actors.admin.id),
    )
    for sort in (RELEVANCE, SIMILARITY):
        total, _, shown, _ = await _page(
            temp_db, actors.admin, _asked(sort, matched), sort, limit=4, pinned_first=True
        )
        assert (total, shown) == (_FILES, 4)


async def _steps(db: Database, viewer: Viewer, asked: AssetFilter, sort: str, total: bool) -> int:
    stepped = Counted(db.path)
    try:
        await FileReads(cast(Any, stepped), cast(Any, None)).visible_assets(
            viewer, asset_filter=asked, sort=sort, limit=4, count_total=total
        )
        return stepped.steps
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("sort", [RELEVANCE, SIMILARITY])
async def test_a_ranked_pages_total_costs_no_step_of_its_own(
    actors: Actors, matched: list[str], temp_db: Database, sort: str
) -> None:
    """Counted, the page costs the steps it costs uncounted: the total is read off the files its
    walk kept, never walked again."""
    asked = _asked(sort, matched)
    bare = await _steps(temp_db, actors.admin, asked, sort, total=False)
    whole = await _steps(temp_db, actors.admin, asked, sort, total=True)
    assert whole == bare, f"{bare} steps uncounted, {whole} counted"
