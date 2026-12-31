# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large un-share or show is filed after its press, its files read through the thing. A file that
leaves the thing before its page, or a thing deleted with it, is decided all the same: what another
share shows comes back, and no page ever shows a file no share grants. The files are read ahead of
the pages, and the default covers they move are picked once, when the filing ends."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator, Sequence
from pathlib import Path

import pytest

from sift.kernel.access import (
    default_covers,
    schema,
    tables_held,
    visibility,
    visibility_deferred,
    visibility_due,
    visibility_refill,
)
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.fixtures import Actors, World
from sift.testing.library import hidden_row

Library = tuple[FixtureLibrary, Database, str, list[str]]

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, 'share', 0)"
)
#: More than a press decides in its write.
_FILES = visibility_deferred.DEFER_FROM + 600


@pytest.fixture
async def library(
    built_library: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    """A library, a guest shown none of it, and more of its files than a press decides."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(6_000, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    guest = new_id()
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'new-guest', 'x', 'guest', 0)",
        (guest,),
    )
    rows = await database.fetch_all("SELECT id FROM assets ORDER BY id DESC LIMIT ?", (_FILES,))
    try:
        yield lib, database, guest, sorted(str(row["id"]) for row in rows)
    finally:
        await database.close()


@pytest.fixture
def heard() -> Iterator[list[StatementRun]]:
    """Every statement run, on a database opened after this: ask for it before the library."""
    runs: list[StatementRun] = []
    statement_budget().heard = runs
    try:
        yield runs
    finally:
        statement_budget().heard = None


async def _tag_of(database: Database, files: Sequence[str], name: str = "many") -> str:
    tag = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
            (tag, name, name),
        )
        await connection.executemany(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", [(f, tag) for f in files]
        )
    return tag


async def _collection_of(
    database: Database, owner: str, files: Sequence[str], name: str = "shelf"
) -> str:
    shelf = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, 0)",
            (shelf, name, owner),
        )
        await connection.executemany(
            "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
            [(shelf, one) for one in files],
        )
    return shelf


async def _pressed(database: Database, statement: str, values: tuple[object, ...]) -> None:
    async with database.write() as connection:
        await connection.execute(visibility_deferred.MAY_DEFER)
        await connection.execute(statement, values)
        await connection.execute(visibility_deferred.NO_DEFER)


async def _seen(database: Database, user: str, *, shown: bool = False) -> set[str]:
    rows = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND concealed <= ?",
        (user, 0 if shown else 1),
    )
    return {str(row["asset_id"]) for row in rows}


async def _settle(database: Database) -> None:
    while await visibility_refill.next_page(database):
        pass


async def _wrong(database: Database) -> set[str]:
    async with database.write() as connection:
        return {what for what, *_ in await visibility.differences(connection)}


async def _paged(
    database: Database, user: str = "", most: set[str] | None = None, *, by: int = 0
) -> None:
    """Every page, `by` files each where given; after each the user sees no file outside `most`,
    and the stored answers are whole after the last."""
    while await visibility_refill.next_page(database, _in_pages_of(by) if by else None):
        if most is not None:
            extra = await _seen(database, user, shown=True) - most
            assert extra == set(), "a page shows a file no share grants"
    assert await _wrong(database) == set()


def _in_pages_of(size: int) -> visibility_refill.Paced:
    paced = visibility_refill.Paced.largest()
    paced.filing = PagePacer(size, most=size, least=size)
    return paced


async def _shared_twice(library: Library) -> tuple[str, str, set[str], set[str]]:
    """A tag of many files shared with the guest, and a Collection of half of them shared too: the
    tag, its grant, the files the Collection shows, and those the tag alone does."""
    lib, database, guest, files = library
    both, alone = set(files[::2]), set(files[1::2])
    tag = await _tag_of(database, files)
    shelf = await _collection_of(database, lib.admin, sorted(both))
    await database.execute(_GRANT, (new_id(), "collection", shelf, guest))
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "tag", tag, guest))
    await _settle(database)
    assert await _seen(database, guest) == both | alone
    return tag, grant, both, alone


async def test_a_tag_deleted_before_the_pages_leaves_what_another_share_shows(
    library: Library,
) -> None:
    _lib, database, guest, _files = library
    tag, grant, both, alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    assert not (both | alone) & await _seen(database, guest)
    await database.execute("DELETE FROM tags WHERE id = ?", (tag,))
    await _paged(database, guest, both)
    assert await _seen(database, guest) == both


async def test_a_tag_deleted_part_way_leaves_what_another_share_shows(library: Library) -> None:
    _lib, database, guest, _files = library
    tag, grant, both, _alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    for _page in range(2):
        assert await visibility_refill.next_page(database)
    reached = await database.fetch_one("SELECT after FROM visibility_filing")
    await database.execute("DELETE FROM tags WHERE id = ?", (tag,))
    filing = await database.fetch_all("SELECT object_type, after FROM visibility_filing")
    assert reached is not None
    assert [tuple(row) for row in filing] == [("global", reached["after"])], "never started over"
    await _paged(database, guest, both)
    assert await _seen(database, guest) == both


async def test_one_file_taken_off_the_tag_before_its_page_is_decided(library: Library) -> None:
    _lib, database, guest, _files = library
    tag, grant, both, alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    for one in (max(both), max(alone)):
        await database.execute(
            "DELETE FROM asset_tags WHERE tag_id = ? AND asset_id = ?", (tag, one)
        )
    await _paged(database, guest, both)
    assert await _seen(database, guest) == both


async def _filing(database: Database) -> list[tuple[str, str]]:
    rows = await database.fetch_all("SELECT object_type, object_id FROM visibility_filing")
    return [(str(row["object_type"]), str(row["object_id"])) for row in rows]


async def test_a_file_taken_off_the_tag_is_decided_by_the_write_that_takes_it(
    heard: list[StatementRun], library: Library
) -> None:
    """The share is gone, so the tag names nobody: the filing alone would have read the file."""
    _lib, database, guest, _files = library
    tag, grant, both, alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    taken = "DELETE FROM asset_tags WHERE tag_id = ? AND asset_id = ?"
    for one in (max(both), max(alone)):
        heard.clear()
        await database.execute(taken, (tag, one))
        assert sum("visibility_step_decide" in run.sql for run in heard) == 1, "once a write"
    assert await _seen(database, guest) == {max(both)}
    assert await _filing(database) == [("tag", tag)]
    await _paged(database, guest, both)
    assert await _seen(database, guest) == both


_COUNTED = (
    "SELECT (SELECT COUNT(*) FROM viewer_assets WHERE user_id = ?1) AS n,"
    " (SELECT COALESCE(SUM(permitted), 0) FROM viewer_stats WHERE user_id = ?1) AS kept"
)


async def test_a_share_beside_steady_writes_takes_the_pages_it_takes_alone(
    library: Library,
) -> None:
    """A write to one file between every two pages: the share still reads its own files alone, and
    no count is ever above the files the guest is shown."""
    _lib, database, guest, files = library
    tag = await _tag_of(database, files)
    await _pressed(database, _GRANT, (new_id(), "tag", tag, guest))
    paced, pages = _in_pages_of(500), 0
    while await _filing(database):
        await database.execute(
            "UPDATE assets SET width = COALESCE(width, 0) + 1, height = 5 WHERE id = ?",
            (files[-1 - pages],),
        )
        assert await _filing(database) == [("tag", tag)]
        assert await visibility_refill.next_page(database, paced)
        pages += 1
        assert await _seen(database, guest) <= set(files)
        row = await database.fetch_one(_COUNTED, (guest,))
        assert row is not None and row["kept"] <= row["n"]
    assert await _seen(database, guest) == set(files)
    assert pages == len(files) // 500 + 2, "one page for the files over, one for the covers"
    await _paged(database)


async def test_a_file_taken_off_the_tag_with_every_user_refilling_is_decided(
    library: Library,
) -> None:
    """A User past their refill has no pair recorded, so the write cannot name its files."""
    _lib, database, guest, _files = library
    tag, grant, both, _alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO visibility_step_refill (user_id) SELECT id FROM users"
        )
    await database.execute(
        "DELETE FROM asset_tags WHERE tag_id = ? AND asset_id = ?", (tag, max(both))
    )
    await _paged(database, guest, both)
    assert await _seen(database, guest) == both


async def _few(database: Database) -> int:
    """The most files a write decides for every User beside a filing."""
    users = await database.fetch_one("SELECT COUNT(*) AS n FROM users")
    assert users is not None and users["n"] > 1
    return (visibility_deferred.DEFER_FROM - 1) // int(users["n"])


_TAKEN = "DELETE FROM asset_tags WHERE tag_id = ? AND asset_id IN (SELECT value FROM json_each(?))"


async def test_only_as_many_files_as_a_press_decides_are_decided_by_the_write_that_takes_them(
    library: Library,
) -> None:
    """As many pairs as are filed after a press, every User's counted, file the library instead."""
    _lib, database, guest, _files = library
    tag, grant, both, _alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    few = await _few(database)
    last = sorted(both)[-2 * few - 1 :]
    await database.execute(_TAKEN, (tag, json.dumps(last[:few])))
    assert await _seen(database, guest) == set(last[:few])
    assert await _filing(database) == [("tag", tag)]
    await database.execute(_TAKEN, (tag, json.dumps(last[few:])))
    assert await _filing(database) == [("global", "")]
    await _paged(database, guest, both)
    assert await _seen(database, guest) == both


async def test_files_no_write_took_leave_the_filing_as_it_is_however_many(
    library: Library,
) -> None:
    """The members an earlier write left owed are not this write's, and a hide takes no file."""
    lib, database, _guest, files = library
    tag, grant, _both, _alone = await _shared_twice(library)
    hidden = await _tag_of(database, files[:3_000], "hidden")
    await _settle(database)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    await database.execute(*hidden_row("tag", hidden, lib.admin))
    assert await _filing(database) == [("tag", tag)]
    wider = "UPDATE assets SET width = 7, height = 5 WHERE id IN (SELECT value FROM json_each(?))"
    few = await _few(database)
    for at in range(0, 3 * few, few):
        await database.execute(wider, (json.dumps(files[at : at + few]),))
        assert await _filing(database) == [("tag", tag)]
    left = await database.fetch_one(
        "SELECT COUNT(DISTINCT asset_id) AS n FROM visibility_members"
        " JOIN visibility_owed USING (asset_id) WHERE owed = 1"
    )
    assert left is not None and left["n"] > few, "more than the last write's own"


@pytest.mark.parametrize("shown_first", [True, False])
async def test_a_person_deleted_before_a_show_is_paged_leaves_none_held_back(
    library: Library, shown_first: bool
) -> None:
    """A show is filed the same way, and so is the end of a hide with its person: a file left
    behind would stay in Hidden for good."""
    lib, database, _guest, files = library
    person = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Ysolde Farrow', 0)", (person,)
        )
        await connection.executemany(
            "INSERT OR IGNORE INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, 0)",
            [(one, person) for one in files],
        )
    shown = await _seen(database, lib.admin, shown=True)
    await database.execute(*hidden_row("person", person, lib.admin))
    await _settle(database)
    assert not set(files) & await _seen(database, lib.admin, shown=True)
    if shown_first:
        await database.execute(*hidden_row("person", person, lib.admin, hidden=False))
    await database.execute("DELETE FROM people WHERE id = ?", (person,))
    await _paged(database)
    assert await _seen(database, lib.admin, shown=True) == shown


async def test_a_username_moved_off_an_unshared_site_before_its_pages_is_decided(
    library: Library,
) -> None:
    """Nobody is told of the move, since the share is gone: the filing alone knew the files."""
    lib, database, guest, files = library
    half = files[::2]
    here, there, username = new_id(), new_id(), new_id()
    async with database.write() as connection:
        for site, name in ((here, "here"), (there, "there")):
            await connection.execute(
                "INSERT INTO sites (id, name, created_at) VALUES (?, ?, 0)", (site, name)
            )
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'both', 0)",
            (username, here),
        )
        await connection.executemany(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            [(one, username) for one in files],
        )
    shelf = await _collection_of(database, lib.admin, half)
    await database.execute(_GRANT, (new_id(), "collection", shelf, guest))
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "site", here, guest))
    await _settle(database)
    assert await _seen(database, guest) == set(files)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    await database.execute("UPDATE usernames SET site_id = ? WHERE id = ?", (there, username))
    await _paged(database, guest, set(half))
    assert await _seen(database, guest) == set(half)


async def test_a_write_that_takes_no_file_from_anything_leaves_the_filing_as_it_is(
    library: Library,
) -> None:
    lib, database, _guest, files = library
    tag, grant, _both, _alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    await database.execute(*hidden_row("asset", files[0], lib.admin))
    await database.execute("UPDATE users SET cache_stamp = cache_stamp + 1")
    filing = await database.fetch_all("SELECT object_type, object_id FROM visibility_filing")
    assert [tuple(row) for row in filing] == [("tag", tag)]


async def _shown_again(library: Library) -> list[str]:
    """A hidden tag of many files shown again, before its first page: and three people whose cover
    is a file hidden by itself too, with another of the tag's files to pick once it is back."""
    lib, database, _guest, files = library
    tag, people = await _tag_of(database, files), [new_id() for _ in range(3)]
    await database.execute(*hidden_row("tag", tag, lib.admin))
    await _settle(database)
    pictures = await _pictures(database, files)
    async with database.write() as connection:
        for at, person in enumerate(people):
            await connection.execute(
                "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
                (person, f"Ysolde Farrow {at}"),
            )
            await connection.executemany(
                "INSERT INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, ?)",
                [(pictures[2 * at], person, 1), (pictures[2 * at + 1], person, 2)],
            )
            await connection.execute(*hidden_row("asset", pictures[2 * at], lib.admin))
    await _settle(database)
    await database.execute(*hidden_row("tag", tag, lib.admin, hidden=False))
    return people


async def _pictures(database: Database, files: Sequence[str]) -> list[str]:
    rows = await database.fetch_all(
        "SELECT a.id FROM assets a JOIN asset_locations l ON l.asset_id = a.id"
        " AND l.status = 'present' WHERE a.media_type = 'image' AND a.id IN"
        " (SELECT value FROM json_each(?)) GROUP BY a.id ORDER BY a.id",
        (json.dumps(list(files)),),
    )
    return [str(row["id"]) for row in rows]


async def test_a_filing_reads_its_files_twice_however_many_pages_it_takes(
    heard: list[StatementRun], library: Library
) -> None:
    """The first page by itself, then every other file ahead of the pages."""
    _lib, database, _guest, _files = library
    await _shown_again(library)
    paced, pages = _in_pages_of(200), 0
    heard.clear()
    while await database.fetch_one(visibility_deferred.NEXT_FILING) is not None:
        assert await visibility_refill.next_page(database, paced)
        pages += 1
    reads = [run for run in heard if "WHERE tag_id = :object" in run.sql]
    assert pages > 10 and len(reads) == 2


async def test_files_read_ahead_in_parts_file_every_one(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visibility_refill, "READ_AHEAD", 450)
    _lib, database, _guest, _files = library
    await _shown_again(library)
    await _paged(database, by=200)


async def test_a_filing_started_again_reads_its_files_again(
    heard: list[StatementRun], library: Library
) -> None:
    """What was read ahead for the first press is let go by the next one."""
    _lib, database, guest, _files = library
    tag, grant, _both, _alone = await _shared_twice(library)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    paced = _in_pages_of(200)
    for _page in range(3):
        assert await visibility_refill.next_page(database, paced)
    await _pressed(database, _GRANT, (grant, "tag", tag, guest))
    heard.clear()
    for _page in range(2):
        assert await visibility_refill.next_page(database, paced)
    assert len([run for run in heard if "WHERE tag_id = :object" in run.sql]) == 2


async def test_a_file_put_under_a_tag_hidden_and_shown_part_way_is_shown(
    library: Library,
) -> None:
    lib, database, _guest, files = library
    late = files[len(files) // 2]
    tag = await _tag_of(database, [one for one in files if one != late])
    await database.execute(*hidden_row("tag", tag, lib.admin))
    await _settle(database)
    await database.execute(*hidden_row("tag", tag, lib.admin, hidden=False))
    paced = _in_pages_of(200)
    for _page in range(3):
        assert await visibility_refill.next_page(database, paced)
    await database.execute(*hidden_row("tag", tag, lib.admin))
    await database.execute("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (late, tag))
    assert late not in await _seen(database, lib.admin, shown=True)
    await database.execute(*hidden_row("tag", tag, lib.admin, hidden=False))
    await _paged(database, by=200)
    assert late in await _seen(database, lib.admin, shown=True)


async def test_a_show_picks_covers_once_when_its_filing_ends(
    heard: list[StatementRun], library: Library
) -> None:
    """No page walks a person's files for a cover; the end does, and leaves nothing to pick."""
    _lib, database, _guest, _files = library
    await _shown_again(library)
    paced, picked = _in_pages_of(200), list[int]()
    while await database.fetch_one(visibility_deferred.NEXT_FILING) is not None:
        heard.clear()
        assert await visibility_refill.next_page(database, paced)
        picked.append(sum("UPDATE people SET cover_asset_id" in run.sql for run in heard))
    assert len(picked) > 10 and picked[-1] == 1 and set(picked[:-1]) == {0}
    assert await default_covers.due(database) == []
    await _paged(database)


@pytest.mark.parametrize("start", [False, True])
async def test_covers_are_picked_a_few_a_write_also_after_a_start(
    library: Library, start: bool
) -> None:
    _lib, database, _guest, _files = library
    people = await _shown_again(library)
    paced = visibility_refill.Paced.largest()
    paced.covers = PagePacer(1, most=1, least=1)
    while (row := await database.fetch_one("SELECT after FROM visibility_filing")) is not None:
        if row["after"] == visibility_deferred.FILES_DONE:
            break
        assert await visibility_refill.next_page(database, paced)
    due = await default_covers.due(database)
    assert set(due) >= {("person", person) for person in people}
    if start:
        async with database.write() as connection:
            await visibility.keep_true(connection)
        # Left to the pages, as they stood.
        assert await default_covers.due(database) == due
    for left in range(len(due) - 1, -1, -1):
        assert await visibility_refill.next_page(database, paced)
        assert len(await default_covers.due(database)) == left
    assert await database.fetch_all("SELECT 1 FROM visibility_filing") == []
    assert await default_covers.due(database) == []
    await _paged(database)


async def _carried(database: Database, person: str, *files: str) -> None:
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Ysolde Farrow', 0)", (person,)
        )
        await connection.executemany(
            "INSERT INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, ?)",
            [(one, person, at) for at, one in enumerate(files)],
        )


async def test_a_cover_a_write_puts_in_hidden_beside_a_filing_is_picked_again_by_that_write(
    library: Library,
) -> None:
    lib, database, guest, files = library
    first, second = (await _pictures(database, files))[:2]
    _tag, grant, _both, _alone = await _shared_twice(library)
    shelf = await _collection_of(database, lib.admin, [first, second], "also")
    await database.execute(_GRANT, (new_id(), "collection", shelf, guest))
    await database.execute(*hidden_row("asset", first, guest))
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    person = new_id()
    await _carried(database, person, first, second)
    assert first in await _seen(database, guest)
    row = await database.fetch_one(
        "SELECT cover_asset_id AS id FROM people WHERE id = ?", (person,)
    )
    assert row is not None and row["id"] == second


async def test_a_cover_a_page_puts_in_hidden_is_picked_again_by_that_page(
    library: Library,
) -> None:
    """A guest's own Hidden comes back with their files: a cover on one of them never waits."""
    lib, database, guest, files = library
    pictures = await _pictures(database, files)
    person, first, second = new_id(), pictures[0], pictures[1]
    tag = await _tag_of(database, files)
    shelf = await _collection_of(database, lib.admin, files)
    await database.execute(_GRANT, (new_id(), "collection", shelf, guest))
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "tag", tag, guest))
    await _settle(database)
    await _carried(database, person, first, second)
    await database.execute(*hidden_row("asset", first, guest))
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    await database.execute(
        "UPDATE people SET cover_asset_id = ?1, cover_by_default = ?1 WHERE id = ?2",
        (first, person),
    )
    cover = "SELECT cover_asset_id AS id FROM people WHERE id = ?"
    was = await database.fetch_one(cover, (person,))
    assert was is not None and was["id"] == first, "in nobody's Hidden until its page"
    while first not in await _seen(database, guest):
        assert await visibility_refill.next_page(database, _in_pages_of(200))
    now = await database.fetch_one(cover, (person,))
    assert now is not None and now["id"] == second


async def test_a_cover_is_picked_beside_a_filing_before_the_step_that_adds_the_move_table(
    temp_db: Database, actors: Actors, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The catalog's step runs first and picks covers, which decides what a filing under way may
    have lost: a library from before the table of moves has none to read, and the filing goes on."""
    # Or the pages this write starts may finish the filing before it is read.
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    await temp_db.execute("UPDATE assets SET media_type = 'image'")
    async with temp_db.write() as connection:
        for statement in default_covers.drop_triggers():
            await connection.execute(statement)
        await connection.execute("UPDATE people SET cover_asset_id = NULL")
        await connection.execute(
            "INSERT INTO visibility_filing (user_id, object_type, object_id) VALUES (?, 'tag', ?)",
            (actors.guest.id, world.tag),
        )
        await visibility._drop_triggers(connection)
        await visibility_due.write_views(connection, ())
        await connection.execute("DROP TABLE visibility_move")
        tables_held.forget(connection)
        await connection.execute("ALTER TABLE collection_items ADD COLUMN position INTEGER")
        await schema.initialize_catalog(connection, 90)
        await visibility.initialize(connection, 36)
        await visibility.keep_true(connection)
    row = await temp_db.fetch_one("SELECT cover_asset_id FROM people WHERE id = ?", (world.person,))
    assert row is not None and row["cover_asset_id"] is not None
    assert await temp_db.fetch_one(visibility_deferred.NEXT_FILING) is not None
    await _paged(temp_db)


async def test_what_a_stop_left_part_taken_is_taken_to_its_end_before_anything_is_served(
    temp_db: Database, actors: Actors, world: World
) -> None:
    """A narrowing with a stop left halfway through: taken the rest of the way at the next start,
    so nobody is shown files its press already took from them."""
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO visibility_filing (user_id, object_type, object_id, takes)"
            " VALUES (?, 'tag', ?, 1)",
            (actors.guest.id, world.tag),
        )
        await visibility_deferred.take_the_rest(connection)
    assert await temp_db.fetch_one(visibility_deferred.NEXT_TAKING) is None
