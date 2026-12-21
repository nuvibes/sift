# SPDX-License-Identifier: AGPL-3.0-or-later
"""A sort the viewer's own state leads (rated, favorite, viewed, most viewed, O count, favorited)
reads that viewer's keyed files first and the rest after them, and every page of it is the page
the plain walk of the whole wall gives, for each user and every way a vault can stand."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import Concealment, Repository, Viewer
from sift.kernel.access.edited import INDEX_EDITED_AT
from sift.kernel.access.repository import read_files
from sift.kernel.access.repository.assets import KEYED_FIRST
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.schema import initialize_catalog
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _file, _Heard, library
from sift.testing.fixtures import Actors, World

_STATE = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, view_count,"
    " last_viewed_at, o_count, pinned, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)"
    " ON CONFLICT (asset_id, user_id) DO UPDATE SET favorite = excluded.favorite,"
    " rating = excluded.rating, view_count = excluded.view_count,"
    " last_viewed_at = excluded.last_viewed_at, o_count = excluded.o_count,"
    " pinned = excluded.pinned"
)

_HEART = (
    "INSERT INTO opinions (id, user_id, subject_kind, subject_id, kind, before, after, at)"
    " VALUES (?, ?, 'asset', ?, 'favorite', ?, ?, ?)"
)


def _ways(actors: Actors) -> list[Viewer]:
    return [
        one
        for base in (actors.admin, actors.guest)
        for one in (
            base,
            replace(base, show_hidden=True),
            replace(base, concealment=Concealment.PLACEHOLDER),
        )
    ]


async def _marked(temp_db: Database, actors: Actors, files: list[str]) -> None:
    """Each user's marks over some files, with ties, a vaulted file among them, and a pin."""
    for user, step in ((actors.admin.id, 1), (actors.guest.id, 2)):
        for index, asset_id in enumerate(files[::step]):
            rated = None if index % 4 == 3 else index % 3 + 1
            viewed = None if index % 5 == 4 else 1000 + index % 3
            await temp_db.execute(
                _STATE,
                (asset_id, user, index % 2, rated, index % 4, viewed, index % 3, int(index == 2)),
            )
            if index % 3 != 1:
                await temp_db.execute(_HEART, (new_id(), user, asset_id, 0, 1, 2000 + index % 2))
    # Edited moments, with ties, which the sort breaks by when the file was added.
    for index, asset_id in enumerate(files[::2]):
        await temp_db.execute(
            "INSERT OR REPLACE INTO asset_edits (asset_id, edited_at) VALUES (?, ?)",
            (asset_id, 5000 + index % 2),
        )
    await temp_db.execute("UPDATE assets SET added_at = rowid % 3")


async def _ids(access: Repository, viewer: Viewer, sort: str, **asked: object) -> list[str]:
    page = await access.visible_assets(viewer, sort=sort, **asked)  # type: ignore[arg-type]
    return [item.asset.id for item in page.items]


@pytest.mark.parametrize("sort", sorted(KEYED_FIRST))
async def test_a_sort_led_by_the_viewers_own_keys_is_the_plain_walks_order(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    sort: str,
) -> None:
    files = await library(temp_db, access, world, actors)
    await _marked(temp_db, actors, files)
    for viewer in _ways(actors):
        for pinned_first in (False, True):
            for offset, limit in ((0, 200), (0, 4), (3, 5), (8, 4), (12, 6), (30, 4)):
                asked = {"offset": offset, "limit": limit, "pinned_first": pinned_first}
                keyed = await _ids(access, viewer, sort, **asked)
                monkeypatch.setattr(read_files, "KEYED_FIRST", {})
                plain = await _ids(access, viewer, sort, **asked)
                monkeypatch.undo()
                assert keyed == plain, (sort, viewer.role, viewer.concealment, asked)


class _Stepped(_Heard):
    """A plain connection that counts the steps of SQLite's machine every statement takes."""

    def __init__(self, path: object) -> None:
        super().__init__(path)
        self.steps = 0

        def step() -> int:
            self.steps += 1
            return 0

        self.connection.set_progress_handler(step, 1)


async def test_a_keyed_sorts_first_page_reads_no_more_in_a_larger_library(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """The keyed files lead and fill the page: files nobody marked are never read for it."""
    files = await library(temp_db, access, world, actors)
    await _marked(temp_db, actors, files)
    sizes: list[dict[tuple[str, str], int]] = []
    for _ in range(2):
        for _n in range(150):
            await _file(temp_db, "image", (world.root_two, None, f"plain-{new_id()}.jpg"))
        taken: dict[tuple[str, str], int] = {}
        for viewer in (actors.admin, actors.guest):
            for sort in sorted(KEYED_FIRST):
                heard = _Stepped(temp_db.path)
                try:
                    await FileReads(cast(Any, heard), cast(Any, None)).visible_assets(
                        viewer, sort=sort, limit=3
                    )
                finally:
                    heard.connection.close()
                taken[(str(viewer.role), sort)] = heard.steps
        sizes.append(taken)
    assert sizes[0] == sizes[1]


#: A real library's statistics: a million files, two in three edited, moments shared by about 49.
_EDITED_SKEW = (
    ("asset_edits", "ix_asset_edits_at", "674280 49"),
    ("asset_edits", "asset_edits", "674280 1"),
    ("assets", "sqlite_autoindex_assets_1", "1000000 1"),
)


async def test_the_edited_sort_walks_its_moments_under_a_real_librarys_statistics(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Two in three files edited: the page walks the moments' index newest first, never every
    file sorted; anybody but an admin walks their own edited files' keys the same way."""
    files = await library(temp_db, access, world, actors)
    await _marked(temp_db, actors, files)
    await temp_db.execute("ANALYZE")
    for table, index, stat in _EDITED_SKEW:
        await temp_db.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
        await temp_db.execute("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", (table, index, stat))
    for viewer in (actors.admin, actors.guest):
        heard = _Heard(temp_db.path)
        try:
            heard.connection.execute("ANALYZE sqlite_schema")
            reads = FileReads(cast(Any, heard), cast(Any, None))
            await reads.visible_assets(viewer, sort="edited", limit=3)
            plans = []
            sent = list(heard.sent)
            walked, index = (
                ("FROM asset_edits e", "SCAN e USING COVERING INDEX ix_asset_edits_at")
                if viewer.is_admin
                else (
                    "FROM viewer_order_keys k",
                    "SEARCH k USING COVERING INDEX ix_viewer_order_edited",
                )
            )
            for statement in sent:
                if walked not in statement:
                    continue
                rows = heard.connection.execute(
                    "EXPLAIN QUERY PLAN " + statement,  # nosemgrep: sift-no-string-built-sql
                    dict.fromkeys(_names(statement)) | {"viewer": viewer.id},
                ).fetchall()
                plans.append(" | ".join(str(row[3]) for row in rows))
        finally:
            heard.connection.close()
        assert plans, sent
        for plan in plans:
            assert index in plan, plan
            # Their page is one statement in the index's order: nothing is sorted.
            assert viewer.is_admin or "TEMP B-TREE" not in plan, plan
            assert "SCAN a " not in plan + " " and "SCAN a\n" not in plan, plan


def _names(statement: str) -> set[str]:
    return set(re.findall(r":([a-z_][a-z0-9_]*)", statement))


async def test_a_catalog_at_version_ninety_three_is_given_the_moments_index(
    access: Repository, temp_db: Database
) -> None:
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_asset_edits_at")
        for _ in range(2):
            await initialize_catalog(connection, 93)
    found = await temp_db.fetch_all(
        "SELECT sql FROM sqlite_master WHERE name = 'ix_asset_edits_at'"
    )
    assert [str(row["sql"]) for row in found] == [INDEX_EDITED_AT.replace(" IF NOT EXISTS", "")]
