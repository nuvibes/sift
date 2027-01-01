# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large share's pages go before the jobs' writes: the guest's files fill while jobs write."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel import foreground
from sift.kernel.access import visibility_deferred, visibility_refill
from sift.kernel.db import Database
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary

Library = tuple[FixtureLibrary, Database]

FILES = 12_000
JOBS = 8
HOLD = 0.02

_LARGEST_ROOT = (
    "SELECT root_id AS id FROM asset_locations GROUP BY root_id"
    " ORDER BY COUNT(DISTINCT asset_id) DESC LIMIT 1"
)
_UNSHARE = "DELETE FROM acl_grants WHERE subject_user_id = ?"
_SHARE = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES ('g-ahead', 'root', ?, ?, 'share', 0)"
)
_SHOWN = "SELECT COUNT(*) AS files FROM viewer_assets WHERE user_id = ?"


@pytest.fixture
async def library(tmp_path: Path, built_library: Built) -> AsyncIterator[Library]:
    lib = await built_library(FILES, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=2)
    await database.connect()
    try:
        await database.initialize_schema()
        await visibility_refill.remember(database)
        yield lib, database
    finally:
        await database.close()


async def _settled(database: Database) -> None:
    running = visibility_refill._RUNNING.get(database)
    if running is not None:
        await running


async def _jobs_write(database: Database, until: asyncio.Event) -> None:
    while not until.is_set():
        async with database.write():
            await asyncio.sleep(HOLD)


async def _shown(database: Database, guest: str) -> int:
    row = await database.fetch_one(_SHOWN, (guest,))
    assert row is not None
    return int(row["files"])


async def _share_and_time(
    lib: FixtureLibrary, database: Database, *, expect: int = 0
) -> tuple[int, float]:
    """A guest with nothing is shared the largest library folder while jobs write without a
    pause: how many files it gave them, and the seconds until `expect` of them were theirs."""
    guest = lib.guests[0]
    async with database.write() as connection:
        await connection.execute(_UNSHARE, (guest,))
    await _settled(database)
    while await visibility_refill.next_page(database):
        pass
    before = await _shown(database, guest)
    root = await database.fetch_one(_LARGEST_ROOT)
    assert root is not None
    done = asyncio.Event()
    jobs = [asyncio.create_task(_jobs_write(database, done)) for _ in range(JOBS)]
    await asyncio.sleep(HOLD)
    foreground.request_began()
    try:
        pressed = time.perf_counter()
        async with database.write() as connection:
            await connection.execute(visibility_deferred.MAY_DEFER)
            await connection.execute(_SHARE, (str(root["id"]), guest))
            await connection.execute(visibility_deferred.NO_DEFER)
    finally:
        foreground.request_ended()
    while expect and await _shown(database, guest) - before < expect:  # noqa: ASYNC110
        await asyncio.sleep(HOLD / 2)
    took = time.perf_counter() - pressed
    # The counts fold behind the files: without the jobs, so the test does not wait them out.
    done.set()
    await asyncio.gather(*jobs)
    await _settled(database)
    return await _shown(database, guest) - before, took


async def test_pages_a_press_left_run_as_its_work_and_a_jobs_do_not(library: Library) -> None:
    lib, database = library
    said: list[bool] = []
    real = visibility_refill.next_page

    async def watched(database: Database, paced: visibility_refill.Paced | None = None) -> bool:
        task = asyncio.current_task()
        if task is not None and task.get_name() == visibility_refill.PAGES_TASK:
            said.append(foreground.serving())
        return await real(database, paced)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(visibility_refill, "next_page", watched)
        given, _ = await _share_and_time(lib, database)
        assert given >= visibility_deferred.DEFER_FROM
        pressed = list(said)
        said.clear()
        # The same guest loses the folder in a write no request made.
        async with database.write() as connection:
            await connection.execute(_UNSHARE, (lib.guests[0],))
        await _settled(database)

    # The guest is first cleared by a write no request made, then shared the folder by one.
    assert True in pressed and all(pressed[pressed.index(True) :])
    assert said and not any(said)


async def test_a_share_fills_while_jobs_write_without_waiting_out_their_line(
    library: Library,
) -> None:
    lib, database = library
    given, _ = await _share_and_time(lib, database)
    assert given >= visibility_deferred.DEFER_FROM
    _, took = await _share_and_time(lib, database, expect=given)

    with pytest.MonkeyPatch.context() as patched:
        # As it was: a page waits behind every job write asked before it.
        patched.setattr(foreground, "for_a_person", _nothing)
        _, took_in_line = await _share_and_time(lib, database, expect=given)

    # Each page behind eight job writes of 20 ms waits at least 160 ms: ahead it waits out one.
    assert took < took_in_line / 2


class _nothing:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *failure: object) -> None:
        return None
