# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files given to and taken from a tag somebody is shared, kept from or hides while the pages behind
a press are half through a User's files, some of the files on each side of the page reached: who is
shown each file is right in the write itself, and every count is once the pages are through."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import visibility, visibility_refill
from sift.kernel.db import Database
from sift.testing import counts_read
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.fixtures import hide

Library = tuple[FixtureLibrary, Database]

_LARGEST_ROOT = (
    "SELECT root_id AS id FROM asset_locations GROUP BY root_id"
    " ORDER BY COUNT(DISTINCT asset_id) DESC LIMIT 1"
)
_REFILLED_TO = "SELECT after AS at FROM visibility_refill WHERE after <> ''"
_FOLDED_TO = "SELECT MIN(asset_id) AS at FROM visibility_owed WHERE owed = 1"
_ANY_OWED = "SELECT 1 FROM visibility_owed WHERE owed = 1 AND asset_id = ?"
# The admin's files the guest is neither shown nor kept from, so the tag alone decides them.
_NOT_THE_GUESTS = (
    "SELECT v.asset_id AS id FROM viewer_assets v WHERE v.user_id = :admin AND NOT EXISTS"
    " (SELECT 1 FROM viewer_assets g WHERE g.user_id = :guest AND g.asset_id = v.asset_id)"
    " AND NOT EXISTS (SELECT 1 FROM asset_locations l"
    " JOIN folder_ancestry an ON an.folder_id = l.folder_id JOIN acl_grants r"
    " ON r.object_type = 'folder' AND r.object_id = an.ancestor_id AND r.effect = 'restrict'"
    " WHERE l.asset_id = v.asset_id AND r.subject_user_id = :guest)"
    " ORDER BY v.asset_id"
)
_ANSWERS = "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ?"
_TAG = "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)"
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, 'tag', ?, ?, ?, 0)"
)
_FILE = "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)"
_UNFILE = "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?"
#: What `differences` says of a file's answer, beside what it says of a count.


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        yield lib, database
    finally:
        await database.close()


async def _half_owed(lib: FixtureLibrary, database: Database) -> str:
    """A large hide of the admin's, its first page folded."""
    root = await database.fetch_one(_LARGEST_ROOT)
    assert root is not None
    await hide(database, "root", str(root["id"]), lib.admin)
    assert await visibility_refill.next_page(database)
    reached = await database.fetch_one(_FOLDED_TO)
    assert reached is not None and reached["at"] is not None
    return str(reached["at"])


async def _half_refilled(lib: FixtureLibrary, database: Database) -> str:
    """An admin made a guest and an admin again, counted from nothing as far as one page."""
    for role in ("guest", "admin"):
        await database.execute("UPDATE users SET role = ? WHERE id = ?", (role, lib.admin))
    reached = None
    while reached is None:
        assert await visibility_refill.next_page(database)
        reached = await database.fetch_one(_REFILLED_TO)
    return str(reached["at"])


async def _answers(database: Database, user: str, files: list[str]) -> dict[str, int]:
    held = {str(row[0]): int(row[1]) for row in await database.fetch_all(_ANSWERS, (user,))}
    return {one: held[one] for one in files if one in held}


async def _differences(database: Database) -> list[tuple[str, str, str | None, int | None]]:
    async with database.write() as connection:
        return await visibility.differences(connection)


async def _answers_are_true(database: Database, said: str) -> None:
    """For every file, the answer each User has is the one the rules give it, whatever a count says."""
    async with database.write() as connection:
        wrong = await visibility.row_differences(connection)
    assert wrong == [], f"{said}: {wrong[:6]}"


@pytest.mark.parametrize("behind", ["owed", "refilled"])
async def test_a_filing_on_both_sides_of_the_page_reached_shows_each_file_to_whom_it_should(
    library: Library, behind: str
) -> None:
    lib, database = library
    # The one guest the large folder is not shared with.
    guest = lib.guests[-1]
    at = await (_half_owed if behind == "owed" else _half_refilled)(lib, database)
    theirs_of = {"guest": guest, "admin": lib.admin}
    theirs = [str(row["id"]) for row in await database.fetch_all(_NOT_THE_GUESTS, theirs_of)]
    files = [one for one in theirs if one < at][-3:] + [one for one in theirs if one > at][:3]
    assert len(files) == 6 and files[2] < at < files[3]
    if behind == "owed":
        # The page reached is between them: none of the first three waits, and one after does.
        assert not [one for one in files[:3] if await database.fetch_one(_ANY_OWED, (one,))]
        assert [one for one in files[3:] if await database.fetch_one(_ANY_OWED, (one,))]
    kept = [files[1], files[2], files[4], files[5]]
    held_before = await _answers(database, lib.admin, files)
    assert set(held_before) == set(files)
    for number, how in enumerate(("share", "restrict", "hidden")):
        tag = f"TAG{number:023d}"
        await database.execute(_TAG, (tag, how, how))
        if how == "hidden":
            await hide(database, "tag", tag, lib.admin)
        else:
            await database.execute(_GRANT, (f"GRANT{number:021d}", tag, guest, how))
        async with database.write() as connection:
            for one in files:
                await connection.execute(_FILE, (one, tag))
        filed = await _answers(database, guest, files)
        assert set(filed) == (set(files) if how == "share" else set())
        async with database.write() as connection:
            for one in (files[0], files[3]):
                await connection.execute(_UNFILE, (one, tag))
        shown = await _answers(database, guest, files)
        assert set(shown) == (set(kept) if how == "share" else set())
        await _answers_are_true(database, how)
        if behind == "owed":
            assert await counts_read.apart(database, lib.admin) == {}
        assert await counts_read.apart(database, guest) == {}
    held = await _answers(database, lib.admin, files)
    assert held == held_before | dict.fromkeys(kept, 1)
    pages = 0
    while await visibility_refill.next_page(database):
        pages += 1
        if behind == "owed" and pages % 5 == 1:
            assert await counts_read.apart(database, lib.admin) == {}, f"after page {pages}"
    assert pages >= 2
    assert await _answers(database, guest, files) == shown
    assert await _differences(database) == []
