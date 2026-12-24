# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's place while files are owed to the kept totals, or while a total moves under the count: a
place counted from the far end of a wall takes the total only where it is the wall's own, so it is
the ranked place at every page of a share, and a page opened at it is served."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import (
    AssetFilter,
    Repository,
    Role,
    Viewer,
    Where,
    visibility_deferred,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.access.repository import read_file_positions
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixture_library import FixtureLibrary, fixture_library

#: More than a press decides in its write.
_FILES = visibility_deferred.DEFER_FROM + 600
_SORTS = ("newest", "name_az", "largest")
_OWED = "SELECT 1 FROM visibility_owed WHERE owed = 1"
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, 'share', 0)"
)

Library = tuple[Database, Repository, Viewer, Viewer]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> FixtureLibrary:
    """Built once: each test opens a copy of it."""
    path = tmp_path_factory.mktemp("built") / "library.sqlite3"
    return asyncio.run(fixture_library(6_000, 7, path))


@pytest.fixture
async def library(
    built: FixtureLibrary, tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    """A library, its admin, and a guest shown none of it."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = replace(built, path=tmp_path / "library.sqlite3")
    shutil.copy(built.path, lib.path)
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    guest = new_id()
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'new-guest', 'x', 'guest', 0)",
        (guest,),
    )
    access = Repository(database, ContentStore(database, settings))
    try:
        yield database, access, Viewer(lib.admin, Role.ADMIN), Viewer(guest, Role.GUEST)
    finally:
        await database.close()


async def _ranked(access: Repository, viewer: Viewer, asset_id: str, **asked: Any) -> int | None:
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(read_file_positions, "SEEKABLE_SORTS", frozenset())
        return await access.position_of(viewer, asset_id, **asked)


async def _same_places(database: Database, access: Repository, viewer: Viewer) -> int:
    """Files along the viewer's wall, each at its ranked place in every order, and its page."""
    rows = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? ORDER BY asset_id", (viewer.id,)
    )
    ids = [str(row["asset_id"]) for row in rows]
    for asset_id in {ids[len(ids) * n // 5] for n in range(5)} | {ids[-1]} if ids else ():
        for sort in _SORTS:
            at = await access.position_of(viewer, asset_id, sort=sort)
            assert at is not None
            assert at == await _ranked(access, viewer, asset_id, sort=sort), (sort, len(ids))
            page = await access.visible_assets(viewer, limit=1, offset=at, sort=sort)
            assert [one.asset.id for one in page.items] == [asset_id], (sort, len(ids))
    return len(ids)


async def test_every_page_of_a_share_serves_a_guest_their_places(library: Library) -> None:
    database, access, _admin, guest = library
    tag = new_id()
    files = [
        str(row["id"])
        for row in await database.fetch_all("SELECT id FROM assets ORDER BY id LIMIT ?", (_FILES,))
    ]
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'many', 'many', 0)",
            (tag,),
        )
        await connection.executemany(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", [(f, tag) for f in files]
        )
    while await visibility_refill.next_page(database):
        pass
    async with database.write() as connection:
        await connection.execute(visibility_deferred.MAY_DEFER)
        await connection.execute(_GRANT, (new_id(), "tag", tag, guest.id))
        await connection.execute(visibility_deferred.NO_DEFER)
    low = 0
    while await visibility_refill.next_page(database):
        low += await database.fetch_one(_OWED) is not None
        await _same_places(database, access, guest)
    assert low > 4
    assert await _same_places(database, access, guest) == _FILES


async def test_an_admins_place_while_a_large_import_is_owed(library: Library) -> None:
    database, access, admin, _guest = library
    root = await database.fetch_one("SELECT id FROM library_roots LIMIT 1")
    assert root is not None
    files = [new_id() for _ in range(visibility_settled.OWED_FROM)]
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, size_bytes, filename_sort, added_at)"
            " VALUES (?, ?, 'image', 1, ?, 0)",
            [(one, "digest-" + one, one) for one in files],
        )
        await connection.executemany(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 0, 0)",
            [(new_id(), one, root["id"], one, one) for one in files],
        )
    assert await database.fetch_one(_OWED) is not None
    await _same_places(database, access, admin)


@pytest.fixture
def after_total(monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable[[], Awaitable[None]]], None]:
    """Runs a write once, after the next place has read its total and before it counts."""

    def arrange(write: Callable[[], Awaitable[None]]) -> None:
        real, left = Repository._page_total, [write]

        async def total(self: Repository, *args: Any, **asked: Any) -> tuple[int, int]:
            found = await real(self, *args, **asked)
            if left:
                await left.pop()()
            return found

        monkeypatch.setattr(Repository, "_page_total", total)

    return arrange


async def test_a_total_that_moves_under_the_count_is_not_counted_from(
    library: Library, after_total: Callable[[Callable[[], Awaitable[None]]], None]
) -> None:
    database, access, _admin, guest = library
    rows = await database.fetch_all("SELECT id FROM assets ORDER BY added_at DESC, id DESC")
    ids = [str(row["id"]) for row in rows]
    first, later = ids[10:19], ids[30:34]

    async def share(files: list[str]) -> None:
        async with database.write() as connection:
            await connection.executemany(
                _GRANT, [(new_id(), "item", one, guest.id) for one in files]
            )

    await share(first)

    async def write() -> None:
        await share(later)
        assert await database.fetch_one(_OWED) is None

    after_total(write)
    # Near the end, so it is counted from there; the files come after it.
    assert await access.position_of(guest, first[-2], sort="newest") == len(first) - 2


async def test_a_place_before_the_first_row_is_counted_again(
    library: Library, after_total: Callable[[Callable[[], Awaitable[None]]], None]
) -> None:
    """A filter's own total moves with no kept total moved."""
    database, access, admin, _guest = library
    rows = await database.fetch_all("SELECT id FROM assets ORDER BY added_at DESC, id DESC")
    ids = [str(row["id"]) for row in rows]
    # The last files of the library, so the place is counted from the end.
    kept, more = ids[-40:-37], ids[-37:]
    tag = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'few', 'few', 0)",
            (tag,),
        )
        await connection.executemany(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", [(f, tag) for f in kept]
        )

    async def write() -> None:
        async with database.write() as connection:
            await connection.executemany(
                "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                [(f, tag) for f in more],
            )

    after_total(write)
    asked = AssetFilter(where=Where("tags", (tag,)))
    at = await access.position_of(admin, kept[-1], sort="newest", asset_filter=asked)
    assert at == len(kept) - 1
