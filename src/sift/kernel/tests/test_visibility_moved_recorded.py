# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move of many files that can change nobody's answer records the fact it changed and its files
in its write, and moves their counts in pages: the write reads no member and decides no row, no
User's rows differ after it or after any page, and after the last page, a write to a waiting file,
a move put back, another move, a thing going, or a stop and a start, the stored answers are whole.
A move a grant or a hide tells a User of takes that User's rows of the files in its write."""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import (
    visibility,
    visibility_by_media,
    visibility_moving,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.config import Settings
from sift.kernel.content.library import LibraryStore
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PRESS_FIRST_PAGE, PagePacer
from sift.kernel.ids import new_id
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.fixtures import World

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, 'share', 0)"
)
_MOVE_USERNAME = "UPDATE usernames SET site_id = ? WHERE id = ?"
_MOVE_FOLDER = "UPDATE folders SET parent_id = ? WHERE id = ?"
_MOVE_SITE = "UPDATE sites SET parent_id = ? WHERE id = ?"
_ROWS = {"missing", "extra"}
_FILES = 400

Library = tuple[FixtureLibrary, Database]
_Shown = set[tuple[str, str, int]]


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    """A library with the pages driven here."""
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
    """Of the stored rows alone: `missing`, `extra`, or neither. No count is read."""
    async with database.write() as connection:
        return {what for what, *_ in await visibility.row_differences(connection)}


async def _number(database: Database, sql: str, *values: str) -> int:
    row = await database.fetch_one(sql, values)
    assert row is not None
    return int(row[0])


async def _waiting(database: Database) -> set[str]:
    rows = await database.fetch_all("SELECT asset_id FROM visibility_move_files")
    return {str(row[0]) for row in rows}


_LEFT = {
    "listed": "SELECT COUNT(*) FROM visibility_was_list",
    "waiting": "SELECT COUNT(*) FROM visibility_move_files",
    "moves": "SELECT COUNT(*) FROM visibility_move",
    "ancestry kept": "SELECT COUNT(*) FROM visibility_move_ancestry",
}


async def _nothing_left(database: Database) -> None:
    """Between two writes nothing is listed, and a file waits, and a subtree's old ancestry is
    kept, only while a move does, each file since a move that is kept. (A move put back whole waits
    with no file until the next page lets it go, so its write stages nothing.)"""
    left = {name: await _number(database, sql) for name, sql in _LEFT.items()}
    assert left["listed"] == 0, left
    assert left["moves"] or left["waiting"] + left["ancestry kept"] == 0, left
    since = (
        "SELECT 1 FROM visibility_move_files WHERE since NOT IN (SELECT seq FROM visibility_move)"
    )
    assert not await database.fetch_all(since)


async def _shown(database: Database) -> _Shown:
    rows = await database.fetch_all("SELECT user_id, asset_id, concealed FROM viewer_assets")
    return {(str(row[0]), str(row[1]), int(row[2])) for row in rows}


def _small(size: int = 60) -> visibility_refill.Paced:
    """Pages of a few files each, so a move takes several."""
    paced = visibility_refill.Paced()
    for name in ("filing", "refill", "fold"):
        setattr(paced, name, PagePacer(size, most=size, least=size))
    return paced


async def _to_the_end(database: Database) -> None:
    while await visibility_refill.next_page(database):
        pass


async def _paged(database: Database, shown: _Shown) -> int:
    """Every page, one write each: after each, every row is a fresh one and nobody's rows moved;
    whole after the last. The pages taken."""
    paced, pages = _small(), 0
    while True:
        assert not await _rows_wrong(database) & _ROWS
        assert await _shown(database) == shown
        if not await visibility_refill.next_page(database, paced):
            break
        pages += 1
    assert await _differences(database) == []
    assert await _waiting(database) == set()
    assert not await database.fetch_all("SELECT 1 FROM visibility_move")
    await _nothing_left(database)
    return pages


async def _recorded(
    database: Database, files: set[str], *, owed: frozenset[tuple[str, str]] = frozenset()
) -> None:
    """The write recorded the move: exactly `files` wait, it read no member, and it owes exactly
    the pairs (User, file) it took rows of (`owed`)."""
    assert await _waiting(database) == files
    pairs = await database.fetch_all("SELECT user_id, asset_id FROM visibility_owed")
    assert {(str(row["user_id"]), str(row["asset_id"])) for row in pairs} == owed
    assert await _number(database, "SELECT COUNT(*) FROM visibility_members") == 0
    await _nothing_left(database)


async def _site(database: Database, name: str) -> str:
    site = new_id()
    await database.execute(
        "INSERT INTO sites (id, name, kind, created_at) VALUES (?, ?, 'site', 0)", (site, name)
    )
    return site


async def _username(database: Database) -> tuple[str, str, str, set[str]]:
    """A Username of many files on a Site of its own, and another Site: no grant or hide names
    either Site, so a move between them can change nobody's answer. Its files."""
    here, there = await _site(database, "moved-from"), await _site(database, "moved-to")
    username = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'moved', 0)",
            (username, here),
        )
        await connection.execute(
            "INSERT INTO asset_usernames (username_id, asset_id)"
            " SELECT ?, id FROM assets ORDER BY id LIMIT ?",
            (username, _FILES),
        )
    await _to_the_end(database)
    rows = await database.fetch_all(
        "SELECT asset_id FROM asset_usernames WHERE username_id = ?", (username,)
    )
    files = {str(row[0]) for row in rows}
    users = await _number(database, "SELECT COUNT(*) FROM users")
    assert len(files) * users >= visibility_settled.OWED_FROM
    # Some of them shown to a guest and some not, so the counts of both are moved.
    guests = await _number(
        database,
        "SELECT COUNT(DISTINCT v.user_id) FROM viewer_assets v JOIN users u ON u.id = v.user_id"
        " JOIN asset_usernames a ON a.asset_id = v.asset_id AND a.username_id = ?"
        " WHERE u.role != 'admin'",
        username,
    )
    assert guests > 0
    assert await _differences(database) == []
    return username, here, there, files


async def test_a_username_given_another_site_nobody_is_told_of_waits_and_ends_exact(
    library: Library,
) -> None:
    _lib, database = library
    username, here, there, files = await _username(database)
    shown = await _shown(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1
    # And back, once nothing waits: recorded afresh.
    await database.execute(_MOVE_USERNAME, (here, username))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1


async def test_a_site_given_a_parent_and_losing_it_waits_both_ways(library: Library) -> None:
    _lib, database = library
    _username_id, site, parent, files = await _username(database)
    above = await _site(database, "above")
    await database.execute(_MOVE_SITE, (above, parent))
    shown = await _shown(database)
    await database.execute(_MOVE_SITE, (parent, site))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1
    await database.execute(_MOVE_SITE, (None, site))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1


async def _folder(database: Database) -> tuple[str, str, str, set[str]]:
    """A folder two deep under the fullest top folder holding its files, its parent and the top
    folder: no grant or hide names the parent, the one folder a move to the top leaves."""
    top = await database.fetch_one(
        "SELECT l.folder_id AS id, l.root_id FROM asset_locations l"
        " JOIN folders f ON f.id = l.folder_id GROUP BY l.folder_id ORDER BY COUNT(*) DESC LIMIT 1"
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
    await _to_the_end(database)
    rows = await database.fetch_all(
        "SELECT DISTINCT asset_id FROM asset_locations WHERE folder_id = ?", (folder,)
    )
    files = {str(row[0]) for row in rows}
    users = await _number(database, "SELECT COUNT(*) FROM users")
    assert len(files) * users >= visibility_settled.OWED_FROM
    assert await _differences(database) == []
    return folder, parent, str(top["id"]), files


async def test_a_folder_given_another_parent_nobody_is_told_of_waits_and_ends_exact(
    library: Library,
) -> None:
    _lib, database = library
    folder, parent, top, files = await _folder(database)
    shown = await _shown(database)
    await database.execute(_MOVE_FOLDER, (top, folder))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1
    await database.execute(_MOVE_FOLDER, (parent, folder))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1


@pytest.mark.parametrize("moved", ["username", "site", "folder"])
async def test_a_move_put_back_between_pages_leaves_waiting_only_what_was_counted(
    library: Library, moved: str
) -> None:
    _lib, database = library
    if moved == "folder":
        thing, was, now, files = await _folder(database)
        move = _MOVE_FOLDER
    else:
        thing, was, now, files = await _username(database)
        move = _MOVE_USERNAME
        if moved == "site":
            thing, was, move = was, None, _MOVE_SITE
    shown = await _shown(database)
    await database.execute(move, (now, thing))
    paced = _small()
    for _page in range(2):
        assert await visibility_refill.next_page(database, paced)
    counted = files - await _waiting(database)
    assert len(counted) == 120
    # Put back: the files still waiting hold the old value again; the counted ones wait instead.
    await database.execute(move, (was, thing))
    await _recorded(database, counted)
    assert await _paged(database, shown) == 2
    # Put back before any page: nothing is left to count.
    await database.execute(move, (now, thing))
    await database.execute(move, (was, thing))
    await _recorded(database, set())
    assert await _paged(database, shown) == 0


async def test_a_write_to_a_waiting_file_counts_the_move_and_itself_once(library: Library) -> None:
    _lib, database = library
    username, _here, there, _files = await _username(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await visibility_refill.next_page(database, _small())
    # A waiting file some guest is not shown, so a share of it moves an answer.
    unseen = await database.fetch_one(
        "SELECT u.id, f.asset_id FROM users u, visibility_move_files f WHERE u.role = 'guest'"
        " AND NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = u.id"
        " AND v.asset_id = f.asset_id) ORDER BY f.asset_id, u.id LIMIT 1"
    )
    assert unseen is not None
    guest, shared = str(unseen["id"]), str(unseen["asset_id"])
    # A waiting file with a person on it, given another: the Sites under each are counted.
    named = await database.fetch_one(
        "SELECT f.asset_id, (SELECT id FROM people WHERE id NOT IN (SELECT person_id"
        " FROM asset_people WHERE asset_id = f.asset_id) LIMIT 1) AS other"
        " FROM visibility_move_files f JOIN asset_people p ON p.asset_id = f.asset_id"
        " WHERE f.asset_id != ? ORDER BY f.asset_id LIMIT 1",
        (shared,),
    )
    assert named is not None and named["other"] is not None
    filed = str(named["asset_id"])
    left, gone = sorted(await _waiting(database) - {shared, filed})[:2]
    # A count over another table, the file leaving the Username, an answer, and the file going.
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (filed, str(named["other"]))
    )
    await database.execute(
        "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?", (left, username)
    )
    await database.execute(_GRANT, (new_id(), "item", shared, guest))
    await database.execute("DELETE FROM assets WHERE id = ?", (gone,))
    assert not {filed, left, shared, gone} & await _waiting(database)
    await _to_the_end(database)
    assert await _differences(database) == []
    assert await _waiting(database) == set()


async def test_a_loop_put_on_a_waiting_file_is_read_by_its_write_s_fold(library: Library) -> None:
    """No kind a Loop is counted by reads a table a move changes, so its touch reads them as they
    are and calls nothing; the fold of its write reads the rest of the file as the counts hold it."""
    _lib, database = library
    steps = {name: ddl for name, _table, ddl in visibility.triggers()}
    assert "visibility_step_was" not in steps["vis_recompute_touch_loops"]
    assert "visibility_step_was" in steps["vis_recompute_touch_asset_tags"]
    username, _here, there, files = await _username(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    looped = min(files)
    await database.execute(
        "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_at) VALUES (?, ?, 0, 9, 0)",
        (new_id(), looped),
    )
    assert await _waiting(database) == files - {looped}
    await _nothing_left(database)
    assert not await _rows_wrong(database) & _ROWS
    await _to_the_end(database)
    assert await _differences(database) == []


async def _kinds_waiting(database: Database) -> list[str]:
    rows = await database.fetch_all("SELECT kind FROM visibility_move ORDER BY seq")
    return [str(row[0]) for row in rows]


async def test_another_move_waits_beside_the_first(library: Library) -> None:
    _lib, database = library
    username, here, there, files = await _username(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await visibility_refill.next_page(database, _small())
    # The Site it left is given a parent: another move, of files that do not wait.
    above = await _site(database, "above")
    await database.execute(_MOVE_SITE, (above, there))
    assert await _kinds_waiting(database) == ["username", "site"]
    assert await _waiting(database) == files
    # Read by neither write: the files counted for the first wait since the second.
    assert await _number(database, "SELECT COUNT(*) FROM visibility_members") == 0
    since = await database.fetch_all(
        "SELECT since, COUNT(*) FROM visibility_move_files GROUP BY since ORDER BY since"
    )
    assert [tuple(row) for row in since] == [(1, _FILES - 60), (2, 60)]
    await _to_the_end(database)
    assert await _differences(database) == []
    # A third value for the Username while its move waits is another move too.
    await database.execute(_MOVE_USERNAME, (here, username))
    assert await visibility_refill.next_page(database, _small())
    await database.execute(_MOVE_USERNAME, (above, username))
    assert await _kinds_waiting(database) == ["username", "username"]
    await _nothing_left(database)
    await _to_the_end(database)
    assert await _differences(database) == []


async def test_the_site_a_move_left_going_while_it_waits_ends_exact(library: Library) -> None:
    _lib, database = library
    _username_id, site, parent, _files = await _username(database)
    above = await _site(database, "above")
    async with database.write() as connection:
        await connection.execute(_MOVE_SITE, (above, parent))
        await connection.execute(_MOVE_SITE, (parent, site))
    await _to_the_end(database)
    await database.execute(_MOVE_SITE, (None, site))
    assert await visibility_refill.next_page(database, _small())
    assert await _waiting(database)
    # The parent it left goes: nothing may wait on a Site that can no longer be read.
    await database.execute("DELETE FROM sites WHERE id = ?", (parent,))
    assert await _waiting(database) == set()
    await _to_the_end(database)
    assert await _differences(database) == []


async def test_the_folder_a_move_left_going_while_it_waits_ends_exact(library: Library) -> None:
    _lib, database = library
    folder, parent, top, _files = await _folder(database)
    await database.execute(_MOVE_FOLDER, (top, folder))
    assert await visibility_refill.next_page(database, _small())
    assert await _waiting(database)
    await database.execute("DELETE FROM folders WHERE id = ?", (parent,))
    assert await _waiting(database) == set()
    await _to_the_end(database)
    assert await _differences(database) == []


async def test_a_user_made_while_a_move_waits_is_counted_as_the_files_now_are(
    library: Library,
) -> None:
    _lib, database = library
    username, _here, there, _files = await _username(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await visibility_refill.next_page(database, _small())
    assert await _waiting(database)
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'made-meanwhile', 'x', 'admin', 0)",
        (new_id(),),
    )
    assert await _waiting(database) == set()
    await _to_the_end(database)
    assert await _differences(database) == []


async def test_files_touched_before_the_move_are_read_as_they_were(library: Library) -> None:
    lib, database = library
    username, _here, there, files = await _username(database)
    one = min(files)
    # In the write that moves it, a file is tagged first: the write's fold reads the rest of it.
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (one, lib.tag),
        )
        await connection.execute(_MOVE_USERNAME, (there, username))
    assert await _waiting(database) == files - {one}
    await _to_the_end(database)
    assert await _differences(database) == []
    # A write of many pairs owes its counts, read in part; then its files move, and a page reads
    # the rest of each as it was.
    await database.execute(
        "DELETE FROM asset_tags WHERE tag_id = ? AND asset_id IN"
        " (SELECT asset_id FROM asset_usernames WHERE username_id = ?)",
        (lib.tag, username),
    )
    await _to_the_end(database)
    await database.execute(
        "INSERT INTO asset_tags (asset_id, tag_id)"
        " SELECT asset_id, ? FROM asset_usernames WHERE username_id = ?",
        (lib.tag, username),
    )
    assert await _number(database, "SELECT COUNT(*) FROM visibility_owed WHERE owed = 1") > 0
    await database.execute(_MOVE_USERNAME, (_here, username))
    assert await _waiting(database) == files
    await _to_the_end(database)
    assert await _differences(database) == []


async def test_a_move_of_few_files_is_counted_in_its_write(library: Library) -> None:
    _lib, database = library
    here, there = await _site(database, "few-from"), await _site(database, "few-to")
    username = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'few', 0)",
            (username, here),
        )
        await connection.execute(
            "INSERT INTO asset_usernames (username_id, asset_id)"
            " SELECT ?, id FROM assets ORDER BY id LIMIT 5",
            (username,),
        )
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await _waiting(database) == set()
    await _nothing_left(database)
    assert await _differences(database) == []
    # The Site of few files given a parent and losing it, the same.
    for parent in (here, None):
        await database.execute(_MOVE_SITE, (parent, there))
        assert await _waiting(database) == set()
        await _nothing_left(database)
        assert await _differences(database) == []


_UPSERT_FOLDER = (
    "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
    " SELECT ?, root_id, parent_id, rel_path, name FROM folders WHERE id = ?"
    " ON CONFLICT(root_id, rel_path) DO UPDATE SET rel_path = excluded.rel_path"
)
_SAME_PARENT = "UPDATE folders SET parent_id = parent_id, root_id = root_id WHERE id = ?"


async def test_a_folder_written_as_it_is_while_its_move_waits_moves_nothing(
    library: Library,
) -> None:
    _lib, database = library
    folder, _parent, top, files = await _folder(database)
    shown = await _shown(database)
    await database.execute(_MOVE_FOLDER, (top, folder))
    # The scan's upsert of a folder that is there, and a write of the parent it has.
    await database.execute(_UPSERT_FOLDER, (new_id(), folder))
    await database.execute(_SAME_PARENT, (folder,))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1


@pytest.mark.parametrize("moved", ["username", "folder"])
async def test_a_file_put_in_another_folder_while_a_move_waits_is_counted_once(
    library: Library, moved: str
) -> None:
    _lib, database = library
    if moved == "folder":
        thing, _was, now, files = await _folder(database)
        move = _MOVE_FOLDER
    else:
        thing, _was, now, files = await _username(database)
        move = _MOVE_USERNAME
    await database.execute(move, (now, thing))
    await _nothing_left(database)
    elsewhere = new_id()
    await database.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
        " SELECT ?, root_id, NULL, 'elsewhere', 'elsewhere' FROM asset_locations"
        " WHERE asset_id = ? LIMIT 1",
        (elsewhere, min(files)),
    )
    await _nothing_left(database)
    # What a move of the file between folders writes: its location's folder.
    await database.execute(
        "UPDATE asset_locations SET folder_id = ? WHERE asset_id = ?", (elsewhere, min(files))
    )
    assert await _waiting(database) == files - {min(files)}
    await _nothing_left(database)
    await _to_the_end(database)
    assert await _differences(database) == []
    await _nothing_left(database)


@pytest.mark.parametrize("root_too", [True, False])
async def test_a_folder_given_a_parent_in_another_library_folder_is_decided_in_its_write(
    library: Library, root_too: bool
) -> None:
    """A share or a hide of a library folder is no grant on a folder, so a move that leaves the
    root, or whose new parent is in another, is never one that waits."""
    _lib, database = library
    folder, parent, _top, _files = await _folder(database)
    # Its parent made a top folder first, so the move leaves no folder a grant or a hide names.
    await database.execute(_MOVE_FOLDER, (None, parent))
    await _to_the_end(database)
    assert await _differences(database) == []
    other = await database.fetch_one(
        "SELECT id FROM library_roots WHERE id != (SELECT root_id FROM folders WHERE id = ?)"
        " ORDER BY id LIMIT 1",
        (folder,),
    )
    assert other is not None
    # A top folder there that no grant and no hide names.
    there, root = new_id(), str(other["id"])
    await database.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
        " VALUES (?, ?, NULL, 'elsewhere', 'elsewhere')",
        (there, root),
    )
    if root_too:
        await database.execute(
            "UPDATE folders SET parent_id = ?, root_id = ? WHERE id = ?", (there, root, folder)
        )
    else:
        await database.execute(_MOVE_FOLDER, (there, folder))
    assert await _waiting(database) == set()
    assert not await database.fetch_all("SELECT 1 FROM visibility_move")
    await _nothing_left(database)
    assert not await _rows_wrong(database) & _ROWS


async def test_two_moves_in_one_statement_wait_together_and_end_exact(
    library: Library,
) -> None:
    _lib, database = library
    username, here, there, files = await _username(database)
    other = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'beside', 0)",
            (other, here),
        )
        await connection.execute(
            "INSERT INTO asset_usernames (username_id, asset_id)"
            " SELECT ?, id FROM assets ORDER BY id DESC LIMIT ?",
            (other, _FILES),
        )
    await _to_the_end(database)
    rows = await database.fetch_all(
        "SELECT asset_id FROM asset_usernames WHERE username_id = ?", (other,)
    )
    beside = {str(row[0]) for row in rows}
    assert not beside & files
    shown = await _shown(database)
    await database.execute(
        "UPDATE usernames SET site_id = ? WHERE id IN (?, ?)", (there, username, other)
    )
    assert await _waiting(database) == files | beside
    await _nothing_left(database)
    assert await _shown(database) == shown
    await _to_the_end(database)
    assert await _differences(database) == []
    await _nothing_left(database)
    # Both put back in one statement while both still wait.
    await database.execute(
        "UPDATE usernames SET site_id = ? WHERE id IN (?, ?)", (here, username, other)
    )
    assert await visibility_refill.next_page(database, _small())
    await database.execute(
        "UPDATE usernames SET site_id = ? WHERE id IN (?, ?)", (there, username, other)
    )
    await _nothing_left(database)
    await _to_the_end(database)
    assert await _differences(database) == []
    await _nothing_left(database)


async def test_the_username_of_a_waiting_move_going_ends_the_move(library: Library) -> None:
    _lib, database = library
    username, _here, there, _files = await _username(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await visibility_refill.next_page(database, _small())
    assert await _waiting(database)
    await database.execute("DELETE FROM usernames WHERE id = ?", (username,))
    # Nothing names a Username that is gone.
    assert await _waiting(database) == set()
    await _nothing_left(database)
    await _to_the_end(database)
    assert await _differences(database) == []


_WRITES = re.compile(r"\b(?:INSERT(?: OR \w+)? INTO|UPDATE(?: OR \w+)?|DELETE FROM)\s+(\w+)")


def test_no_step_can_be_entered_while_it_runs() -> None:
    """SQLite passes over a trigger that is already running (recursive triggers are off here),
    silently: a step reached from inside itself would list files and never read them out."""
    on: dict[str, set[str]] = {}
    writes: dict[str, set[str]] = {}
    for name, table, ddl in visibility.triggers():
        on.setdefault(table, set()).add(name)
        writes[name] = set(_WRITES.findall(re.split(r"\bBEGIN\b", ddl, maxsplit=1)[1]))
    assert "visibility_step_was" in writes["vis_recompute_touch"]

    def reached(name: str) -> set[str]:
        seen: set[str] = set()
        ahead = [name]
        while ahead:
            for table in writes[ahead.pop()]:
                for fired in on.get(table, ()):
                    if fired not in seen:
                        seen.add(fired)
                        ahead.append(fired)
        return seen

    moving = {"vis_recompute_" + step for step in (*visibility_moving.MOVED.values(), "was")}
    moving |= {"vis_recompute_was_things", "vis_recompute_fold", "vis_recompute_fold_page"}
    assert moving <= set(writes)
    again = sorted(name for name in moving if name in reached(name))
    assert again == [], f"{again} can be reached from inside itself, and would be passed over"
    # The steps a move's own step calls write no table a row trigger of a move sits on.
    rows = {"vis_usernames_site_before", "vis_sites_parent_before", "vis_folders_move"}
    for step in visibility_moving.MOVED.values():
        assert not reached("vis_recompute_" + step) & rows


async def test_the_folder_columns_check_waits_for_a_waiting_move(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lib, database = library
    monkeypatch.setattr(visibility_by_media, "OWED_PAUSE_SECONDS", 0.01)
    refilled: list[Database] = []

    async def refill(stale: Database) -> None:
        refilled.append(stale)

    # Called only where the check found the counts out of step and dropped them.
    monkeypatch.setattr(visibility_by_media, "fill_in_background", refill)
    folder, _parent, top, _files = await _folder(database)
    await database.execute(_MOVE_FOLDER, (top, folder))
    assert await database.fetch_all(visibility_settled.ANY_OWED)
    check = asyncio.create_task(visibility_by_media.check_columns(database))
    await asyncio.sleep(0.2)
    # A recount now would differ from the counts the pages have not reached.
    assert not check.done()
    await _to_the_end(database)
    await asyncio.wait_for(check, 30)
    assert refilled == []
    assert not await database.fetch_all(visibility_settled.ANY_OWED)
    assert await visibility_by_media.columns_whole(database)
    assert await _differences(database) == []


async def test_a_move_that_lands_during_the_starts_check_is_no_fault(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lib, database = library
    assert await visibility_by_media.columns_whole(database)
    refilled: list[Database] = []

    async def refill(stale: Database) -> None:
        refilled.append(stale)

    monkeypatch.setattr(visibility_by_media, "fill_in_background", refill)
    folder, _parent, top, _files = await _folder(database)
    moved: list[str] = []

    def then_a_move(name: str) -> None:
        real = getattr(database, name)

        async def asked(*args: Any, **named: Any) -> Any:
            answer = await real(*args, **named)
            if not moved:
                moved.append(folder)
                await database.execute(_MOVE_FOLDER, (top, folder))
            return answer

        monkeypatch.setattr(database, name, asked)

    for name in ("fetch_all", "sweep_all"):
        then_a_move(name)
    check = asyncio.create_task(visibility_by_media.check_columns(database))
    await asyncio.sleep(0.3)
    await _to_the_end(database)
    await asyncio.wait_for(check, 30)
    assert moved and refilled == []


@pytest.mark.parametrize("told", ["grant", "hide"])
async def test_a_move_a_guest_is_told_of_takes_their_rows_and_files_them_again(
    library: Library, told: str
) -> None:
    lib, database = library
    username, _here, there, files = await _username(database)
    guest = lib.guests[0]
    if told == "grant":
        await database.execute(_GRANT, (new_id(), "site", there, guest))
    else:
        await database.execute(
            "INSERT INTO site_user_state (site_id, user_id, hidden, updated_at) VALUES (?, ?, 1, 0)",
            (there, guest),
        )
    await _to_the_end(database)
    before = await _shown(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    taken = frozenset((user, asset) for user, asset, _held in before if user == guest)
    owed = frozenset(pair for pair in taken if pair[1] in files)
    assert owed
    await _recorded(database, files, owed=owed)
    assert not files & {asset for user, asset, _held in await _shown(database) if user == guest}
    assert "extra" not in await _rows_wrong(database)
    await _to_the_end(database)
    assert await _differences(database) == []
    moved = {asset for user, asset, _held in before ^ await _shown(database) if user == guest}
    assert moved and moved <= files


async def test_a_stop_between_pages_is_paged_after_the_start_and_ends_exact(
    library: Library,
) -> None:
    lib, database = library
    username, _here, there, _files = await _username(database)
    shown = await _shown(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await visibility_refill.next_page(database, _small())
    waiting = await _waiting(database)
    assert waiting
    await database.close()
    again = Database(lib.path, readers=1)
    await again.connect()
    try:
        # The start holds no fold: what the stop left waits for the pages behind it.
        await again.initialize_schema()
        assert await _waiting(again) == waiting
        assert await again.fetch_one(visibility_refill.ANY_PAGE) is not None
        assert await _paged(again, shown) > 1
    finally:
        await again.close()
        await database.connect()


async def test_a_library_at_version_thirty_six_takes_the_recorded_moves_without_a_rebuild(
    temp_db: Database, world: World
) -> None:
    """The version 37 step: the tables made and the triggers rewritten, every stored answer kept."""
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        for table in ("visibility_move", "visibility_move_files", "visibility_was_list"):
            # nosemgrep: sift-no-string-built-sql (a literal table name)
            await connection.execute("DROP TABLE " + table)
        for step in ("was", "was_things", *visibility_moving.MOVED.values()):
            # nosemgrep: sift-no-string-built-sql (a literal view name)
            await connection.execute("DROP VIEW visibility_step_" + step)
        await connection.execute("DELETE FROM viewer_stats")
        await visibility.initialize(connection, 36)
        present = {
            str(row[0]): str(row[1])
            for row in await connection.execute_fetchall(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
            )
        }
        # Not rebuilt: the totals taken away above are still gone.
        assert not await connection.execute_fetchall("SELECT 1 FROM viewer_stats")
        assert not await connection.execute_fetchall("SELECT 1 FROM visibility_move_files")
    built = {name: ddl for name, _table, ddl in visibility.triggers()}
    assert set(present) == set(built)
    assert "visibility_step_moved_site" in present["vis_sites_parent_before"]
    assert "visibility_step_was" in present["vis_recompute_touch"]
    # Each move's step is called with the thing, the value it had and has, and its root kept.
    for step in visibility_moving.MOVED.values():
        columns = await temp_db.fetch_all(
            "SELECT name FROM pragma_table_info(?)", ("visibility_step_" + step,)
        )
        assert [str(row[0]) for row in columns] == ["id", "was", "now", "kept"]


async def test_a_folder_removed_while_a_move_waits_reads_the_waiting_files_in_pages_first(
    library: Library, tmp_path: Path
) -> None:
    """The write the folder goes in finds nothing waiting, so it holds the writer for itself alone."""
    _lib, database = library
    folder, parent, top, _files = await _folder(database)
    await database.execute(_MOVE_FOLDER, (top, folder))
    waited = len(await _waiting(database))
    assert waited > PRESS_FIRST_PAGE

    entered: list[int] = []
    real = database.write

    @contextlib.asynccontextmanager
    async def counted(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
        async with real(*args, **kwargs) as connection:
            entered.append(await _number(database, _LEFT["waiting"]))
            yield connection

    store = LibraryStore(database, Settings(data_dir=tmp_path / "d", cache_dir=tmp_path / "c"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(database, "write", counted)
        assert await store.remove_folder(parent)

    assert entered[0] == waited
    assert entered[-1] == 0
    assert len(entered) > 2
    assert await _waiting(database) == set()
    await _to_the_end(database)
    assert await _differences(database) == []


@pytest.mark.parametrize("going", ["site", "folder"])
async def test_a_thing_no_waiting_file_reads_through_goes_without_reading_any(
    library: Library, going: str
) -> None:
    """An empty Site, or an empty folder while no folder's move waits, is on no waiting file's path."""
    _lib, database = library
    username, _first, second, files = await _username(database)
    aside, empty = await _site(database, "aside.example"), new_id()
    root = await database.fetch_one("SELECT id FROM library_roots LIMIT 1")
    assert root is not None
    await database.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
        " VALUES (?, ?, NULL, 'zz-aside', 'zz-aside')",
        (empty, str(root["id"])),
    )
    await database.execute(_MOVE_USERNAME, (second, username))
    waiting = await _waiting(database)
    assert waiting == files

    if going == "site":
        await database.execute("DELETE FROM sites WHERE id = ?", (aside,))
    else:
        await database.execute("DELETE FROM folders WHERE id = ?", (empty,))

    assert await _waiting(database) == waiting
    await _to_the_end(database)
    assert await _differences(database) == []
