# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files an admin's Hidden holds and those with no row of theirs, found without walking the library:
the same ones as a walk of every file in every state the rows go through, and as cheap at four times
the library."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest

from sift.kernel.access import Role, Viewer, history_feed, visibility_refill
from sift.kernel.access.history_held import _HIDDEN_ASSETS, _file_held, files_to_walk
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.fixtures import hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

# What a page holds back of the files on record: found from what is kept, or asked of each file.
_FOUND = splice(
    "WITH {{HIDDEN_ASSETS}} SELECT a.id AS id FROM hidden_assets h JOIN assets a ON a.id = h.id",
    HIDDEN_ASSETS=_HIDDEN_ASSETS,
)
_ASKED = splice("SELECT one.id AS id FROM assets one WHERE {{HELD}}", HELD=_file_held("one.id"))
# A file with no row is held, but for one with no place left that was not hidden.
_WALKED = """
SELECT a.id AS id, r.asset_id IS NULL AS missing
  FROM assets a LEFT JOIN viewer_assets r ON r.user_id = :viewer AND r.asset_id = a.id
 WHERE r.concealed = 1
    OR (r.asset_id IS NULL
        AND (NOT EXISTS (SELECT 1 FROM placeless_assets p WHERE p.asset_id = a.id)
             OR EXISTS (SELECT 1 FROM asset_user_state s
                         WHERE s.asset_id = a.id AND s.user_id = :viewer AND s.hidden = 1)))
"""
_FILED = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id, after)"
    " VALUES (?, 'root', ?, '')"
)

Library = tuple[FixtureLibrary, Database]


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    """More files than a new admin is decided for in their press; the pages run here."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(4_500, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield lib, database
    finally:
        await database.close()


async def _same(database: Database, viewer: str) -> bool:
    """Whether any file held is without a row, the page's answer held to a walk of every file: asked
    of each while a filing of theirs is under way, and found from what is kept at any other time."""
    values = {"viewer": viewer, "reveal": 0, "admin": 1}
    rows = await database.fetch_all(_WALKED, {"viewer": viewer})
    walked = {str(row["id"]) for row in rows}
    assert {str(row["id"]) for row in await database.fetch_all(_ASKED, values)} == walked
    filing = await files_to_walk(database, values) is None
    assert filing is await _filing(database, viewer)
    if not filing:
        assert {str(row["id"]) for row in await database.fetch_all(_FOUND, values)} == walked
    return any(row["missing"] for row in rows)


async def _filing(database: Database, user: str) -> bool:
    row = await database.fetch_one(
        "SELECT 1 AS n FROM visibility_filing WHERE user_id = ?", (user,)
    )
    return row is not None


async def _file(database: Database, lib: FixtureLibrary, *, placed: bool) -> str:
    asset_id = new_id()
    await database.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        (asset_id, f"digest-{asset_id}"),
    )
    if placed:
        await database.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'present', 0, 0)",
            (new_id(), asset_id, lib.root, f"{asset_id}.mp4", f"{asset_id}.mp4"),
        )
    return asset_id


async def test_the_kept_answer_is_the_counted_one_in_every_state(library: Library) -> None:
    lib, database = library
    assert not await _same(database, lib.admin)

    # A file added with its place is decided in its write; one added without is placeless.
    await _file(database, lib, placed=True)
    assert not await _same(database, lib.admin)
    placeless = await _file(database, lib, placed=False)
    assert not await _same(database, lib.admin)
    await hide(database, "asset", placeless, lib.admin)
    assert await _same(database, lib.admin)
    await database.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, 'a.mp4', 'a.mp4', 'present', 0, 0)",
        (new_id(), placeless, lib.root),
    )
    assert not await _same(database, lib.admin)
    # A file whose last place goes.
    await database.execute("DELETE FROM asset_locations WHERE asset_id = ?", (placeless,))
    assert await _same(database, lib.admin)
    await database.execute("DELETE FROM assets WHERE id = ?", (placeless,))
    assert not await _same(database, lib.admin)

    # A new admin is filed after their press: missing rows until the last page, part way too.
    admin = new_id()
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'fixture-admin-two', 'x', 'admin', 0)",
        (admin,),
    )
    assert await _filing(database, admin)
    assert await _same(database, admin)
    assert await visibility_refill.next_page(database)
    assert await _filing(database, admin)
    assert await _same(database, admin)
    # Stopped part way and opened again.
    await database.close()
    await database.connect()
    assert await _same(database, admin)
    while await visibility_refill.next_page(database):
        await _same(database, admin)
    assert not await _filing(database, admin)
    assert not await _same(database, admin)

    # A hide and a show keep the admin's rows, whatever they leave owed.
    await hide(database, "root", lib.root, lib.admin)
    assert not await _same(database, lib.admin)
    while await visibility_refill.next_page(database):
        await _same(database, lib.admin)
    await hide(database, "root", lib.root, lib.admin, hidden=False)
    assert not await _same(database, lib.admin)
    while await visibility_refill.next_page(database):
        await _same(database, lib.admin)
    assert not await _same(database, lib.admin)

    # A filing of theirs with every row already there.
    await database.execute(_FILED, (lib.admin, lib.root))
    assert await _filing(database, lib.admin)
    assert not await _same(database, lib.admin)
    while await visibility_refill.next_page(database):
        await _same(database, lib.admin)
    assert not await _same(database, lib.admin)


async def _steps(lib: FixtureLibrary, *, filing: bool) -> int:
    """What a page of a History with no acts steps through: with one file having no place, and with
    a filing of the admin's whose files all have their row."""
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        await _file(database, lib, placed=False)
        await database.execute("DELETE FROM workbench_decisions")
        if filing:
            await database.execute(_FILED, (lib.admin, lib.root))
    finally:
        await database.close()
    stepped = Counted(lib.path)
    try:
        admin = Viewer(id=lib.admin, role=Role.ADMIN)
        await history_feed.presses_recent(cast(Database, stepped), admin)
        return stepped.steps
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("filing", [False, True])
async def test_its_cost_is_not_the_library_s(
    tmp_path: Path, built_library: Built, filing: bool
) -> None:
    small = await built_library(1_000, 7, tmp_path / "small.sqlite3")
    large = await built_library(4_000, 7, tmp_path / "large.sqlite3")
    few, many = await _steps(small, filing=filing), await _steps(large, filing=filing)
    assert many <= few * 1.1, f"{few} steps among 1,000 files, {many} among 4,000"
