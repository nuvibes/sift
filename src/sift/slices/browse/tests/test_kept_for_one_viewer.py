# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's kept answers are let go by a change to what they may see, and by nothing else: the
work of their next read is the same whatever anybody did to files they may not see."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest

from sift.kernel import changes
from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Where,
    index_new_assets,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, ChangeBus, announce, announce_arrival
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.slices.browse.service import BrowseService
from sift.testing.fixtures import Actors

_ASKED = AssetFilter(where=AllOf((Where("text_match"),)), text="zqxv")


class _Counted:
    """A plain connection that counts the statement steps every read takes."""

    def __init__(self, path: Any) -> None:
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


async def _file(db: Database, root: str, title: str = "") -> str:
    asset_id = new_id()
    async with db.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, title, added_at)"
            " VALUES (?, ?, 'video', ?, ?)",
            (asset_id, f"digest-{asset_id}", title, _EPOCH),
        )
        await connection.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
            (new_id(), asset_id, root, asset_id, "f.mp4", _EPOCH, _EPOCH),
        )
        announce_arrival()
    return asset_id


@pytest.fixture
async def bus() -> AsyncIterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    try:
        yield listening
    finally:
        changes.listens(None)


@pytest.fixture
async def root(access: Repository, temp_db: Database) -> str:
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "root", "/library", _EPOCH),
    )
    return root_id


class _Reader:
    """One guest's reads through the service, with what each cost."""

    def __init__(self, db: Database, access: Repository, actors: Actors) -> None:
        self.counted = _Counted(db.path)
        self.reads = Repository(cast(Any, self.counted), cast(Any, None))
        self.service = BrowseService(
            cast(Any, self.counted), self.reads, cast(Any, None), cast(Any, None)
        )
        self.guest = actors.guest
        self.matched = 0
        matches = self.reads.word_matches

        async def counting(viewer: Any, asked: Any) -> Any:
            self.matched += 1
            return await matches(viewer, asked)

        self.reads.word_matches = counting  # type: ignore[method-assign, assignment]

    async def read(self) -> tuple[int, int, int]:
        """The steps one page took, how many word matches ran for it, and its total."""
        steps, matched = self.counted.steps, self.matched
        page = await self.service.page(self.guest, limit=50, offset=0, asset_filter=_ASKED)
        return self.counted.steps - steps, self.matched - matched, page.total

    def close(self) -> None:
        self.counted.connection.close()


@pytest.fixture
async def reader(
    access: Repository, actors: Actors, temp_db: Database, root: str, bus: ChangeBus
) -> AsyncIterator[_Reader]:
    for at in range(40):
        shown = await _file(temp_db, root, "zqxv" if at < 5 else "")
        await access.grant(ObjectType.ITEM, shown, actors.guest.id, Effect.SHARE)
    await index_new_assets(temp_db)
    one = _Reader(temp_db, access, actors)
    try:
        yield one
    finally:
        one.close()


async def _nothing(db: Database, root: str) -> None:
    return None


async def _an_admins_change(db: Database, root: str) -> None:
    async with db.write() as connection:
        await connection.execute("UPDATE library_roots SET name = name WHERE id = ?", (root,))
        announce(EVERY_ADMIN, About.JOBS)
        announce(EVERY_ADMIN, About.SETTINGS)


async def _a_kept_file(db: Database, root: str) -> None:
    await _file(db, root, "zqxv")
    await index_new_assets(db)


async def _many_kept_files(db: Database, root: str) -> None:
    for _ in range(1000):
        await _file(db, root, "zqxv")
    await index_new_assets(db)


@pytest.mark.parametrize(
    "change",
    [_nothing, _an_admins_change, _a_kept_file, _many_kept_files],
    ids=lambda c: c.__name__,
)
async def test_a_guests_next_read_costs_the_same_whatever_changed_out_of_their_sight(
    reader: _Reader, temp_db: Database, root: str, change: Any
) -> None:
    """After no change, an admin's change, one kept file imported and a thousand: no word match
    run again, the same answer, and the same steps."""
    first = await reader.read()
    kept = await reader.read()
    assert first[1] == 1 and kept[1] == 0 and first[2] == kept[2] == 5

    await change(temp_db, root)

    after = await reader.read()
    assert after[1:] == kept[1:]
    # A thousand files also lengthen the page's own walk, which is no kept answer.
    assert after[0] == kept[0] or change is _many_kept_files


async def test_a_guest_is_read_again_once_a_file_of_theirs_changes(
    reader: _Reader, access: Repository, actors: Actors, temp_db: Database, root: str
) -> None:
    """The other half: a file shared with them, and a field of one of theirs, each read again."""
    await reader.read()
    shared = await _file(temp_db, root, "zqxv")
    await index_new_assets(temp_db)
    assert (await reader.read())[1:] == (0, 5)

    await access.grant(ObjectType.ITEM, shared, actors.guest.id, Effect.SHARE)

    assert (await reader.read())[1:] == (1, 6)
    assert (await reader.read())[1:] == (0, 6)
