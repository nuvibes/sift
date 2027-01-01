# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press that shows a User less across many files settles their rows immediately and refills their
counts after it, a page at a time: after every page each count kept for them is at most a fresh
count and counts nothing they may not see, and after the last the stored answers equal fresh ones.
A press that shows them more files its rows after it the same way, seeing less until done."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import (
    visibility,
    visibility_by_media,
    visibility_deferred,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.visibility_kinds import _every_kind_joined
from sift.kernel.access.visibility_tables import _ENTITY_COUNT_ROWS_ONE, _USER_SCOPE, _filled
from sift.kernel.db import Database, Row, StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary, fixture_library
from sift.testing.library import hidden_row

_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)
_ADD_USER = (
    "INSERT INTO users (id, username, password_hash, role, created_at) VALUES (?, ?, 'x', ?, 0)"
)
_LARGEST_ROOT = (
    "SELECT root_id AS id FROM asset_locations GROUP BY root_id"
    " ORDER BY COUNT(DISTINCT asset_id) DESC LIMIT 1"
)

Library = tuple[FixtureLibrary, Database]


@pytest.fixture
async def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Library]:
    """A library past the size from which a press of many files defers, the pages driven here."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    # About 4,250 files in one folder: added up in batches, and some left for the fold.
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.6)
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield lib, database
    finally:
        await database.close()


def _fresh_rows() -> str:
    return _filled(
        _every_kind_joined(_ENTITY_COUNT_ROWS_ONE, visibility.counted()),
        SCOPE=_filled(_USER_SCOPE, USER=":user"),
    )


async def _kept(database: Database, user: str) -> list[Row]:
    """Each count of a thing as this User is told it: the table's own while nobody is owed."""
    if await database.fetch_one("SELECT 1 FROM visibility_owing") is None:
        return await database.fetch_all(
            "SELECT kind, object_id, permitted, concealed FROM viewer_entity_counts"
            " WHERE user_id = ?",
            (user,),
        )
    found = []
    for one in visibility.counted():
        kind = splice("'{{KIND}}'", KIND=one.kind)
        kept = kept_counts(CountsOf.THING, *FILES, reader=":user", kind=kind)
        found += await database.fetch_all(
            splice(
                "SELECT kind, object_id, permitted, concealed FROM {{KEPT}}"
                " WHERE user_id = :user AND kind = {{KIND}}",
                KEPT=kept,
                KIND=kind,
            ),
            {"user": user},
        )
    return found


class Fresh:
    """A user's counts, counted again only once their rows have changed. For a run of pages, which
    write nothing else a count is made from; a test's own write starts another."""

    def __init__(self) -> None:
        self._rows: dict[str, int] | None = None
        self._counts: dict[tuple[str, str], tuple[int, int]] = {}

    async def of(self, database: Database, user: str) -> dict[tuple[str, str], tuple[int, int]]:
        rows = await _rows(database, user)
        if rows != self._rows:
            counts = await database.fetch_all(_fresh_rows(), {"user": user})
            self._counts = {
                (str(row[1]), str(row[2])): (int(row[3]), int(row[4])) for row in counts
            }
            self._rows = rows
        return self._counts


async def _over(database: Database, user: str, kept: Fresh | None = None) -> list[str]:
    """Each count kept for `user` above a fresh count of their rows, files or shown, or kept where
    a fresh count has none, and their total likewise."""
    fresh = await (kept or Fresh()).of(database, user)
    over = []
    for row in await _kept(database, user):
        files, held = fresh.get((str(row["kind"]), str(row["object_id"])), (0, 0))
        permitted, concealed = int(row["permitted"]), int(row["concealed"])
        if permitted > files or permitted - concealed > files - held:
            over.append(f"{row['kind']}/{row['object_id']}: {permitted}/{concealed}")
    total = kept_counts(CountsOf.LIBRARY, "permitted", reader=":user")
    stats = await database.fetch_one(
        splice(
            "SELECT s.permitted - (SELECT COUNT(*) FROM viewer_assets v"
            " WHERE v.user_id = s.user_id) AS more FROM {{KEPT}} s WHERE s.user_id = :user",
            KEPT=total,
        ),
        {"user": user},
    )
    if stats is not None and stats["more"] > 0:
        over.append("total")
    return over


async def _wrong(database: Database) -> list[tuple[str, str, str | None, int | None]]:
    async with database.write() as connection:
        return await visibility.differences(connection)


async def _rows_wrong(database: Database) -> set[str]:
    """Of the stored rows alone: `missing`, `extra`, or neither. No count is read."""
    async with database.write() as connection:
        return {what for what, *_ in await visibility.row_differences(connection)}


async def _paged(database: Database, user: str) -> int:
    """Every page owed, one write each, the User's counts checked after every one."""
    pages, fresh = 0, Fresh()
    while await visibility_refill.next_page(database):
        pages += 1
        assert await _over(database, user, fresh) == [], f"more than fresh after page {pages}"
    return pages


async def _pressed(database: Database, statement: str, values: tuple[object, ...]) -> None:
    async with database.write() as connection:
        await connection.execute(visibility_deferred.MAY_DEFER)
        await connection.execute(statement, values)
        await connection.execute(visibility_deferred.NO_DEFER)


async def _rows(database: Database, user: str) -> dict[str, int]:
    found = await database.fetch_all(
        "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ?", (user,)
    )
    return {str(row["asset_id"]): int(row["concealed"]) for row in found}


async def _root_files(database: Database, root: str) -> set[str]:
    found = await database.fetch_all(
        "SELECT DISTINCT asset_id FROM asset_locations WHERE root_id = ?", (root,)
    )
    return {str(row["asset_id"]) for row in found}


async def test_a_large_hide_holds_back_at_once_and_keeps_the_counts(
    library: Library,
) -> None:
    lib, database = library
    root = await database.fetch_one(_LARGEST_ROOT)
    assert root is not None
    files = await _root_files(database, str(root["id"]))
    assert len(files) >= visibility_deferred.DEFER_FROM
    await database.execute(*hidden_row("root", str(root["id"]), lib.admin))
    # Immediately: every row of the root's files held back, and every count of the admin's kept.
    rows = await _rows(database, lib.admin)
    assert {rows[one] for one in files if one in rows} == {1}
    assert not await database.fetch_all("SELECT 1 FROM visibility_refill")
    assert not {"missing", "extra"} & await _rows_wrong(database)
    assert await _paged(database, lib.admin) >= 2
    assert await _wrong(database) == []
    # Shown again: filed after the press, held back until each page decides it.
    await database.execute(*hidden_row("root", str(root["id"]), lib.admin, hidden=False))
    assert await database.fetch_one(visibility_deferred.NEXT_FILING) is not None
    assert await _paged(database, lib.admin) >= 2
    assert await _wrong(database) == []


async def test_pages_sized_by_their_hold_refill_and_file_to_exact(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run's pages start at one file and are sized by what each held the writer for, never past
    the largest of their kind; a hide and a show still end exact."""
    monkeypatch.setattr(visibility_refill, "FIRST_PAGE", 1)
    lib, database = library
    root = await database.fetch_one(_LARGEST_ROOT)
    assert root is not None
    for hidden in (True, False):
        await database.execute(*hidden_row("root", str(root["id"]), lib.admin, hidden=hidden))
        paced = visibility_refill.Paced()
        sizes: list[int] = []
        while await visibility_refill.next_page(database, paced):
            sizes.append(max(paced.filing.size, paced.refill.size, paced.fold.size))
            assert paced.pause > 0
        assert len(sizes) >= 3 and len(set(sizes)) >= 2, "each page sized by the last one's hold"
        assert max(sizes) <= max(visibility_deferred.FILING_PAGE, visibility_settled.OWED_FOLD_PAGE)
        assert await _wrong(database) == []


def test_largest_pages_hold_their_size_whatever_they_held() -> None:
    paced = visibility_refill.Paced.largest()
    for pacer in (paced.filing, paced.refill, paced.fold):
        pacer.held(10_000.0)
    assert paced.filing.size == visibility_deferred.FILING_PAGE
    assert paced.refill.size == paced.fold.size == visibility_settled.OWED_FOLD_PAGE


async def test_a_large_person_or_root_hidden_and_shown_ends_exact(library: Library) -> None:
    lib, database = library
    person = await database.fetch_one(
        "SELECT person_id AS id FROM asset_people GROUP BY person_id ORDER BY COUNT(*) DESC LIMIT 1"
    )
    root = await database.fetch_one(_LARGEST_ROOT)
    assert person is not None and root is not None
    guest = lib.guests[0]
    for kind, thing, user in (
        ("person", str(person["id"]), lib.admin),
        ("person", str(person["id"]), guest),
        ("root", str(root["id"]), guest),
    ):
        await database.execute(*hidden_row(kind, thing, user))
        await _paged(database, user)
        assert await _wrong(database) == [], (kind, user)
        await database.execute(*hidden_row(kind, thing, user, hidden=False))
        await _paged(database, user)
        assert await _wrong(database) == [], (kind, user)


async def test_a_role_given_and_taken_ends_exact_and_never_more(library: Library) -> None:
    lib, database = library
    guest = lib.guests[0]
    before = await _rows(database, guest)
    await database.execute("UPDATE users SET role = 'admin' WHERE id = ?", (guest,))
    # Given: nothing more immediately, every file filed after the press.
    assert await _rows(database, guest) == before
    assert await _paged(database, guest) >= 2
    assert await _wrong(database) == []
    await database.execute("UPDATE users SET role = 'guest' WHERE id = ?", (guest,))
    # Taken: no row and no count immediately; what the grants show filed back.
    assert await _rows(database, guest) == {}
    assert (
        await database.fetch_all("SELECT 1 FROM viewer_entity_counts WHERE user_id = ?", (guest,))
        == []
    )
    await _paged(database, guest)
    assert await _rows(database, guest) == before
    assert await _wrong(database) == []


async def test_a_user_added_and_removed_is_exact_at_once(library: Library) -> None:
    lib, database = library
    guest, admin = new_id(), new_id()
    await database.execute(_ADD_USER, (guest, "late-guest", "guest"))
    # A new guest holds no grant, so sees nothing: exact in the press.
    assert await _rows(database, guest) == {}
    assert await _wrong(database) == []
    await database.execute(_ADD_USER, (admin, "late-admin", "admin"))
    assert await _paged(database, admin) >= 2
    assert len(await _rows(database, admin)) == lib.files
    assert await _wrong(database) == []
    for user in (guest, admin):
        await database.execute("DELETE FROM users WHERE id = ?", (user,))
        assert await _rows(database, user) == {}
    assert await _wrong(database) == []


async def test_a_whole_library_grant_files_and_refills(library: Library) -> None:
    lib, database = library
    guest = lib.guests[-1]
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "global", None, guest, "share"))
    assert await _paged(database, guest) >= 2
    assert await _wrong(database) == []
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    await _paged(database, guest)
    assert await _wrong(database) == []
    await _pressed(database, _GRANT, (grant, "global", None, guest, "restrict"))
    assert await _rows(database, guest) == {}
    await _paged(database, guest)
    assert await _rows(database, guest) == {}
    assert await _wrong(database) == []


async def test_a_write_during_a_refill_moves_no_count_past_it(library: Library) -> None:
    """A tag given to files on both sides of the refill's marker: the counted side moves immediately,
    the side past it is counted by the pages, and nothing ends counted twice."""
    lib, database = library
    # An admin made a guest and an admin again is filed, then counted, from nothing.
    for role in ("guest", "admin"):
        await database.execute("UPDATE users SET role = ? WHERE id = ?", (role, lib.admin))
    marker = None
    while marker is None or not marker["after"]:
        assert await visibility_refill.next_page(database)
        marker = await database.fetch_one("SELECT after FROM visibility_refill")
    below = await database.fetch_one(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND asset_id <= ? LIMIT 1",
        (lib.admin, marker["after"]),
    )
    above = await database.fetch_one(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND asset_id > ? LIMIT 1",
        (lib.admin, marker["after"]),
    )
    assert below is not None and above is not None
    tag = new_id()
    await database.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'mid', 'mid', 0)", (tag,)
    )
    for one in (below, above):
        await database.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (one["asset_id"], tag)
        )
    kept = await database.fetch_one(
        "SELECT permitted FROM viewer_entity_counts WHERE user_id = ? AND kind = 'tag'"
        " AND object_id = ?",
        (lib.admin, tag),
    )
    assert kept is not None and kept["permitted"] == 1
    await _paged(database, lib.admin)
    assert await _wrong(database) == []


@pytest.mark.parametrize("work", ["fill", "check"])
async def test_the_filter_panels_counts_wait_for_a_user_still_being_counted(
    library: Library, monkeypatch: pytest.MonkeyPatch, work: str
) -> None:
    """A folder renamed while a User's files are counted for the first time had the ones past the
    page reached counted twice; the start's check took that User's counts so far for a fault."""
    lib, database = library
    await database.after_boot_settled()
    monkeypatch.setattr(visibility_by_media, "OWED_PAUSE_SECONDS", 0.01)
    for role in ("guest", "admin"):
        await database.execute("UPDATE users SET role = ? WHERE id = ?", (role, lib.admin))
    marker = None
    while marker is None or not marker["after"]:
        assert await visibility_refill.next_page(database)
        marker = await database.fetch_one("SELECT after FROM visibility_refill")
    if work == "fill":
        await database.execute(visibility_by_media.COLUMN_STALED)
        await asyncio.sleep(0)
    behind = asyncio.create_task(
        visibility_by_media.fill_in_background(database)
        if work == "fill"
        else visibility_by_media.check_columns(database)
    )
    await asyncio.sleep(0.5)
    assert not behind.done()
    if work == "check":
        assert await visibility_by_media.columns_whole(database), "no count was called a fault"
    while await visibility_refill.next_page(database):
        pass
    await asyncio.wait_for(behind, 60)
    assert await visibility_by_media.columns_whole(database)
    assert await _wrong(database) == []


async def _press_steps(tmp_path: Path, files: int) -> list[int]:
    """The steps of three presses that show a User more of a library of `files` files: a role
    given, an admin added, a whole-library grant. Each is its filing, never its files."""
    lib = await fixture_library(files, 5, tmp_path / f"steps-{files}.sqlite3")
    database = Database(lib.path, readers=1)
    heard: list[StatementRun] = []
    # Steps are counted on a connection opened while the budget hears.
    statement_budget().heard = heard
    await database.connect()
    await database.initialize_schema()
    # What runs behind the start is no part of a press.
    await database.after_boot_settled()
    presses = (
        [("UPDATE users SET role = 'admin' WHERE id = ?", (lib.guests[0],))],
        [(_ADD_USER, (new_id(), "late-admin", "admin"))],
        [
            (visibility_deferred.MAY_DEFER, ()),
            (_GRANT, (new_id(), "global", None, lib.guests[-1], "share")),
            (visibility_deferred.NO_DEFER, ()),
        ],
    )
    steps = []
    try:
        for statements in presses:
            before = len(heard)
            async with database.write() as connection:
                for statement, values in statements:
                    # Module constants with their values bound: nothing from run time in the text.
                    # nosemgrep: sift-no-string-built-sql
                    await connection.execute(statement, values)
            steps.append(sum(run.steps for run in heard[before:]))
    finally:
        statement_budget().heard = None
        await database.close()
    return steps


async def test_a_press_that_shows_more_costs_the_same_in_a_larger_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    small = await _press_steps(tmp_path, 6_000)
    large = await _press_steps(tmp_path, 12_000)
    assert all(steps > 0 for steps in small)
    # Twice the library, the same press: within a quarter, where its files would double it.
    for few, more in zip(small, large, strict=True):
        assert more / few < 1.25, (small, large)


async def test_a_library_at_version_twenty_seven_gains_the_refill_without_a_rebuild(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE visibility_refill")
        # A stored answer a rebuild would put right: the step leaves it as it is.
        await connection.execute(
            "INSERT INTO viewer_stats (user_id, permitted) SELECT id, 7 FROM users LIMIT 1"
        )
        stats = await connection.execute_fetchall("SELECT user_id, permitted FROM viewer_stats")
        await visibility.initialize(connection, 27)
        present = {
            str(row[0])
            for row in await connection.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE type IN ('trigger', 'table')"
            )
        }
        assert {name for name, _table, _ddl in visibility.triggers()} <= present
        assert "visibility_refill" in present
        assert (
            await connection.execute_fetchall("SELECT user_id, permitted FROM viewer_stats")
            == stats
        )
