# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large widening is filed after its press, a page at a time, so a guest sees less than was
granted until the last page and never more; a large narrowing hides in its press and files back
what another grant still shows."""

from __future__ import annotations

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
    visibility_deferred,
    visibility_refill,
)
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.sharing import SharingService
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary

Library = tuple[FixtureLibrary, Database, SharingService, str, str]


@pytest.fixture
async def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Library]:
    """A root one guest sees none of, of more files than a widening decides in its press; the
    pages run here, not behind the press."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(24_000, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    service = SharingService(database, Repository(database, ContentStore(database, settings)))
    guest = lib.guests[-1]
    row = await database.fetch_one(
        "SELECT l.root_id, COUNT(DISTINCT l.asset_id) AS n FROM asset_locations l"
        " WHERE NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = ?"
        " AND v.asset_id = l.asset_id) GROUP BY l.root_id ORDER BY n DESC LIMIT 1",
        (guest,),
    )
    assert row is not None and row["n"] >= visibility_deferred.DEFER_FROM
    try:
        yield lib, database, service, guest, str(row["root_id"])
    finally:
        if service._folding is not None:
            await service._folding
        await database.close()


async def _seen(database: Database, guest: str, root: str) -> int:
    row = await database.fetch_one(
        "SELECT COUNT(DISTINCT v.asset_id) AS n FROM viewer_assets v"
        " JOIN asset_locations l ON l.asset_id = v.asset_id WHERE v.user_id = ? AND l.root_id = ?",
        (guest, root),
    )
    assert row is not None
    return int(row["n"])


async def _rows_wrong(database: Database) -> set[str]:
    """How the stored rows stand against the facts: rows missing, rows extra, or neither."""
    async with database.write() as connection:
        return {what for what, *_ in await visibility.row_differences(connection)}


async def _filing(database: Database) -> int:
    row = await database.fetch_one("SELECT COUNT(*) AS n FROM visibility_filing")
    assert row is not None
    return int(row["n"])


async def _every_page(database: Database) -> None:
    """Every page a press left owed, sized as the press's own loop sizes them."""
    paced = visibility_refill.Paced()
    while await visibility_refill.next_page(database, paced):
        pass


def _stopped_after(pages: int, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The pages loop stopped once `pages` pages are written, as a closing Sift stops it."""
    real = visibility_refill.next_page
    written = [0]

    async def stopping(database: Database, paced: visibility_refill.Paced | None = None) -> bool:
        if written[0] == pages:
            raise RuntimeError("the database closed")
        written[0] += 1
        return await real(database, paced)

    monkeypatch.setattr(visibility_refill, "next_page", stopping)
    return written


def _held_back(service: SharingService, monkeypatch: pytest.MonkeyPatch) -> None:
    """The press answers and nothing follows it, so what a guest reads meanwhile can be asked."""

    async def nothing() -> None:
        return None

    monkeypatch.setattr(service, "_fold_soon", nothing)


async def test_a_guest_reads_only_what_is_filed_until_the_last_page(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, service, guest, root = library
    _held_back(service, monkeypatch)
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    before = await _seen(database, guest, root)
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    assert await _seen(database, guest, root) == before and await _filing(database) == 1
    assert await _rows_wrong(database) == {"missing"}, "less than granted, never more"

    assert await visibility_refill.next_page(database)
    paged = await _seen(database, guest, root)
    assert before < paged <= before + visibility_deferred.FILING_PAGE
    assert await _rows_wrong(database) == {"missing"}
    await _every_page(database)
    assert await _rows_wrong(database) == set() and await _filing(database) == 0
    async with database.write() as connection:
        assert await visibility.differences(connection) == []


async def test_a_selection_files_its_large_things_and_shares_the_rest_in_its_press(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, service, guest, root = library
    monkeypatch.setattr(service._selection, "_fold_soon", lambda: _filing(database))
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    before = await _seen(database, guest, root)
    things = [(ObjectType.ROOT, root), (ObjectType.PERSON, lib.small_person)]
    await service.share_many(admin, things, guest, Effect.SHARE)
    assert await _filing(database) == 1 and await _rows_wrong(database) == {"missing"}
    assert await database.fetch_one("SELECT 1 FROM visibility_may_defer") is None

    await _every_page(database)
    assert await _seen(database, guest, root) > before
    await service.revoke_many(admin, things, guest, Effect.SHARE)
    assert await _rows_wrong(database) <= {"missing"}, "less than granted, never more"
    await _every_page(database)
    assert await _seen(database, guest, root) == before
    async with database.write() as connection:
        assert await visibility.differences(connection) == []


async def test_a_large_narrowing_hides_in_its_press_and_files_the_rest_after_it(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, service, guest, root = library
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    before = await _seen(database, guest, root)
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    assert service._folding is not None
    await service._folding
    assert await _seen(database, guest, root) > before

    # Nothing under the root is read after the press; what another grant shows is filed back.
    _held_back(service, monkeypatch)
    await service.revoke(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    assert await _seen(database, guest, root) == 0 and await _filing(database) == 1
    assert await _rows_wrong(database) <= {"missing"}, "less than granted, never more"
    await _every_page(database)
    assert await _seen(database, guest, root) == before and await _filing(database) == 0
    assert await _rows_wrong(database) == set()

    # A restrict pressed on a root already shown, and one written by hand while a press could
    # defer: each hidden in its press, and nothing comes back.
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    await _every_page(database)
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.RESTRICT)
    assert await _seen(database, guest, root) == 0
    await _every_page(database)
    assert await _seen(database, guest, root) == 0 and await _filing(database) == 0
    assert await _rows_wrong(database) == set()
    await database.execute("DELETE FROM acl_grants WHERE subject_user_id = ?", (guest,))
    await _every_page(database)
    await database.execute(visibility_deferred.MAY_DEFER)
    await database.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " SELECT ?, 'root', ?, ?, 'restrict', 0",
        (new_id(), root, guest),
    )
    await database.execute(visibility_deferred.NO_DEFER)
    assert await _seen(database, guest, root) == 0
    await _every_page(database)
    assert await _rows_wrong(database) == set() and await _filing(database) == 0


async def test_a_stop_part_way_leaves_less_and_the_next_press_takes_up_the_rest(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, service, guest, root = library
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    real = visibility_refill.next_page
    before = await _seen(database, guest, root)
    for effect, press in ((Effect.SHARE, service.share), (Effect.SHARE, service.revoke)):
        written = _stopped_after(2, monkeypatch)
        await press(admin, ObjectType.ROOT, root, guest, effect)
        assert service._folding is not None
        await service._folding
        assert written == [2], "the press's own loop wrote the pages"
        assert await database.fetch_one(visibility_refill.ANY_PAGE) is not None
        assert await _rows_wrong(database) <= {"missing"}, "less than granted, never more"
        monkeypatch.setattr(visibility_refill, "next_page", real)
        await service._fold_soon()
        assert service._folding is not None
        await service._folding
        assert await database.fetch_one(visibility_refill.ANY_PAGE) is None
        async with database.write() as connection:
            assert await visibility.differences(connection) == []
    assert await _seen(database, guest, root) == before


async def test_only_a_press_that_files_defers_and_a_stop_is_filed_by_the_pages_after_the_start(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A grant written by anything else is decided in its own write. One that takes many files
    leaves the guest's counts to the pages all the same: a count above their rows would tell them
    of files they may not see."""
    lib, database, service, guest, root = library
    await database.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'root', ?, ?, 'share', 0)",
        (new_id(), root, guest),
    )
    assert await _rows_wrong(database) == set()
    await _every_page(database)
    await database.execute("DELETE FROM acl_grants WHERE object_id = ?", (root,))
    assert await _rows_wrong(database) == set() and await _filing(database) == 0
    owed = await database.fetch_all("SELECT user_id FROM visibility_owing")
    assert [row["user_id"] for row in owed] == [guest]
    assert await database.fetch_one("SELECT 1 FROM visibility_refill") is None

    # Pressed and stopped before a page: the start leaves nobody deferring, and the filing to its pages.
    _held_back(service, monkeypatch)
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    await database.execute(visibility_deferred.MAY_DEFER)
    assert await _filing(database) == 1
    async with database.write() as connection:
        await visibility.keep_true(connection)
    assert await _filing(database) == 1
    assert await database.fetch_one("SELECT 1 FROM visibility_may_defer") is None
    await _every_page(database)
    assert await _rows_wrong(database) == set() and await _filing(database) == 0


async def test_a_library_at_version_nineteen_gains_the_filing_without_a_rebuild(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE visibility_filing")
        await connection.execute("DROP TABLE visibility_may_defer")
        await visibility.initialize(connection, 19)
        assert await visibility.differences(connection) == []
    assert await _filing(temp_db) == 0
    assert await temp_db.fetch_one("SELECT 1 FROM visibility_may_defer") is None
