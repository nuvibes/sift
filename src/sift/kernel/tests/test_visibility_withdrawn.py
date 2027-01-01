# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large narrowing takes the user's rows of every file it reaches away in its press, so nothing
it hid is read after the press; the files another grant still shows are filed again after it, a
page at a time, and the stored answers end equal to fresh ones."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import (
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
from sift.testing import counts_read
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary

Library = tuple[FixtureLibrary, Database, Repository, str, str]

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)


@pytest.fixture
async def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Library]:
    """A root one guest sees none of, of more files than a narrowing decides in its press."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    repository = Repository(database, ContentStore(database, settings))
    guest = lib.guests[-1]
    row = await database.fetch_one(
        "SELECT l.root_id, COUNT(DISTINCT l.asset_id) AS n FROM asset_locations l"
        " WHERE NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = ?"
        " AND v.asset_id = l.asset_id) GROUP BY l.root_id ORDER BY n DESC LIMIT 1",
        (guest,),
    )
    assert row is not None and row["n"] >= visibility_deferred.DEFER_FROM
    try:
        yield lib, database, repository, guest, str(row["root_id"])
    finally:
        await database.close()


async def _pressed(database: Database, statement: str, values: tuple[object, ...]) -> None:
    """One write as the sharing press makes it: a caller that files what it defers."""
    async with database.write() as connection:
        await connection.execute(visibility_deferred.MAY_DEFER)
        await connection.execute(statement, values)
        await connection.execute(visibility_deferred.NO_DEFER)


async def _paged(database: Database) -> int:
    """Every page a press left owed (filing, refill, fold), as the application runs them after
    it; how many writes that took."""
    writes = 0
    while await visibility_refill.next_page(database):
        writes += 1
    return writes


async def _seen_under(database: Database, guest: str, root: str) -> set[str]:
    rows = await database.fetch_all(
        "SELECT DISTINCT v.asset_id FROM viewer_assets v JOIN asset_locations l"
        " ON l.asset_id = v.asset_id WHERE v.user_id = ? AND l.root_id = ?",
        (guest, root),
    )
    return {str(row["asset_id"]) for row in rows}


async def _wrong(database: Database) -> set[str]:
    async with database.write() as connection:
        return {what for what, *_ in await visibility.differences(connection)}


async def _rows_wrong(database: Database) -> set[str]:
    """Of the stored rows alone: `missing`, `extra`, or neither. No count is read."""
    async with database.write() as connection:
        return {what for what, *_ in await visibility.row_differences(connection)}


async def _listed(repository: Repository, viewer: Viewer) -> set[str]:
    """Every file the guest's browse list pages through."""
    seen: set[str] = set()
    after: str | None = None
    while True:
        page = await repository.visible_assets(viewer, limit=200, after=after)
        seen |= {item.asset.id for item in page.items}
        if len(page.items) < 200:
            return seen
        after = page.items[-1].asset.id


async def _a_folder_under(database: Database, root: str) -> tuple[str, set[str]]:
    row = await database.fetch_one(
        "SELECT folder_id, COUNT(*) AS n FROM asset_locations WHERE root_id = ?"
        " AND folder_id IS NOT NULL GROUP BY folder_id ORDER BY n DESC LIMIT 1",
        (root,),
    )
    assert row is not None
    files = await database.fetch_all(
        "SELECT DISTINCT asset_id FROM asset_locations WHERE folder_id = ?", (row["folder_id"],)
    )
    return str(row["folder_id"]), {str(one["asset_id"]) for one in files}


async def test_a_large_unshare_hides_at_once_and_files_back_what_another_grant_shows(
    library: Library,
) -> None:
    _lib, database, repository, guest, root = library
    viewer = Viewer(id=guest, role=Role.GUEST)
    folder, in_folder = await _a_folder_under(database, root)
    # The folder shared on its own, decided in its write; the root shared through the press.
    await database.execute(_GRANT, (new_id(), "folder", folder, guest, "share"))
    before = await _seen_under(database, guest, root)
    assert before & in_folder, "the folder shows files of its own"
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "root", root, guest, "share"))
    await _paged(database)
    shown = await _seen_under(database, guest, root)
    assert len(shown) >= visibility_deferred.DEFER_FROM and await _wrong(database) == set()

    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    # Immediately, before any page: no file row, no file served, no list holding a file taken back,
    # and every count of the guest's read as their rows are, none dropped.
    assert await counts_read.apart(database, guest) == {}
    assert not await database.fetch_all("SELECT 1 FROM visibility_refill")
    no_file_row = await _seen_under(database, guest, root) == set()
    assert no_file_row
    sample = sorted(shown)[:: max(1, len(shown) // 50)]
    served = [one for one in sample if await repository.get_asset(viewer, one) is not None]
    served += [one for one in sample if await repository.file_record(viewer, one) is not None]
    served += list(await repository.assets_of(viewer, sample))
    no_file_served = served == []
    assert no_file_served
    no_list_holds_one = not await _listed(repository, viewer) & shown
    assert no_list_holds_one
    assert "extra" not in await _rows_wrong(database), "less than granted, never more"

    pages = await _paged(database)
    assert pages >= 2, "filed after the press, a page at a time"
    assert await _seen_under(database, guest, root) == before
    assert await _wrong(database) == set()


async def test_a_large_restrict_hides_at_once_and_ends_exact(library: Library) -> None:
    _lib, database, _repository, guest, root = library
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "root", root, guest, "share"))
    await _paged(database)
    assert len(await _seen_under(database, guest, root)) >= visibility_deferred.DEFER_FROM
    await _pressed(database, _GRANT, (new_id(), "root", root, guest, "restrict"))
    assert await _seen_under(database, guest, root) == set()
    assert "extra" not in await _rows_wrong(database)
    await _paged(database)
    assert await _seen_under(database, guest, root) == set()
    assert await _wrong(database) == set()


async def test_a_narrowing_by_any_other_writer_is_decided_in_its_write(library: Library) -> None:
    _lib, database, _repository, guest, root = library
    before = await _seen_under(database, guest, root)
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "root", root, guest, "share"))
    await _paged(database)
    await database.execute("DELETE FROM acl_grants WHERE id = ?", (grant,))
    assert await database.fetch_one(visibility_deferred.NEXT_FILING) is None
    assert await _seen_under(database, guest, root) == before
    assert not {"missing", "extra"} & await _rows_wrong(database)
    await _paged(database)
    assert await _wrong(database) == set()


async def test_a_library_at_version_twenty_six_is_rewritten_without_a_rebuild(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        await visibility.initialize(connection, 26)
        present = {
            str(row[0])
            for row in await connection.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            )
        }
        assert {name for name, _table, _ddl in visibility.triggers()} <= present
        assert await visibility.differences(connection) == []
