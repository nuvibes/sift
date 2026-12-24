# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page ordered by how well its words matched costs steps in proportion to the files matched:
the ranking is looked up for each file, never read through for each file."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Repository
from sift.kernel.access.constraints import AssetFilter
from sift.kernel.access.repository.assets import (
    RANKED_LIST,
    RELEVANCE,
    SIMILARITY,
    assets_query,
    page_query,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.search_index import index_assets
from sift.kernel.db import Database, HeldRead
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration


async def _add(temp_db: Database, root_id: str, count: int, start: int, *, analysed: bool) -> None:
    """`count` files whose names hold the word, every other one twice, so scores tie and differ."""
    async with temp_db.write() as c:
        for index in range(start, start + count):
            asset_id = new_id()
            name = f"harbour {'harbour ' if index % 2 else ''}walk {index}.mp4"
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                " VALUES (?, ?, 'video', ?, ?)",
                (asset_id, f"digest-ranked-{index}", name, index % 7),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
                (new_id(), asset_id, root_id, name, name),
            )
    await index_assets(temp_db, rebuild=True)
    if analysed:
        await temp_db.execute("ANALYZE")


def _page_steps(path: Path, actors: Actors, sort: str) -> tuple[int, int]:
    stepped = Counted(path)
    try:
        asked = AssetFilter(text="harbour")
        if sort == SIMILARITY:
            # Half the files named nearest by a model, as a search by meaning hands them in.
            ids = asyncio.run(stepped.fetch_all("SELECT id FROM assets ORDER BY rowid"))
            near = tuple((str(row[0]), index / 1000) for index, row in enumerate(ids[::2]))
            asked = replace(asked, neighbours=near)
        stepped.steps = 0
        page = asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).visible_assets(
                actors.admin, asset_filter=asked, sort=sort, limit=20, count_total=False
            )
        )
        return stepped.steps, len(page.items)
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("sort", [RELEVANCE, SIMILARITY])
@pytest.mark.parametrize("analysed", [True, False], ids=["analysed", "never-analysed"])
async def test_a_page_ranked_by_its_words_grows_with_the_files_matched_not_their_square(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    tmp_path: Path,
    analysed: bool,
    sort: str,
) -> None:
    """Twice the matched files costs about twice the steps, not four times, with the library's
    statistics gathered and before they ever are."""
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', '/r', 0)",
        (root_id,),
    )
    await _add(temp_db, root_id, 300, 0, analysed=analysed)
    path = tmp_path / "test.sqlite3"
    small, shown = await asyncio.to_thread(_page_steps, path, actors, sort)
    assert shown == 20
    await _add(temp_db, root_id, 300, 300, analysed=analysed)
    large, _ = await asyncio.to_thread(_page_steps, path, actors, sort)
    assert large < 2.6 * small, f"{small} steps for 300 matches, {large} for 600"


def test_a_ranked_page_joins_no_ranking_to_the_files_it_walks() -> None:
    """The walk merges the rankings' rows with its own by sorting, and the page's rows read their
    scores off the page: neither joins a ranking, which no index holds."""
    for sort in (RELEVANCE, SIMILARITY):
        page = assets_query(sort, "\n1", arranged=False, counted=False)
        assert "LEFT JOIN relevance" not in page and "LEFT JOIN semantic" not in page
        assert "GROUP BY merged.id" in page


def test_a_page_of_a_viewers_own_list_never_reads_the_librarys_ranking() -> None:
    """Neither as its files are held nor as the page is sorted from them."""
    theirs = f"\na.id IN (SELECT value FROM {RANKED_LIST})"  # noqa: S608
    for where, by_index in ((theirs, False), ("\n1", True)):
        page = page_query(RELEVANCE, where, arranged=False, counted=False)
        assert isinstance(page, HeldRead)
        for statement in (page.fill, page.read):
            assert ("bm25(assets_fts)" in statement) is by_index
