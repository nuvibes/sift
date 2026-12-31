# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page's walk is chosen from how many files the viewer sees; while their kept counts refill
(`visibility_refill`) those read low, so the walk is chosen as for a viewer who sees everything."""

from __future__ import annotations

from typing import cast

import pytest

from sift.kernel.access import Repository, visibility_refill
from sift.kernel.access.repository.assets import DRIVE_CONCEALED, DRIVE_LIBRARY, DRIVE_VERDICT
from sift.kernel.access.repository.read_file_counts import (
    _ONLY_SHARED,
    _VIEWER_STATS,
    _Asked,
    _sorted_drive_of,
)
from sift.kernel.access.repository.read_files import _drive_of
from sift.kernel.db import Database, Row
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.unit

_FILES = 400

_ADD_USER = (
    "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, 'x', ?, 0)"
)
_ADD_FILE = "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)"
_KEEP_STATS = (
    "INSERT OR REPLACE INTO viewer_stats"
    " (user_id, permitted, concealed, permitted_bytes, concealed_bytes) VALUES (?, ?, ?, 0, 0)"
)


@pytest.fixture
async def db(temp_db: Database, monkeypatch: pytest.MonkeyPatch) -> Database:
    # The refill row stays owed: no page runs behind the test to clear it.
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute(_ADD_USER, ("u", "someone", "admin"))
        await connection.executemany(
            _ADD_FILE, [(f"f{n:04d}", f"digest-{n}") for n in range(_FILES)]
        )
        await connection.execute(_KEEP_STATS, ("u", _FILES, _FILES))
    return temp_db


async def _drives(db: Database) -> tuple[str, str, str]:
    stats = await db.fetch_one(_VIEWER_STATS, ("u",))
    return _drive_of(stats), _drive_of(stats, hidden=True), _sorted_drive_of(stats)


async def test_a_viewer_who_sees_everything_walks_the_library(db: Database) -> None:
    assert await _drives(db) == (DRIVE_LIBRARY, DRIVE_LIBRARY, DRIVE_LIBRARY)


async def test_a_viewer_who_sees_a_few_walks_their_verdicts(db: Database) -> None:
    await db.execute(_KEEP_STATS, ("u", 3, 3))
    assert await _drives(db) == (DRIVE_VERDICT, DRIVE_CONCEALED, DRIVE_VERDICT)


async def test_a_total_that_reads_low_while_it_refills_walks_the_library(db: Database) -> None:
    await db.execute("INSERT INTO visibility_refill (user_id, after) VALUES ('u', '')")
    await db.execute(_KEEP_STATS, ("u", 3, 3))
    assert await _drives(db) == (DRIVE_LIBRARY, DRIVE_LIBRARY, DRIVE_LIBRARY)

    # Before the refill has written their total again, they still have a row, of nothing.
    await db.execute("DELETE FROM viewer_stats WHERE user_id = 'u'")
    stats = await db.fetch_one(_VIEWER_STATS, ("u",))
    assert stats is not None
    assert (stats["permitted"], stats["concealed"], stats["refilling"]) == (0, 0, 1)
    assert await _drives(db) == (DRIVE_LIBRARY, DRIVE_LIBRARY, DRIVE_LIBRARY)


async def test_a_viewer_with_no_counts_and_no_refill_has_no_row(db: Database) -> None:
    await db.execute("DELETE FROM viewer_stats WHERE user_id = 'u'")
    assert await db.fetch_one(_VIEWER_STATS, ("u",)) is None


async def test_a_wall_of_shared_files_is_counted_the_long_way_while_the_kept_total_refills(
    access: Repository, actors: Actors
) -> None:
    """The kept total only stands while it is whole: read off while a refill is under way, it would
    be short, so the count falls back to asking the files themselves."""
    refilling = cast("Row", {"refilling": True})
    asked = _Asked(
        sort="added",
        tag_id=None,
        collection_id=None,
        photo_set_id=None,
        hidden_only=False,
        pinned_first=False,
        seed=None,
    )

    assert (
        await access._shared_total(actors.admin, refilling, _ONLY_SHARED, asked, reveal=0) is None
    )
