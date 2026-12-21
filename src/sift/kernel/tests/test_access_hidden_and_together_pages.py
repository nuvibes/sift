# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pages whose walk would cost the library or every keyed file rather than the page.

A page of hidden files alone walks the viewer's own hidden files off their index while they are
few: walked in the sort's order it passes every file the viewer sees to find none. A page under a
photo set is read from its members, as its files sit together in every order. A sort the viewer's
own key leads, asked for those keyed files alone, walks them off the key's index and builds no
list of them first."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.access.constraints import PREDICATES
from sift.kernel.access.repository import read_files
from sift.kernel.access.repository.asset_orders import _ORDER_TAILS, ORDER_DRIVES, their_order
from sift.kernel.access.repository.assets import (
    _DRIVES,
    DRIVE_CONCEALED,
    DRIVE_LIBRARY,
    DRIVE_VERDICT,
    KEYED_FIRST,
    assets_query,
    shuffle_binds,
)
from sift.kernel.access.repository.read_files import FileReads, _drive_of, _of_few
from sift.kernel.db import Database, Row
from sift.kernel.tests.test_access_keyed_orders import _marked, _ways
from sift.kernel.tests.test_columns_of_kinds import _Heard
from sift.kernel.tests.test_columns_of_kinds import library as keyed_library
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

_FILES = 400

_BINDS = {
    "viewer": "u",
    "is_admin": 1,
    "asset_id": None,
    "reveal": 1,
    "reveal_named": 1,
    "limit": 30,
    "offset": 0,
    "hidden_only": 1,
    "pinned_first": 0,
    "tag_id": None,
    "collection_id": None,
    "photo_set_id": None,
    "folder_ids_groups": None,
    "folder_depth_direct": 0,
    "text_rank": None,
    "semantic_rank": None,
    "after_key": None,
    "after_id": None,
    **shuffle_binds(3, _FILES),
}


@pytest.fixture
async def library(access: object, temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at, size_bytes)"
            " VALUES (?, ?, 1, 'image', ?, ?)",
            [(f"f{n:05}", f"hidden-{n}", n, n % 7) for n in range(_FILES)],
        )
        await connection.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at, disabled)"
            " VALUES ('u', 'hides', 'x', 'admin', 0, 0)"
        )
        await connection.executemany(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES ('u', ?, ?)",
            [(f"f{n:05}", int(n % 9 == 0)) for n in range(_FILES)],
        )
        await connection.execute("ANALYZE")


async def test_a_hidden_page_walks_the_hidden_files_and_finds_the_same_rows(
    temp_db: Database, library: None
) -> None:
    plain, bound = AssetFilter().predicate()
    async with temp_db.write() as connection:
        for sort in _ORDER_TAILS:
            hidden = assets_query(sort, plain, arranged=False, counted=False, drive=DRIVE_CONCEALED)
            # nosemgrep: sift-no-string-built-sql
            plan = await connection.execute_fetchall("EXPLAIN QUERY PLAN " + hidden, _BINDS | bound)
            steps = [str(row[3]) for row in plan]
            assert any("ix_viewer_assets_concealed" in step for step in steps), (sort, steps)
            assert not [step for step in steps if step.split()[:2] == ["SCAN", "a"]], (sort, steps)
            walked = assets_query(sort, plain, arranged=False, counted=False, drive=DRIVE_LIBRARY)
            got = await connection.execute_fetchall(hidden, _BINDS | bound)
            want = await connection.execute_fetchall(walked, _BINDS | bound)
            assert [row["id"] for row in got] == [row["id"] for row in want], sort
            assert got, sort


def _stats(permitted: int, concealed: int, library: int) -> Row:
    # A stored row is read by its names alone, so a mapping stands in for it.
    return cast(
        Row,
        {"permitted": permitted, "concealed": concealed, "library": library, "refilling": 0},
    )


def test_a_hidden_page_walks_the_hidden_files_while_few_are_shown() -> None:
    # A guest holds no hidden file; a shut vault shows none of many; an open one shows them all.
    assert _drive_of(_stats(68_000, 0, 309_000), hidden=True, reveal=1) == DRIVE_CONCEALED
    assert _drive_of(_stats(309_000, 13_000, 309_000), hidden=True, reveal=0) == DRIVE_CONCEALED
    assert _drive_of(_stats(309_000, 13_000, 309_000), hidden=True, reveal=1) == DRIVE_LIBRARY
    assert _drive_of(None, hidden=True, reveal=1) == DRIVE_CONCEALED
    # Any other page is chosen as before.
    assert _drive_of(_stats(68_000, 0, 309_000)) == DRIVE_LIBRARY
    assert _drive_of(_stats(1_000, 0, 309_000)) == DRIVE_VERDICT


def test_a_photo_set_is_read_from_its_members_however_many() -> None:
    stats = _stats(1_000_000, 0, 1_000_000)
    counted = [{"permitted": 22_000, "concealed": 0, "permitted_bytes": 0, "concealed_bytes": 0}]
    photo_set = AssetFilter(where=Where("photo_sets", ("s",)))
    person = AssetFilter(where=Where("people", ("p",)))
    assert _of_few(stats, counted, 22_000, photo_set)
    assert not _of_few(stats, counted, 22_000, person)


async def _ids(access: Repository, viewer: Any, sort: str, **asked: Any) -> list[str]:
    page = await access.visible_assets(viewer, sort=sort, **asked)
    return [item.asset.id for item in page.items]


@pytest.mark.parametrize("sort", sorted(set(KEYED_FIRST) & set(ORDER_DRIVES)))
async def test_a_keyed_sort_of_its_keyed_files_alone_walks_them_off_the_key(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    sort: str,
) -> None:
    files = await keyed_library(temp_db, access, world, actors)
    await _marked(temp_db, actors, files)
    mark = KEYED_FIRST[sort][0]
    keyed_alone = AssetFilter(where=Where(mark))
    for viewer in _ways(actors):
        # Anybody but an admin walks their own keyed files where a key of theirs is kept.
        driven = their_order(sort, admin=viewer.is_admin) or ORDER_DRIVES[sort]
        drive_from = _DRIVES[driven[0]][0]
        for offset, limit in ((0, 200), (0, 4), (3, 5)):
            asked = {"asset_filter": keyed_alone, "offset": offset, "limit": limit}
            keyed = await _ids(access, viewer, sort, **asked)
            monkeypatch.setattr(read_files, "KEYED_FIRST", {})
            plain = await _ids(access, viewer, sort, **asked)
            monkeypatch.undo()
            assert keyed == plain, (sort, viewer.role, viewer.concealment, asked)
        heard = _Heard(temp_db.path)
        try:
            await FileReads(cast(Any, heard), cast(Any, None)).visible_assets(
                viewer, sort=sort, asset_filter=keyed_alone, limit=3
            )
        finally:
            heard.connection.close()
        walks = [sql for sql in heard.sent if drive_from in sql]
        assert walks, sort
        assert not [sql for sql in walks if PREDICATES[mark] in sql], sort
