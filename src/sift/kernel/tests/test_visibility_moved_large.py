# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import (
    visibility,
    visibility_by_media,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_refill import _over
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.fixtures import World

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, 'share', 0)"
)
_ADD_GUEST = (
    "INSERT INTO users (id, username, password_hash, role, created_at)"
    " VALUES (?, ?, 'x', 'guest', 0)"
)
_ROWS = {"missing", "extra"}

Library = tuple[FixtureLibrary, Database]


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(2_400, 11, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield lib, database
    finally:
        await database.close()


async def _differences(database: Database) -> list[tuple[str, str, str | None, int | None]]:
    async with database.write() as connection:
        return await visibility.differences(connection)


async def _rows_wrong(database: Database) -> set[str]:
    async with database.write() as connection:
        return {what for what, *_ in await visibility.row_differences(connection)}


async def _owed(database: Database) -> int:
    row = await database.fetch_one(
        "SELECT (SELECT COUNT(*) FROM visibility_owed WHERE owed = 1)"
        " + (SELECT COUNT(*) FROM visibility_move_files) AS n"
    )
    assert row is not None
    return int(row["n"])


async def _lost_in_the_write(database: Database, guest: str, lost: set[str]) -> None:
    assert await _shown(database, guest, lost) == set()
    assert await _over(database, guest) == []
    await _paged(database, guest, lost)


async def _guest(database: Database, kind: str, thing: str) -> str:
    guest = new_id()
    async with database.write() as connection:
        await connection.execute(_ADD_GUEST, (guest, "guest-" + guest[-6:]))
        await connection.execute(_GRANT, (new_id(), kind, thing, guest))
    await _fold_to_the_end(database)
    return guest


async def _shown(database: Database, guest: str, files: set[str]) -> set[str]:
    rows = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ?", (guest,)
    )
    return files & {str(row["asset_id"]) for row in rows}


async def _fold_to_the_end(database: Database) -> None:
    while await visibility_refill.next_page(database):
        pass


async def _paged(database: Database, guest: str, lost: set[str], *, told: bool = False) -> int:
    pages, paced = 0, visibility_refill.Paced()
    for name in ("filing", "refill", "fold"):
        setattr(paced, name, PagePacer(40, most=40, least=40))
    while True:
        wrong = {"extra"} if guest or told else _ROWS
        assert not await _rows_wrong(database) & wrong
        assert await _shown(database, guest, lost) == set()
        if not await visibility_refill.next_page(database, paced):
            break
        pages += 1
    assert await _differences(database) == []
    return pages


async def _grown(database: Database) -> None:
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO asset_usernames (username_id, asset_id)"
            " SELECT (SELECT username_id FROM asset_usernames GROUP BY username_id"
            " ORDER BY COUNT(*) DESC, username_id LIMIT 1), a.id FROM assets a"
            " WHERE NOT EXISTS (SELECT 1 FROM asset_usernames o WHERE o.asset_id = a.id)"
            " ORDER BY a.id LIMIT 400"
        )
    top = await database.fetch_one(
        "SELECT folder_id AS id, root_id FROM asset_locations GROUP BY folder_id"
        " ORDER BY COUNT(*) DESC LIMIT 1"
    )
    assert top is not None
    parent, folder = new_id(), new_id()
    async with database.write() as connection:
        for made, under, name in ((parent, str(top["id"]), "parent"), (folder, parent, "moved")):
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
                (made, str(top["root_id"]), under, name, name),
            )
        await connection.execute(
            "UPDATE asset_locations SET folder_id = ? WHERE folder_id = ?", (folder, str(top["id"]))
        )
    await _fold_to_the_end(database)


async def _largest(database: Database, sql: str) -> tuple[str, str | None, int]:
    await _grown(database)
    row = await database.fetch_one(sql)
    assert row is not None
    users = await database.fetch_one("SELECT COUNT(*) AS n FROM users")
    assert users is not None
    assert int(row["n"]) * int(users["n"]) >= visibility_settled.OWED_FROM
    return str(row["id"]), None if row["was"] is None else str(row["was"]), int(row["n"])


_USERNAME = (
    "SELECT u.id, u.site_id AS was, COUNT(*) AS n FROM usernames u"
    " JOIN asset_usernames a ON a.username_id = u.id GROUP BY u.id ORDER BY n DESC LIMIT 1"
)
_FOLDER = (
    "SELECT f.id, f.parent_id AS was, COUNT(DISTINCT l.asset_id) AS n FROM folders f"
    " JOIN folders p ON p.id = f.parent_id JOIN folder_ancestry an ON an.ancestor_id = f.id"
    " JOIN asset_locations l ON l.folder_id = an.folder_id"
    " WHERE p.parent_id IS NOT NULL GROUP BY f.id ORDER BY n DESC LIMIT 1"
)
_SITE = (
    "SELECT u.site_id AS id, NULL AS was, COUNT(DISTINCT a.asset_id) AS n FROM usernames u"
    " JOIN asset_usernames a ON a.username_id = u.id GROUP BY u.site_id ORDER BY n DESC LIMIT 1"
)


async def _files(database: Database, sql: str, *values: str) -> set[str]:
    return {str(row[0]) for row in await database.fetch_all(sql, values)}


async def test_a_username_given_another_site_owes_its_counts_and_shows_the_old_sites_guest_nothing(
    library: Library,
) -> None:
    _lib, database = library
    username, site, _n = await _largest(database, _USERNAME)
    assert site is not None
    files = await _files(
        database, "SELECT asset_id FROM asset_usernames WHERE username_id = ?", username
    )
    lost = files - await _files(
        database,
        "SELECT a.asset_id FROM asset_usernames a JOIN usernames u ON u.id = a.username_id"
        " WHERE u.site_id = ? AND u.id != ?",
        site,
        username,
    )
    other = await database.fetch_one(
        "SELECT id FROM sites WHERE id != ? AND NOT EXISTS (SELECT 1 FROM usernames u"
        " WHERE u.site_id = sites.id AND u.name = (SELECT name FROM usernames WHERE id = ?))"
        " LIMIT 1",
        (site, username),
    )
    assert other is not None
    move = "UPDATE usernames SET site_id = ? WHERE id = ?"
    await database.execute(move, (str(other["id"]), username))
    assert await _owed(database) >= len(files)
    assert await _paged(database, "", set(), told=True) > 1
    await database.execute(move, (site, username))
    await _fold_to_the_end(database)
    guest = await _guest(database, "site", site)
    assert await _shown(database, guest, lost) == lost != set()
    await database.execute(move, (str(other["id"]), username))
    await _lost_in_the_write(database, guest, lost)


async def test_a_folder_given_another_parent_owes_its_counts_and_shows_the_old_parents_guest_nothing(
    library: Library,
) -> None:
    _lib, database = library
    folder, parent, _n = await _largest(database, _FOLDER)
    assert parent is not None
    lost = await _files(
        database,
        "SELECT DISTINCT l.asset_id FROM folder_ancestry an"
        " JOIN asset_locations l ON l.folder_id = an.folder_id WHERE an.ancestor_id = ?"
        " AND NOT EXISTS (SELECT 1 FROM asset_locations o WHERE o.asset_id = l.asset_id"
        " AND o.folder_id NOT IN (SELECT folder_id FROM folder_ancestry WHERE ancestor_id = ?))",
        folder,
        folder,
    )
    away = await database.fetch_one("SELECT parent_id FROM folders WHERE id = ?", (parent,))
    assert away is not None
    move = "UPDATE folders SET parent_id = ? WHERE id = ?"
    await database.execute(move, (str(away["parent_id"]), folder))
    assert await _owed(database) > 0
    assert await _paged(database, "", set()) > 1
    await database.execute(move, (parent, folder))
    await _fold_to_the_end(database)
    guest = await _guest(database, "folder", parent)
    assert await _shown(database, guest, lost) == lost != set()
    await database.execute(move, (str(away["parent_id"]), folder))
    await _lost_in_the_write(database, guest, lost)


async def test_a_folder_renamed_restages_nothing(library: Library) -> None:
    _lib, database = library
    folder, parent, _n = await _largest(database, _FOLDER)
    assert parent is not None
    guest = await _guest(database, "folder", parent)
    under = await _files(
        database,
        "SELECT DISTINCT l.asset_id FROM folder_ancestry an"
        " JOIN asset_locations l ON l.folder_id = an.folder_id WHERE an.ancestor_id = ?",
        folder,
    )
    async with database.write() as connection:
        await connection.execute(
            "UPDATE folders SET name = 'renamed', parent_id = ? WHERE id = ?", (parent, folder)
        )
        await connection.execute(
            "UPDATE asset_locations SET rel_path = 'renamed/' || rel_path WHERE folder_id IN"
            " (SELECT folder_id FROM folder_ancestry WHERE ancestor_id = ?)",
            (folder,),
        )
    assert await _owed(database) == 0
    while await visibility_by_media.fill_owed(database):
        await visibility_by_media.fill_in_background(database)
    assert await _differences(database) == []
    assert await _shown(database, guest, under) == under


async def test_a_site_given_a_parent_and_losing_it_owes_its_counts_both_ways(
    library: Library,
) -> None:
    _lib, database = library
    site, _was, _n = await _largest(database, _SITE)
    parent = await database.fetch_one("SELECT id FROM sites WHERE id != ? LIMIT 1", (site,))
    assert parent is not None
    guest = await _guest(database, "site", str(parent["id"]))
    reach = "SELECT a.asset_id FROM asset_usernames a JOIN usernames u ON u.id = a.username_id"
    lost = await _files(database, reach + " WHERE u.site_id = ?", site) - await _files(
        database, reach + " WHERE u.site_id = ?", str(parent["id"])
    )
    await database.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (str(parent["id"]), site))
    assert await _owed(database) > 0
    await _fold_to_the_end(database)
    assert await _shown(database, guest, lost) == lost != set()
    await database.execute("UPDATE sites SET parent_id = NULL WHERE id = ?", (site,))
    await _lost_in_the_write(database, guest, lost)


async def test_a_stop_between_pages_leaves_the_counts_whole_after_the_start(
    library: Library,
) -> None:
    lib, database = library
    username, site, _n = await _largest(database, _USERNAME)
    other = await database.fetch_one(
        "SELECT id FROM sites WHERE id != ? AND NOT EXISTS (SELECT 1 FROM usernames u"
        " WHERE u.site_id = sites.id AND u.name = (SELECT name FROM usernames WHERE id = ?))"
        " LIMIT 1",
        (site, username),
    )
    assert other is not None
    await database.execute(
        "UPDATE usernames SET site_id = ? WHERE id = ?", (str(other["id"]), username)
    )
    async with database.write() as connection:
        assert await visibility_settled.fold_owed(connection, 40)
    assert await _owed(database) > 0
    await database.close()
    again = Database(lib.path, readers=1)
    await again.connect()
    try:
        await again.initialize_schema()
        assert await _owed(again) > 0
        await _fold_to_the_end(again)
        assert await _owed(again) == 0
        assert await _differences(again) == []
    finally:
        await again.close()
        await database.connect()


async def test_a_move_of_few_pairs_counts_in_its_write(library: Library) -> None:
    _lib, database = library
    row = await database.fetch_one(
        "SELECT u.id, u.site_id FROM usernames u JOIN asset_usernames a ON a.username_id = u.id"
        " GROUP BY u.id HAVING COUNT(*) * (SELECT COUNT(*) FROM users) < ?"
        " ORDER BY COUNT(*) DESC LIMIT 1",
        (visibility_settled.OWED_FROM,),
    )
    assert row is not None
    other = await database.fetch_one(
        "SELECT id FROM sites WHERE id != ? AND NOT EXISTS (SELECT 1 FROM usernames u"
        " WHERE u.site_id = sites.id AND u.name = (SELECT name FROM usernames WHERE id = ?))"
        " LIMIT 1",
        (str(row["site_id"]), str(row["id"])),
    )
    assert other is not None
    await database.execute(
        "UPDATE usernames SET site_id = ? WHERE id = ?", (str(other["id"]), str(row["id"]))
    )
    assert await _owed(database) == 0
    assert await _differences(database) == []


async def test_a_library_at_version_thirty_four_takes_the_owed_moves_without_a_rebuild(
    temp_db: Database, world: World
) -> None:
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        await connection.execute("DELETE FROM viewer_stats")
        await visibility.initialize(connection, 34)
        present = {
            str(row[0]): str(row[1])
            for row in await connection.execute_fetchall(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
            )
        }
        assert not await connection.execute_fetchall("SELECT 1 FROM viewer_stats")
    built = {name: ddl for name, _table, ddl in visibility.triggers()}
    assert set(present) == set(built)
    assert "visibility_step_fold_read" in present["vis_recompute_fold_page"]


async def test_a_page_of_owed_files_reads_their_members_on_the_key(
    temp_db: Database, world: World
) -> None:
    await _members_read_on_the_key(temp_db, "_fold_page")


async def test_a_write_folds_its_own_files_on_the_key_whatever_else_is_owed(
    temp_db: Database, world: World
) -> None:
    await _members_read_on_the_key(temp_db, "_fold")


async def _members_read_on_the_key(database: Database, fold: str) -> None:
    body = next(ddl for name, _table, ddl in visibility.triggers() if name.endswith(fold))
    statements = body.split(" BEGIN\n", 1)[1].rsplit(";\nEND", 1)[0].split(";\n")
    reading = [
        one
        for one in statements
        if one.startswith(("INSERT INTO visibility_read", "DELETE FROM visibility_members"))
    ]
    assert len(reading) == 2
    for statement in reading:
        # nosemgrep: sift-no-string-built-sql
        plan = await database.fetch_all("EXPLAIN QUERY PLAN " + statement)
        assert not [row for row in plan if "SCAN visibility_members" in str(row["detail"])]
