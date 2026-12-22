# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move of many files (a Username given another Site, a Site given or losing its parent, a
folder given another parent) decides in its write the rows it can change and leaves its counts to
pages, owed or waiting on the move: between pages no row differs from a fresh answer and a guest
who lost the files is shown none of them; after the last page, or a stop and the pages after the
start, the stored answers are whole."""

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
from sift.testing.fixture_library import FixtureLibrary, fixture_library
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
async def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Library]:
    """A library with a move of more pairs than a write counts, the pages driven here."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await fixture_library(2_400, 11, tmp_path / "library.sqlite3")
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


async def _owed(database: Database) -> int:
    """The pairs owed past a write and the files waiting on a move: what the pages have left."""
    row = await database.fetch_one(
        "SELECT (SELECT COUNT(*) FROM visibility_owed WHERE owed = 1)"
        " + (SELECT COUNT(*) FROM visibility_move_files) AS n"
    )
    assert row is not None
    return int(row["n"])


async def _owed_of(database: Database, files: set[str]) -> int:
    """How many of `files` have a count owed past the write."""
    rows = await database.fetch_all("SELECT DISTINCT asset_id FROM visibility_owed WHERE owed = 1")
    return len(files & {str(row["asset_id"]) for row in rows})


async def _lost_in_the_write(database: Database, guest: str, lost: set[str]) -> None:
    """What a guest lost is taken in the write that moved it and their counts dropped with it, so
    no count of theirs reads above their rows; the pages behind it end exact."""
    assert await _owed_of(database, lost) == 0
    assert await _shown(database, guest, lost) == set()
    assert await _over(database, guest) == []
    await _paged(database, guest, lost)


async def _guest(database: Database, kind: str, thing: str) -> str:
    """A new guest shown one thing, its counts folded before the move."""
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
    """Pages of a few files, each its own write; after each, no row is one a fresh answer lacks
    and the guest is shown none of `lost`. The pages taken."""
    pages, paced = 0, visibility_refill.Paced()
    for name in ("filing", "refill", "fold"):
        setattr(paced, name, PagePacer(40, most=40, least=40))
    while True:
        # A guest a move took files from has them filed again by the pages: fewer rows meanwhile.
        wrong = {"extra"} if guest or told else _ROWS
        assert not {what for what, *_ in await _differences(database)} & wrong
        assert await _shown(database, guest, lost) == set()
        if not await visibility_refill.next_page(database, paced):
            break
        pages += 1
    assert await _differences(database) == []
    return pages


async def _grown(database: Database) -> None:
    """The largest Username given files of no Username, and the files of the fullest top folder
    put two deep under it, so each moves more pairs than a write counts; their counts folded
    first."""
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
# A folder two deep or more, so its parent's parent is a place outside its parent to move it to.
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
    # The files only the Username took to the old Site: the guest's share reaches them no longer.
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
    # Nobody loses a file in the end: whoever the old Site is shared with has them filed again.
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
    # Nobody loses a file: the counts are owed and follow in pages.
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
    """A rename writes the folder's name and the parent it has, and every path under it, as
    `move_folder` writes them: nothing moved, so its write leaves nothing owed."""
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
    # The counts by folder name go stale with the name and are filled again behind the write.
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
        # The start holds no fold: what the stop left is folded by the pages behind it.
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
    """The version 35 step: the triggers rewritten in place, every stored answer kept."""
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
        # Not rebuilt: the totals taken away above are still gone.
        assert not await connection.execute_fetchall("SELECT 1 FROM viewer_stats")
    built = {name: ddl for name, _table, ddl in visibility.triggers()}
    assert set(present) == set(built)
    # A page folds from its own files, no longer by calling the fold of a write.
    assert "visibility_step_fold_read" in present["vis_recompute_fold_page"]


async def test_a_page_of_owed_files_reads_their_members_on_the_key(
    temp_db: Database, world: World
) -> None:
    """A move leaves the members of every file it owes: a page of a few of them never walks them all."""
    await _members_read_on_the_key(temp_db, "_fold_page")


async def test_a_write_folds_its_own_files_on_the_key_whatever_else_is_owed(
    temp_db: Database, world: World
) -> None:
    """While a move's counts are owed, every other write folds beside the members of all it owes."""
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
        # A trigger's own statement, built from module constants: nothing from run time.
        # nosemgrep: sift-no-string-built-sql
        plan = await database.fetch_all("EXPLAIN QUERY PLAN " + statement)
        assert not [row for row in plan if "SCAN visibility_members" in str(row["detail"])]
