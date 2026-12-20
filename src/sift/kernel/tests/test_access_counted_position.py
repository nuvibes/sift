# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's place in an order the page continues from a row, counted rather than ranked: the same
place the window over every visible file gives, for every viewer, filter and order."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.access.repository import read_file_positions, read_files
from sift.kernel.access.repository.asset_positions import (
    EDITED_LIBRARY_BEFORE,
    LIBRARY_FILES,
    edited_before_query,
    library_before_query,
    position_counts,
)
from sift.kernel.access.repository.assets import KEYED_FIRST, ORDER_INDEXES, SEEKABLE_SORTS
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _file, _Heard, _steps, _ways, library
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

_SKEW = (
    ("viewer_assets", "viewer_assets", "1000000 1000000 1"),
    ("assets", "ix_assets_added_id", "1000000 10 1"),
    ("assets", "sqlite_autoindex_assets_1", "1000000 1"),
    ("asset_edits", "ix_asset_edits_at", "680000 20"),
    ("asset_edits", "asset_edits", "680000 1"),
    ("users", "sqlite_autoindex_users_1", "1 1"),
    ("users", "sqlite_autoindex_users_2", "1 1"),
)

_FILTERS = (AssetFilter(), AssetFilter(where=Where("media_type", ("image",))))


async def _keyed(temp_db: Database, files: list[str]) -> None:
    """Ties and empty values on every order's key."""
    for index, asset_id in enumerate(files):
        await temp_db.execute(
            "UPDATE assets SET added_at = ?, duration_ms = ?, size_bytes = ?, filename_sort = ?"
            " WHERE id = ?",
            (
                index % 4,
                None if index % 3 == 0 else (index % 5) * 1000,
                None if index % 4 == 1 else 7 + index % 2,
                None if index % 5 == 2 else f"name {index % 6}",
                asset_id,
            ),
        )


async def _marked(temp_db: Database, files: list[str], viewer: str) -> None:
    """Each keyed sort's key on some files, with ties, noughts and empty values: ratings, hearts,
    views, view counts, O counts, a heart's history and edits."""
    for index, asset_id in enumerate(files[:11]):
        await temp_db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, rating, favorite, last_viewed_at,"
            " view_count, o_count, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0)"
            " ON CONFLICT (asset_id, user_id) DO UPDATE SET rating = excluded.rating,"
            " favorite = excluded.favorite, last_viewed_at = excluded.last_viewed_at,"
            " view_count = excluded.view_count, o_count = excluded.o_count",
            (
                asset_id,
                viewer,
                None if index % 3 == 0 else 1 + index % 2,
                index % 2,
                None if index % 4 == 0 else 100 + index % 3,
                index % 3,
                index % 2 * (1 + index % 3),
            ),
        )
    for index, asset_id in enumerate(files[2:9]):
        await temp_db.execute(
            "INSERT INTO opinions (id, user_id, subject_kind, subject_id, kind, before, after, at)"
            " VALUES (?, ?, 'asset', ?, 'favorite', 0, ?, 0)",
            (f"o{index % 3}{index:02d}{viewer}", viewer, asset_id, 1 if index % 4 else 0),
        )
    for index, asset_id in enumerate(files[5:12]):
        await temp_db.execute(
            "INSERT OR REPLACE INTO asset_edits (asset_id, edited_at) VALUES (?, ?)",
            (asset_id, index % 3),
        )


async def test_a_counted_place_is_the_ranked_place(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = await library(temp_db, access, world, actors)
    await _keyed(temp_db, files)
    await _marked(temp_db, files, actors.admin.id)
    await _marked(temp_db, files[3:], actors.guest.id)
    every = [str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM assets")]

    async def ranked(**asked: Any) -> int | None:
        with monkeypatch.context() as patched:
            patched.setattr(read_file_positions, "SEEKABLE_SORTS", frozenset())
            patched.setattr(read_file_positions, "_KEYED_COUNTED", frozenset())
            patched.setattr(read_file_positions, "_KEYED_IN_MEMORY", frozenset())
            return await access.position_of(**asked)

    for sort in sorted(SEEKABLE_SORTS | set(KEYED_FIRST)):
        for viewer in _ways(actors):
            for asset_filter in _FILTERS:
                for hidden_only in (False, True):
                    for asset_id in every:
                        asked: dict[str, Any] = {
                            "viewer": viewer,
                            "asset_id": asset_id,
                            "sort": sort,
                            "seed": 5,
                            "asset_filter": asset_filter,
                            "hidden_only": hidden_only,
                        }
                        assert await access.position_of(**asked) == await ranked(**asked), (
                            sort,
                            viewer.role,
                            viewer.concealment,
                            hidden_only,
                            asset_id,
                        )


async def test_a_counted_place_reads_no_window(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """The statements carry no ranking, and the rows after the file are read on the order's own
    index: fewer steps for a file near the end, however large the library before it."""
    files = await library(temp_db, access, world, actors)
    await _keyed(temp_db, files)
    member, after, before = position_counts("newest", "1")
    assert "ROW_NUMBER" not in member + after + before
    # A real library's statistics: one viewer's verdicts are every file, so the planner would walk
    # them first and every file with them.
    await temp_db.execute("ANALYZE")
    for table, index, stat in _SKEW:
        await temp_db.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
        await temp_db.execute("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", (table, index, stat))
    connection = sqlite3.connect(temp_db.path)
    try:
        connection.execute("ANALYZE sqlite_schema")
        for order, walked in (("newest", "ix_assets_added_id"), ("id_desc", "sqlite_autoindex")):
            for side in position_counts(order, "1")[1:]:
                plan = " | ".join(
                    str(row[3])
                    for row in connection.execute(
                        "EXPLAIN QUERY PLAN " + side,  # nosemgrep: sift-no-string-built-sql
                        {name: None for name in _names(side)}
                        | {"viewer": actors.admin.id, "after_key": 0, "after_id": files[0]},
                    )
                )
                assert walked in plan or "USING PRIMARY KEY" in plan, plan
                assert "TEMP B-TREE" not in plan and "SCAN v" not in plan, plan
                # The order's side is fixed, not left to the planner: a real library's histograms
                # have it walk the verdicts first, every file of them, where these rows do not.
                assert "CROSS JOIN viewer_assets v" in side, side
        # Which side is shorter is read off the order's index alone, and the Edited sort's edited
        # files off their moments' index: neither walks the library in another order.
        for order in [*sorted(SEEKABLE_SORTS - {"random"}), "id_desc", "id_asc"]:
            raw = library_before_query(order)
            plan = _plan(connection, raw, {"after_key": 0, "after_id": files[0], "cap": 9})
            assert "TEMP B-TREE" not in plan and ("INDEX" in plan or "PRIMARY KEY" in plan), plan
        with pytest.raises(ValueError, match="random"):
            library_before_query("random")
        edited = edited_before_query("1")
        plan = _plan(
            connection,
            edited,
            {name: None for name in _names(edited)}
            | {"viewer": actors.admin.id, "edited_key": 0, "after_key": 0, "after_id": files[0]},
        )
        assert "ix_asset_edits_at" in plan, plan
        assert not any(step.startswith("SCAN a ") for step in plan.split(" | ")), plan
    finally:
        connection.close()
    assert "CROSS JOIN viewer_assets v" not in position_counts("random", "1")[1]


async def test_a_place_on_a_wall_of_every_file_reads_no_verdict_per_file(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A viewer with a verdict on every file, two of them in the vault: each place on the whole
    library is the ranked place, counted off the order's index and the vault's own rows, never the
    counts that probe a verdict per file."""
    files = await library(temp_db, access, world, actors)
    await _keyed(temp_db, files)
    await _marked(temp_db, files, actors.admin.id)
    await temp_db.execute(
        "DELETE FROM assets WHERE id NOT IN (SELECT asset_id FROM viewer_assets WHERE user_id = ?)",
        (actors.admin.id,),
    )
    every = [str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM assets")]
    held = await temp_db.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND concealed = 1", (actors.admin.id,)
    )
    assert held, "the vault holds files"

    async def ranked(**asked: Any) -> int | None:
        with monkeypatch.context() as patched:
            patched.setattr(read_file_positions, "SEEKABLE_SORTS", frozenset())
            patched.setattr(read_file_positions, "_KEYED_COUNTED", frozenset())
            patched.setattr(read_file_positions, "_KEYED_IN_MEMORY", frozenset())
            return await access.position_of(**asked)

    probed = [side for order in ORDER_INDEXES for side in position_counts(order, "1")[1:]]
    for viewer in _ways(actors)[:3]:
        for sort in sorted(SEEKABLE_SORTS - {"random"}) + sorted(KEYED_FIRST):
            heard = _Heard(temp_db.path)
            try:
                reads = read_files.FileReads(cast(Any, heard), cast(Any, None))
                for asset_id in every:
                    got = await reads.position_of(viewer, asset_id, sort=sort)
                    want = await ranked(viewer=viewer, asset_id=asset_id, sort=sort)
                    assert got == want, (sort, viewer.show_hidden, viewer.concealment, asset_id)
            finally:
                heard.connection.close()
            if sort in ORDER_INDEXES:
                assert LIBRARY_FILES in heard.sent, sort
                assert not [sql for sql in heard.sent if sql in probed], sort
            if sort == "edited":
                assert EDITED_LIBRARY_BEFORE in heard.sent


def _plan(connection: sqlite3.Connection, statement: str, params: dict[str, object]) -> str:
    # nosemgrep: sift-no-string-built-sql
    rows = connection.execute("EXPLAIN QUERY PLAN " + statement, params)
    return " | ".join(str(row[3]) for row in rows)


def _names(statement: str) -> set[str]:
    import re

    return set(re.findall(r":([a-z_][a-z0-9_]*)", statement))


async def test_the_rows_counted_after_a_file_do_not_grow_with_the_files_before_it(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    files = await library(temp_db, access, world, actors)
    await temp_db.execute("UPDATE assets SET added_at = 1000")
    last = sorted(files)[0]
    _, after, _ = position_counts("newest", "1")
    params: dict[str, object] = {name: None for name in _names(after)} | {
        "viewer": actors.admin.id,
        "reveal": 1,
        "hidden_only": 0,
        "after_key": 1000,
        "after_id": last,
        "cap": -1,
    }
    before = _steps(temp_db.path, after, params)
    for index in range(60):
        await temp_db.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'image', ?)",
            (f"zz{index:04d}", f"digest-zz{index}", 5000 + index),
        )
    assert _steps(temp_db.path, after, params) - before <= 2


async def test_a_place_near_the_top_costs_the_same_however_many_files_follow(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Counted from the nearer end: a file at the top of a wall reads as many rows at two sizes of
    the files after it, for a seekable sort and for one led by the viewer's own key."""
    files = await library(temp_db, access, world, actors)
    await temp_db.execute("UPDATE assets SET added_at = 1000")
    top = await _file(temp_db, "image", (world.root_two, None, "top.jpg"))
    await temp_db.execute("UPDATE assets SET added_at = 9000 WHERE id = ?", (top,))
    await temp_db.execute(
        "INSERT OR REPLACE INTO asset_edits (asset_id, edited_at) VALUES (?, 9999999999)", (top,)
    )
    steps: list[int] = []
    for _size in range(2):
        for _index in range(80):
            await _file(temp_db, "image", (world.root_two, None, f"f{new_id()}.jpg"))
        counted = 0

        def step() -> int:
            nonlocal counted
            counted += 1
            return 0

        heard = _Heard(temp_db.path)
        heard.connection.set_progress_handler(step, 1)
        try:
            reads = read_files.FileReads(cast(Any, heard), cast(Any, None))
            for sort in ("newest", "rating", "edited"):
                assert await reads.position_of(actors.admin, top, sort=sort) == 0
        finally:
            heard.connection.close()
        steps.append(counted)
    assert files and steps[0] == steps[1], steps


def test_every_order_counted_off_the_library_is_walked_on_an_index() -> None:
    """A place is counted off the library's own index for every seekable order and every keyed
    sort's rest: an order with no such walk is refused rather than counted some slower way."""
    for order in {*SEEKABLE_SORTS - {"random"}, *(rest for _, rest in KEYED_FIRST.values())}:
        assert library_before_query(order) and library_before_query(order, before=False), order


def test_no_row_numbers_are_no_rows() -> None:
    """A vault the kept count says holds files and whose rows are gone reads as none held."""
    for row in (None, {"row_numbers": None}, {"row_numbers": ""}):
        assert read_file_positions._row_numbers(cast(Any, row)).size == 0
    assert read_file_positions._row_numbers(cast(Any, {"row_numbers": "3,1"})).tolist() == [3, 1]
