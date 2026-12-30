# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move of many files that a grant or a hide tells a User of is recorded too: in its write that
User's rows of the files are taken and what their counts are owed is recorded, and the files are
filed again for them in pages. Nobody else's rows move, no count of theirs is ever above a fresh one, no row is
ever one a fresh answer lacks, and after the last page the stored answers are whole."""

from __future__ import annotations

from sift.kernel.access import visibility_refill
from sift.kernel.access.visibility_deferred import NEXT_FILING, filing_page
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_moved_recorded import (
    _GRANT,
    _MOVE_FOLDER,
    _MOVE_SITE,
    _MOVE_USERNAME,
    Library,
    _differences,
    _folder,
    _nothing_left,
    _recorded,
    _rows_wrong,
    _shown,
    _site,
    _small,
    _to_the_end,
    _username,
    _waiting,
    library,
)
from sift.kernel.tests.test_visibility_refill import Fresh, _over
from sift.testing.library import hidden_row

__all__ = ["library"]

#: Files a page: a move of 400 takes two of each kind.
_PAGE = 200

_ADD_GUEST = (
    "INSERT INTO users (id, username, password_hash, role, created_at)"
    " VALUES (?, 'told-guest', 'x', 'guest', 0)"
)


async def _guest(database: Database, kind: str, thing: str) -> str:
    """A guest shown the files of one thing and nothing else."""
    guest = new_id()
    await database.execute(_ADD_GUEST, (guest,))
    await database.execute(_GRANT, (new_id(), kind, thing, guest))
    await _to_the_end(database)
    assert await _differences(database) == []
    return guest


async def _rows(database: Database, user: str) -> dict[str, int]:
    found = await database.fetch_all(
        "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ?", (user,)
    )
    return {str(row[0]): int(row[1]) for row in found}


async def _others(database: Database, user: str) -> set[tuple[str, str, int]]:
    return {row for row in await _shown(database) if row[0] != user}


async def _taken(database: Database, user: str, files: set[str], *, had_them: bool = True) -> None:
    """The write recorded the move, took the User's rows of its files, and left them the files to
    file again: their counts kept, and read as their rows are."""
    owed = frozenset((user, one) for one in files) if had_them else frozenset()
    await _recorded(database, files, owed=owed)
    assert not files & set(await _rows(database, user))
    assert not await database.fetch_all("SELECT 1 FROM visibility_refill")
    assert await database.fetch_all("SELECT 1 FROM visibility_filing WHERE user_id = ?", (user,))
    assert await _over(database, user) == []


async def _to_file(database: Database) -> set[str]:
    """The files the one filing waiting has yet to decide."""
    (filing,) = await database.fetch_all(NEXT_FILING)
    rows = await database.fetch_all(*filing_page(filing, 10_000))
    return {str(row["asset_id"]) for row in rows}


async def _paged(database: Database, user: str, others: set[tuple[str, str, int]]) -> int:
    """Every page, one write each: after each no row is one a fresh answer lacks, nobody else's
    rows moved and no count of the User is above a fresh one; whole after the last."""
    paced, pages, fresh = _small(_PAGE), 0, Fresh()
    while True:
        assert "extra" not in await _rows_wrong(database)
        assert await _others(database, user) == others
        assert await _over(database, user, fresh) == [], f"more than fresh after page {pages}"
        if not await visibility_refill.next_page(database, paced):
            break
        pages += 1
    assert await _differences(database) == []
    assert await _waiting(database) == set()
    assert not await database.fetch_all("SELECT 1 FROM visibility_refill")
    assert not await database.fetch_all("SELECT 1 FROM visibility_filing")
    await _nothing_left(database)
    return pages


async def test_a_username_leaving_a_shared_site_takes_the_guests_files_at_once_and_ends_exact(
    library: Library,
) -> None:
    _lib, database = library
    username, here, there, files = await _username(database)
    guest = await _guest(database, "site", here)
    assert files <= set(await _rows(database, guest))
    others = await _others(database, guest)
    await database.execute(_MOVE_USERNAME, (there, username))
    await _taken(database, guest, files)
    assert await _to_file(database) == files, "its own files alone, not the library's"
    assert await _paged(database, guest, others) > 1
    assert not files & set(await _rows(database, guest))
    # And back: seen again only as the pages file them, whole at the end.
    await database.execute(_MOVE_USERNAME, (here, username))
    await _taken(database, guest, files, had_them=False)
    assert await _paged(database, guest, others) > 1
    assert files <= set(await _rows(database, guest))


async def test_a_site_given_a_shared_parent_and_losing_it_files_the_guest_both_ways(
    library: Library,
) -> None:
    _lib, database = library
    _username_id, site, _there, files = await _username(database)
    parent = await _site(database, "shared-above")
    guest = await _guest(database, "site", parent)
    others = await _others(database, guest)
    await database.execute(_MOVE_SITE, (parent, site))
    await _taken(database, guest, files, had_them=False)
    assert await _paged(database, guest, others) > 1
    assert files <= set(await _rows(database, guest))
    await database.execute(_MOVE_SITE, (None, site))
    await _taken(database, guest, files)
    assert await _paged(database, guest, others) > 1
    assert not files & set(await _rows(database, guest))


async def test_a_folder_leaving_a_shared_folder_takes_the_guests_files_and_ends_exact(
    library: Library,
) -> None:
    _lib, database = library
    folder, parent, top, files = await _folder(database)
    guest = await _guest(database, "folder", parent)
    assert files <= set(await _rows(database, guest))
    others = await _others(database, guest)
    await database.execute(_MOVE_FOLDER, (top, folder))
    await _taken(database, guest, files)
    assert await _paged(database, guest, others) > 1
    assert not files & set(await _rows(database, guest))
    await database.execute(_MOVE_FOLDER, (parent, folder))
    await _taken(database, guest, files, had_them=False)
    assert await _paged(database, guest, others) > 1
    assert files <= set(await _rows(database, guest))


async def test_a_username_given_a_site_its_user_hides_is_held_back_by_the_pages(
    library: Library,
) -> None:
    lib, database = library
    username, _here, there, files = await _username(database)
    await database.execute(*hidden_row("site", there, lib.admin))
    await _to_the_end(database)
    others = await _others(database, lib.admin)
    await database.execute(_MOVE_USERNAME, (there, username))
    await _taken(database, lib.admin, files)
    await _paged(database, lib.admin, others)
    rows = await _rows(database, lib.admin)
    assert {rows[one] for one in files} == {1}


async def test_a_told_move_put_back_between_pages_takes_what_the_pages_filed(
    library: Library,
) -> None:
    _lib, database = library
    username, here, there, files = await _username(database)
    guest = await _guest(database, "site", there)
    others = await _others(database, guest)
    await database.execute(_MOVE_USERNAME, (there, username))
    paced = _small(60)
    for _page in range(3):
        assert await visibility_refill.next_page(database, paced)
    assert files & set(await _rows(database, guest))
    # Put back: what the pages had filed is taken in the write, and nothing is left to file.
    await database.execute(_MOVE_USERNAME, (here, username))
    assert not files & set(await _rows(database, guest))
    assert await _over(database, guest) == []
    # And there again before a page: the filing the first move left part done starts over.
    await database.execute(_MOVE_USERNAME, (there, username))
    assert not files & set(await _rows(database, guest))
    await _paged(database, guest, others)
    assert files <= set(await _rows(database, guest))


async def test_a_second_username_given_a_site_part_filed_is_filed_from_its_first_file(
    library: Library,
) -> None:
    """The guest's filing of the Site stands past every file of the second Username when that one
    is given the Site too: it starts over, or the guest is never shown those files."""
    _lib, database = library
    older, _here, there, older_files = await _username(database)
    newer, elsewhere = new_id(), await _site(database, "moved-from-too")
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'newer', 0)",
            (newer, elsewhere),
        )
        await connection.execute(
            "INSERT INTO asset_usernames (username_id, asset_id) SELECT ?, id FROM assets"
            " WHERE id > ? ORDER BY id LIMIT ?",
            (newer, max(older_files), len(older_files)),
        )
    guest = await _guest(database, "site", there)
    others = await _others(database, guest)
    await database.execute(_MOVE_USERNAME, (there, newer))
    assert await visibility_refill.next_page(database, _small())
    (begun,) = await database.fetch_all("SELECT after FROM visibility_filing")
    assert str(begun["after"]) > max(older_files)
    await database.execute(_MOVE_USERNAME, (there, older))
    await _paged(database, guest, others)
    assert older_files <= set(await _rows(database, guest))


async def test_a_told_username_given_no_site_files_every_file_of_the_guest_again(
    library: Library,
) -> None:
    _lib, database = library
    username, here, _there, files = await _username(database)
    guest = await _guest(database, "site", here)
    others = await _others(database, guest)
    await database.execute(_MOVE_USERNAME, (None, username))
    await _taken(database, guest, files)
    filed = await database.fetch_all("SELECT object_type, object_id FROM visibility_filing")
    assert [tuple(row) for row in filed] == [("global", "")]
    await _paged(database, guest, others)
    assert not files & set(await _rows(database, guest))


async def test_the_moved_site_going_while_its_files_are_filed_again_ends_exact(
    library: Library,
) -> None:
    _lib, database = library
    _username_id, site, _there, _files = await _username(database)
    parent = await _site(database, "shared-above")
    guest = await _guest(database, "site", parent)
    await database.execute(_MOVE_SITE, (parent, site))
    assert await visibility_refill.next_page(database, _small(60))
    await database.execute("DELETE FROM sites WHERE id = ?", (site,))
    assert await _over(database, guest) == []
    await _to_the_end(database)
    assert await _differences(database) == []
