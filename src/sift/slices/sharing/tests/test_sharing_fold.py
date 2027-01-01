# SPDX-License-Identifier: AGPL-3.0-or-later
"""A share too large to count while its press waits: the press answers with the files visible,
and its counts follow, folded after it; a fold that fails leaves them for the boot."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    visibility,
    visibility_settled,
    visibility_sums,
)
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.sharing import SharingService
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built
) -> AsyncIterator[tuple[FixtureLibrary, Database, SharingService]]:
    lib = await built_library(6_000, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    service = SharingService(database, Repository(database, ContentStore(database, settings)))
    try:
        yield lib, database, service
    finally:
        await _folded(service)
        await database.close()


async def _folded(service: SharingService) -> None:
    """The fold under way, if one is, finished."""
    if service._folding is not None:
        await service._folding


async def _owed(database: Database) -> int:
    row = await database.fetch_one("SELECT COUNT(*) AS n FROM visibility_owed")
    assert row is not None
    return int(row["n"])


async def _unseen_root(database: Database, guest: str) -> str:
    row = await database.fetch_one(
        "SELECT l.root_id, COUNT(DISTINCT l.asset_id) AS n FROM asset_locations l"
        " WHERE NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = ?"
        " AND v.asset_id = l.asset_id) GROUP BY l.root_id ORDER BY n DESC LIMIT 1",
        (guest,),
    )
    assert row is not None
    return str(row["root_id"])


async def test_a_large_share_answers_and_its_counts_follow(
    library: tuple[FixtureLibrary, Database, SharingService],
) -> None:
    lib, database, service = library
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    guest = lib.guests[-1]
    root = await _unseen_root(database, guest)
    await _folded(service)
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    await _folded(service)
    assert await _owed(database) == 0
    async with database.write() as connection:
        assert await visibility.differences(connection) == []
    # Taken back: the same, the other way.
    await service.revoke(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    await _folded(service)
    assert await _owed(database) == 0


async def test_a_fold_that_fails_leaves_the_counts_owed(
    library: tuple[FixtureLibrary, Database, SharingService], monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, service = library

    async def refused(*_args: object) -> object:
        raise RuntimeError("the disk went away")

    # Both ways a page settles them: how many a batch takes goes by how fast the last one was.
    monkeypatch.setattr(visibility_settled, "fold_owed", refused)
    monkeypatch.setattr(visibility_sums, "write_batch", refused)
    root = await _unseen_root(database, lib.guests[-1])
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    await service.share(admin, ObjectType.ROOT, root, lib.guests[-1], Effect.SHARE)
    await _folded(service)
    assert await _owed(database) > 0


async def test_a_fold_asked_while_one_runs_goes_round_again_rather_than_twice(
    library: tuple[FixtureLibrary, Database, SharingService],
) -> None:
    """A fold page runs inside a write, so a second ask cannot start a second task: it marks
    the one running to go round again."""
    lib, database, service = library
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    guest = lib.guests[-1]
    root = await _unseen_root(database, guest)
    await _folded(service)
    # A fold already under way, standing in for one on its page: held until the share has asked.
    held = asyncio.Event()

    async def until_released() -> None:
        await held.wait()

    running = asyncio.get_running_loop().create_task(until_released())
    service._folding = running
    service._fold_asked = False
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    assert service._folding is running, "the fold already running is asked to go round again"
    assert service._fold_asked
    held.set()
    await running
    await service._fold()
    assert await _owed(database) == 0
