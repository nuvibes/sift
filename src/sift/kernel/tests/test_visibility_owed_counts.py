# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader who loses many files at once keeps their counts, and every read of them is exact from
the write that took the files to the last page behind it."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterable
from pathlib import Path

import pytest
import structlog

from sift.kernel.access import (
    Repository,
    Role,
    Viewer,
    visibility,
    visibility_by_media,
    visibility_deferred,
    visibility_hide_steps,
    visibility_made,
    visibility_owing,
    visibility_refill,
    visibility_settled,
)
from sift.kernel.access import visibility_triggers as vt
from sift.kernel.access.kept_counts import (
    FILED,
    FILES,
    SAID,
    CountsOf,
    any_shown,
    kept_counts,
    only_in_hidden,
    said_in_hidden,
    with_a_file,
)
from sift.kernel.access.visibility_owed_places import PLACES_OWED
from sift.kernel.access.visibility_tables import _CLEAR_PENDING, _filled
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.testing import counts_read
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.library import hidden_row

Library = tuple[FixtureLibrary, Database, str]

_ROOTS = (
    "SELECT root_id AS id FROM asset_locations GROUP BY root_id"
    " ORDER BY COUNT(DISTINCT asset_id) DESC"
)
_GRANT = (
    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)
_IN_ROOT = (
    "SELECT DISTINCT asset_id FROM asset_locations WHERE root_id = ? ORDER BY asset_id LIMIT ?"
)
_USERNAME_ON_FILES_IN_ROOT = (
    "INSERT OR IGNORE INTO asset_usernames (username_id, asset_id)"  # noqa: S608 (the statement above)
    f" SELECT ?, asset_id FROM ({_IN_ROOT})"
)
_COLUMNS = ("tags", "people", "sites", "collections", "photo_sets", "songs")


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    """A library with one library folder of more files than a press decides, the pages driven
    here."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = await _opened(lib.path)
    try:
        root = str((await database.fetch_all(_ROOTS))[0]["id"])
        files = await database.fetch_all(_IN_ROOT, (root, 100_000))
        assert len(files) >= visibility_deferred.DEFER_FROM, len(files)
        yield lib, database, root
    finally:
        await database.close()


async def _opened(path: Path) -> Database:
    database = Database(path, readers=2)
    await database.connect()
    await database.initialize_schema()
    return database


async def _owing(database: Database) -> set[str]:
    rows = await database.fetch_all("SELECT user_id FROM visibility_owing")
    return {str(row["user_id"]) for row in rows}


async def _exact(database: Database, *users: str, every_way: bool = False) -> None:
    for user in users:
        assert await counts_read.apart(database, user, every_way=every_way) == {}, user
        await _whole(database, user)
        await _places_agree(database, user)


_HAS = (
    "SELECT kind, object_id FROM {{THINGS}} WHERE user_id = :user AND permitted > 0"
    " AND kind IN (SELECT value FROM json_each(:kinds)){{MORE}}"
)
_ALL_HELD = " AND permitted <= concealed"
_ONE_BY_ONE = splice(
    "SELECT w.kind, w.object_id FROM viewer_entity_counts w WHERE w.user_id = :user"
    " AND EXISTS (SELECT 1 FROM {{THINGS}} c WHERE c.user_id = :user AND c.kind = w.kind"
    " AND c.object_id = w.object_id AND c.permitted > 0 AND c.permitted <= c.concealed)",
    THINGS=only_in_hidden(reader=":user", kind="w.kind", object_id="w.object_id"),
)


_SINGLE = (
    "SELECT w.kind, w.object_id, c.permitted <= c.concealed FROM viewer_entity_counts w"
    " JOIN {{SHOWN}} c ON c.user_id = w.user_id AND c.kind = w.kind AND c.object_id = w.object_id"
    " WHERE w.user_id = :user AND w.kind = '{{KIND}}' AND c.permitted > 0"
)


_PLACES = (
    "SELECT object_id, SUM(permitted) AS permitted, SUM(concealed) AS concealed"
    " FROM visibility_due_place WHERE user_id = :viewer GROUP BY object_id"
)


async def _whole(database: Database, user: str) -> None:
    """Which things are all in Hidden, and which have a file at all: asked of the files, as the
    counts say, in each way a statement asks."""

    async def those(table: str, kinds: Iterable[str], more: str = "") -> set[tuple[str, str]]:
        sql = splice(_HAS, THINGS=table, MORE=more)
        bound = {"user": user, "kinds": json.dumps(list(kinds))}
        return {(row[0], row[1]) for row in await database.fetch_all(sql, bound)}

    hidden, filed, told = set(), set(), set()
    for kind in FILED:
        named = splice("'{{KIND}}'", KIND=kind)
        counts = kept_counts(CountsOf.THING, *FILES, reader=":user", kind=named)
        filed |= await those(counts, [kind])
        hidden |= await those(counts, [kind], _ALL_HELD)
        told |= await those(only_in_hidden(reader=":user", kind=named), [kind], _ALL_HELD)
    assert told == hidden
    assert await those(only_in_hidden(reader=":user"), FILED, _ALL_HELD) == hidden
    assert await those(with_a_file(), FILED) == filed
    for one in ("person", "username", "site", "photo_set"):
        single = await database.fetch_all(
            splice(_SINGLE, KIND=one, SHOWN=any_shown(one, reader=":user")), {"user": user}
        )
        assert {(row[0], row[1]) for row in single} == {held for held in filed if held[0] == one}
        assert {(row[0], row[1]) for row in single if row[2]} == {
            held for held in hidden if held[0] == one
        }
    bound = {"viewer": user, "user": user, "reveal": 0, "kinds": json.dumps(SAID)}
    said = await database.fetch_all(splice(_HAS, THINGS=said_in_hidden(), MORE=_ALL_HELD), bound)
    assert {(row[0], row[1]) for row in said} == {held for held in hidden if held[0] in SAID}
    each = await database.fetch_all(_ONE_BY_ONE, {"user": user})
    assert {(row[0], row[1]) for row in each if row[0] in FILED} == hidden


async def _places_agree(database: Database, user: str) -> int:
    """A folder's name is owed the same by the view of its files as by the folders they are in."""
    whole = {
        str(row["object_id"]): (row["permitted"], row["concealed"])
        for row in await database.fetch_all(_PLACES, {"viewer": user})
    }
    told = {
        str(row["object_id"]): (row["permitted"], row["concealed"])
        for row in await database.fetch_all(PLACES_OWED, {"viewer": user})
    }
    assert told == whole
    return len(told)


async def _paged(database: Database, *users: str, most: int = 1_000, each: int = 1) -> int:
    """The pages, one write each, every read exact after each (or each `each`th)."""
    pages = 0
    while pages < most and await visibility_refill.next_page(database):
        pages += 1
        if pages % each == 0:
            await _exact(database, *users)
    return pages


async def _few_each(database: Database) -> None:
    """Every owing reader read from what is owed, whichever way its press chose."""
    await database.execute("UPDATE visibility_owing SET theirs = 0")


_HELD_BY = "SELECT permitted FROM viewer_stats WHERE user_id = ?"
_SAID_TO_HOLD = "UPDATE viewer_stats SET permitted = ? WHERE user_id = ?"
_READ_FROM = "SELECT theirs FROM visibility_owing WHERE user_id = ?"


@pytest.mark.parametrize(("times", "theirs"), [(1, 1), (2, 0)], ids=["all", "half"])
async def test_a_reader_is_read_from_their_files_where_a_hide_holds_all_of_them_back(
    library: Library, times: int, theirs: int
) -> None:
    """A file held back is still theirs: their files are the smaller read only where every one of
    them is owed. The counts are only told here what the reader holds, so nothing is read from
    them after."""
    lib, database, root = library
    hidden = await database.fetch_one(_SHOWN_IN_ROOT, (lib.admin, root))
    assert hidden is not None and hidden["n"] >= visibility_deferred.DEFER_FROM
    await database.execute(_SAID_TO_HOLD, (times * hidden["n"], lib.admin))
    await database.execute(*hidden_row("root", root, lib.admin))
    read = await database.fetch_one(_READ_FROM, (lib.admin,))
    assert read is not None and read["theirs"] == theirs


_SHOWN_IN_ROOT = (
    "SELECT COUNT(*) AS n FROM viewer_assets v WHERE v.user_id = ? AND v.concealed = 0"
    " AND v.asset_id IN (SELECT asset_id FROM asset_locations WHERE root_id = ?)"
)


async def _ends_true(database: Database) -> None:
    assert await _owing(database) == set()
    async with database.write() as connection:
        assert await visibility.differences(connection) == []


async def _pressed(database: Database, statement: str, values: tuple[object, ...]) -> None:
    """One write as the sharing press makes it: a caller that files what it defers."""
    async with database.write() as connection:
        await connection.execute(visibility_deferred.MAY_DEFER)
        await connection.execute(statement, values)
        await connection.execute(visibility_deferred.NO_DEFER)


async def _told(database: Database, viewer: Viewer, tmp: Path) -> dict[str, object]:
    """What the screens are told of this viewer's files, off the kept counts."""
    settings = Settings(data_dir=tmp / "data", cache_dir=tmp / "cache")
    repository = Repository(database, ContentStore(database, settings))
    columns = await repository.facet_columns(viewer, _COLUMNS, limit=200)
    return {
        "library": await repository.visible_counts(viewer),
        "words": await repository.words_stand_on(viewer),
        "tags": await repository.list_tags(viewer, limit=200),
        "named": await repository.facet_names_matched(viewer, "tags", "gone"),
        "people": await repository.known_people_page(viewer, limit=200),
        "groups": await repository.waiting_pile_page(viewer, "open", limit=50, offset=0),
        "group sizes": await repository.waiting_pile_sizes(viewer, "open", at_least=2),
        **columns,
    }


async def _named_apart(database: Database, root: str) -> str:
    """A tag, a waiting group of faces and nothing else, of files in the root alone."""
    tag, pile = new_id(), new_id()
    files = [str(row["asset_id"]) for row in await database.fetch_all(_IN_ROOT, (root, 12))]
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, name_sort, created_at)"
            " VALUES (?, 'gone with it', 'gone with it', 0)",
            (tag,),
        )
        await connection.execute(
            "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
            " VALUES (?, 'open', X'00', 1, 0, 0)",
            (pile,),
        )
        for one in files:
            await connection.execute(
                "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (one, tag)
            )
            await connection.execute(
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " pile_id, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, 0)",
                (new_id(), one, pile),
            )
    return tag


async def test_a_large_hide_reads_exact_at_every_page_and_tells_no_name_it_took(
    library: Library, tmp_path: Path
) -> None:
    lib, database, root = library
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    tag = await _named_apart(database, root)
    before = await _told(database, admin, tmp_path)
    assert "gone with it" in repr(before["tags"]) and "gone with it" in repr(before["named"])
    assert before["groups"] != ([], 0)

    await database.execute(*hidden_row("root", root, lib.admin))
    assert await _owing(database) == {lib.admin}
    hidden = await _told(database, admin, tmp_path)
    assert "gone with it" not in repr(hidden) and tag not in repr(hidden)
    assert hidden["groups"] == ([], 0) and hidden["group sizes"] == (0, 0)
    assert hidden["words"] != before["words"], "a list of words found before is not used again"
    await _exact(database, lib.admin, lib.guests[0], every_way=True)
    pages = await _paged(database, lib.admin, each=4)
    assert pages >= 6
    # No page changed what anybody is told: it was right from the press.
    assert await _told(database, admin, tmp_path) == hidden
    await _ends_true(database)


async def test_a_second_hide_and_a_show_of_part_meet_the_pages_of_the_first(
    library: Library,
) -> None:
    lib, database, root = library
    other = str((await database.fetch_all(_ROOTS))[1]["id"])
    await database.execute(*hidden_row("root", root, lib.admin))
    assert await _paged(database, lib.admin, most=2, each=2) == 2
    await database.execute(*hidden_row("root", other, lib.admin))
    await _exact(database, lib.admin)
    person = lib.person
    await database.execute(*hidden_row("person", person, lib.admin))
    await _exact(database, lib.admin)
    assert await _paged(database, lib.admin, most=2, each=2) == 2
    # Shown again with most of it still owed: filed a page at a time, exact at each.
    await database.execute(*hidden_row("root", root, lib.admin, hidden=False))
    await _exact(database, lib.admin)
    await _paged(database, lib.admin, each=5)
    await _ends_true(database)


async def test_writes_to_files_still_owed_are_counted_once(library: Library) -> None:
    """A tag given and taken, a person taken, a file grown, one deleted and one moved, of files the
    pages have not reached."""
    lib, database, root = library
    await database.execute(*hidden_row("root", root, lib.admin))
    rows = await database.fetch_all(
        "SELECT asset_id FROM visibility_owed WHERE owed = 1 ORDER BY asset_id DESC LIMIT 60"
    )
    files = [str(row["asset_id"]) for row in rows]
    each = (
        ("INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", lib.tag),
        ("DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?", lib.tag),
        ("DELETE FROM asset_people WHERE asset_id = ? AND person_id IS NOT ?", ""),
        ("UPDATE assets SET size_bytes = size_bytes + 1000 WHERE id = ? AND id <> ?", ""),
        ("DELETE FROM assets WHERE id = ? AND id <> ?", ""),
    )
    for at, (statement, value) in enumerate(each):
        # Module text with its values bound.
        # nosemgrep: sift-no-string-built-sql
        await database.execute(statement, (files[at], value))
        await _exact(database, lib.admin)
    await _paged(database, lib.admin, each=5)
    await _ends_true(database)


async def test_many_files_still_owed_given_up_and_grown_in_one_write_read_exact(
    library: Library,
) -> None:
    """Too many to fold in their write: they stay owed beside what they were in and their size as
    the counts hold them, read before the write changed either."""
    lib, database, root = library
    await database.execute(*hidden_row("root", root, lib.admin))
    async with database.write() as connection:
        await connection.execute(
            "CREATE TEMP TABLE these AS SELECT id FROM assets WHERE id IN (SELECT asset_id"
            " FROM visibility_owed WHERE owed = 1 ORDER BY asset_id DESC LIMIT 1500)"
        )
        for change in (
            "DELETE FROM asset_tags WHERE asset_id IN (SELECT id FROM these)",
            "DELETE FROM asset_people WHERE asset_id IN (SELECT id FROM these)",
            "UPDATE assets SET size_bytes = size_bytes + 1000 WHERE id IN (SELECT id FROM these)",
        ):
            await connection.execute(change)
        await connection.execute("DROP TABLE these")
    for kind in ("tag", "person", ""):
        assert await database.fetch_one(
            "SELECT 1 FROM visibility_members WHERE side = 0 AND kind = ? AND n <> 0", (kind,)
        ), f"nothing is held as it was of {kind or 'the files'}"
    await _exact(database, lib.admin, every_way=True)
    await _paged(database, lib.admin, each=5)
    await _ends_true(database)


#: Every so many of the owed files, for each way a file can have been touched since.
_OWED_FILES = "SELECT asset_id FROM visibility_owed WHERE owed = 1 ORDER BY asset_id"
_MOVED = "INSERT INTO visibility_move_files (asset_id, since) VALUES (?, 1)"
_WAS_UNDER = (
    "INSERT INTO visibility_move_ancestry (folder_id, seq, ancestor_id, after)"
    " SELECT DISTINCT l.folder_id, 1, (SELECT MIN(id) FROM folders), 0 FROM asset_locations l"
    " WHERE l.asset_id = ? ON CONFLICT DO NOTHING"
)
_READ_FIRST = (
    "INSERT INTO visibility_members (asset_id, side, kind, object_id, n, bytes, ms)"
    " VALUES (?, 0, ?, ?, ?, 0, 0)"
)


async def test_a_folders_name_is_owed_the_same_whichever_way_it_is_added_up(
    library: Library,
) -> None:
    """Files with several copies, waiting on a move, and read before they changed."""
    lib, database, root = library
    await database.execute(*hidden_row("root", root, lib.admin))
    await _few_each(database)
    assert await _places_agree(database, lib.admin) > 1
    owed = [str(row["asset_id"]) for row in await database.fetch_all(_OWED_FILES)]
    copies = await database.fetch_all(
        "SELECT asset_id FROM asset_locations GROUP BY asset_id HAVING COUNT(*) > 1"
    )
    assert {str(row["asset_id"]) for row in copies} & set(owed[:400])
    async with database.write() as connection:
        for one in owed[:200]:
            await connection.execute(_MOVED, (one,))
            await connection.execute(_WAS_UNDER, (one,))
        before = await connection.execute_fetchall(_PLACES, {"viewer": lib.admin})
        moved = await connection.execute_fetchall(PLACES_OWED, {"viewer": lib.admin})
        for one in owed[100:300]:
            await connection.execute(_READ_FIRST, (one, "#", "", 0))
            await connection.execute(_READ_FIRST, (one, "place", "somewhere else", 1))
    assert {tuple(row) for row in before} == {tuple(row) for row in moved}
    assert await _places_agree(database, lib.admin) > 1
    told = await database.fetch_all(PLACES_OWED, {"viewer": lib.admin})
    assert "somewhere else" in {str(row["object_id"]) for row in told}


async def test_a_username_moved_while_its_files_are_owed_reads_exact(library: Library) -> None:
    """The Site's files are owed and wait on the move: each is given back as the counts hold it."""
    lib, database, root = library
    username = await database.fetch_one(
        "SELECT aa.username_id AS id, u.site_id FROM asset_usernames aa"
        " JOIN usernames u ON u.id = aa.username_id GROUP BY aa.username_id"
        " ORDER BY COUNT(*) DESC LIMIT 1"
    )
    assert username is not None
    # More files than a move decides in its own write.
    await database.execute(
        # nosemgrep: sift-no-string-built-sql (this file's own statement)
        _USERNAME_ON_FILES_IN_ROOT,
        (username["id"], root, visibility_settled.LEFT_FROM + 50),
    )
    await _paged(database)
    await database.execute(*hidden_row("root", root, lib.admin))
    there = await database.fetch_one(
        "SELECT id FROM sites WHERE id <> ? ORDER BY id DESC LIMIT 1", (username["site_id"],)
    )
    assert there is not None
    await database.execute(
        "UPDATE usernames SET site_id = ? WHERE id = ?", (there["id"], username["id"])
    )
    assert await database.fetch_one("SELECT 1 FROM visibility_move") is not None
    # The move itself is counted by its pages for everybody, so its Site reads as it was till then.
    apart = await counts_read.apart(database, lib.admin, every_way=True)
    assert {name[1] for name in apart if name[0] in ("thing", "bound", "row", "every")} <= {
        one.kind for one in visibility.counted() if "site" in one.kind
    }
    await _paged(database, each=1_000)
    await _exact(database, lib.admin)
    await _ends_true(database)


async def test_a_guest_losing_a_large_share_keeps_true_counts(library: Library) -> None:
    lib, database, root = library
    guest = lib.guests[0]
    grant = new_id()
    await _pressed(database, _GRANT, (grant, "root", root, guest, "share"))
    await _paged(database, each=1_000)
    await _exact(database, guest)
    await _pressed(database, "DELETE FROM acl_grants WHERE id = ?", (grant,))
    assert await _owing(database) == {guest}
    assert not await database.fetch_all("SELECT 1 FROM visibility_refill")
    await _exact(database, guest, lib.admin)
    await _paged(database, guest, each=5)
    await _ends_true(database)


async def test_a_write_hiding_many_files_one_by_one_keeps_true_counts(library: Library) -> None:
    lib, database, root = library
    files = await database.fetch_all(_IN_ROOT, (root, visibility_settled.OWED_FROM + 200))
    async with database.write() as connection:
        for row in files:
            # nosemgrep: sift-no-string-built-sql (one written statement, its values bound)
            await connection.execute(*hidden_row("asset", str(row["asset_id"]), lib.admin))
    assert await _owing(database) == {lib.admin}
    assert not await database.fetch_all("SELECT 1 FROM visibility_refill")
    await _exact(database, lib.admin, lib.guests[0])
    await _paged(database, lib.admin)
    await _ends_true(database)


async def test_what_is_owed_outlives_a_stop(library: Library) -> None:
    lib, database, root = library
    await database.execute(*hidden_row("root", root, lib.admin))
    assert await _paged(database, most=3) == 3
    await database.close()
    again = await _opened(lib.path)
    try:
        assert await _owing(again) == {lib.admin}
        await _exact(again, lib.admin)
        await _paged(again, lib.admin, each=5)
        await _ends_true(again)
    finally:
        await again.close()


async def test_a_large_hide_during_a_refill_owes_only_what_was_counted(library: Library) -> None:
    """An admin made a guest and an admin again is counted from nothing, so what the refill has not
    reached is owed by nobody: their counts read low until it ends, and never below nothing."""
    lib, database, root = library
    for role in ("guest", "admin"):
        await database.execute("UPDATE users SET role = ? WHERE id = ?", (role, lib.admin))
    marker = None
    while marker is None or not marker["after"]:
        assert await visibility_refill.next_page(database)
        marker = await database.fetch_one("SELECT after FROM visibility_refill")
    await database.execute(*hidden_row("root", root, lib.admin))
    assert await _owing(database) == {lib.admin}
    past = await database.fetch_one(
        "SELECT COUNT(*) AS n FROM visibility_owed WHERE owed = 1 AND asset_id > ?",
        (marker["after"],),
    )
    assert past is not None and past["n"] == 0
    for name, (read, _rows) in (await counts_read.apart(database, lib.admin)).items():
        assert read is None or (isinstance(read, tuple) and min(read) >= 0), name
    await _paged(database, each=1_000)
    await _exact(database, lib.admin)
    await _ends_true(database)


async def test_every_sample_taken_as_the_pages_run_is_the_last_one(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pages in the background, as the app runs them, and the reader asked every 20 ms."""
    lib, database, root = library
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", True)
    await visibility_refill.remember(database)
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    repository = Repository(database, ContentStore(database, settings))
    readers = [
        Viewer(id=lib.admin, role=Role.ADMIN),
        Viewer(id=lib.guests[0], role=Role.GUEST),
    ]

    async def sample() -> list[object]:
        return [
            (
                await repository.visible_counts(one),
                await repository.facet_counts(one, "tags"),
                await repository.waiting_pile_sizes(one, "open", at_least=1),
            )
            for one in readers
        ]

    before = await sample()
    await database.execute(*hidden_row("root", root, lib.admin))
    samples = [await sample()]
    while await database.fetch_one(visibility_refill.ANY_PAGE) is not None:
        await asyncio.sleep(0.02)
        samples.append(await sample())
    assert len(samples) >= 10
    assert before[0] != samples[0][0] and before[1] == samples[0][1]
    assert all(one == samples[0] for one in samples)
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    await _ends_true(database)
    await _exact(database, lib.admin)


_STILL_SHOWN = (
    "SELECT COUNT(*) AS n FROM viewer_assets v WHERE v.user_id = ? AND v.concealed = 0"
    " AND v.asset_id IN (SELECT asset_id FROM asset_locations WHERE root_id = ?)"
)


@pytest.mark.parametrize("before", ["never hidden", "hidden once"])
async def test_a_large_hide_shows_nothing_from_its_answer_on_and_stages_no_file(
    library: Library, before: str
) -> None:
    """Before any page has run: nothing of the folder is shown and every count is exact. Each file
    is written four times: its row, what is owed of it, the covers it may move, and the file as
    one App History has still to count."""
    lib, database, root = library
    if before == "hidden once":
        for hidden in (True, False):
            async with database.write() as connection:
                await connection.execute(*hidden_row("root", root, lib.admin, hidden=hidden))
            while await visibility_refill.next_page(database):
                pass
    held = await database.fetch_one(_STILL_SHOWN, (lib.admin, root))
    assert held is not None and held["n"] >= visibility_deferred.DEFER_FROM
    async with database.write() as connection:
        changes = connection.total_changes
        await connection.execute(*hidden_row("root", root, lib.admin))
        # The rest is the folder's own row, the reader named as owed and then caught up, and
        # their library total.
        assert connection.total_changes - changes <= 4 * held["n"] + 4
    left = await database.fetch_one(_STILL_SHOWN, (lib.admin, root))
    assert left is not None and left["n"] == 0
    assert await _owing(database) == {lib.admin}
    await _exact(database, lib.admin, *lib.guests)


_LISTED = (
    "INSERT INTO visibility_pending (user_id, asset_id)"
    " SELECT DISTINCT user_id, asset_id FROM (<<PAIRS>>) WHERE <<WHEN>>"
)
_LISTED_CONCEALED = (
    "UPDATE viewer_assets SET concealed = 1 WHERE user_id = <<ROW>>.user_id AND concealed = 0"
    " AND asset_id IN (SELECT asset_id FROM visibility_pending)"
)


def _hiding_at_version_42(
    halves: visibility._Recompute, table: str, column: str, members: str
) -> vt._Named:
    """`visibility_triggers._hiding_large` as version 42 wrote it: a large hide's files listed
    first."""
    kind = visibility_hide_steps._KIND_OF[table]

    def reach(row: str) -> str:
        return members.format(user=row + ".user_id", object=row + "." + column)

    def many(row: str) -> str:
        if kind == "root":
            return visibility_hide_steps._MANY.replace("<<PAIRS>>", reach(row))
        return _filled(visibility_hide_steps._MANY_COUNTED, ROW=row, KIND=kind, COLUMN=column)

    def hide(row: str, when: str) -> list[str]:
        large = "EXISTS (SELECT 1 FROM visibility_pending)"
        files = "SELECT asset_id FROM visibility_pending"
        return [
            _CLEAR_PENDING,
            _filled(_LISTED, PAIRS=reach(row), WHEN=when),
            *visibility_owing.lost(f"= {row}.user_id", files, large, still_theirs=True),
            _filled(_LISTED_CONCEALED, ROW=row),
            _CLEAR_PENDING,
        ]

    def show(row: str, when: str) -> str:
        return _filled(vt._FILED_SHOWN, ROW=row, KIND=kind, COLUMN=column, WHEN=when)

    def few(pairs: str, unless: str) -> list[str]:
        kept = "SELECT * FROM (<<PAIRS>>) WHERE NOT (<<WHEN>>)"
        return halves.whole(_filled(kept, PAIRS=pairs, WHEN=unless))

    hiding, showing = f"NEW.hidden = 1 AND {many('NEW')}", f"OLD.hidden = 1 AND {many('OLD')}"
    same = f"OLD.user_id = NEW.user_id AND OLD.{column} = NEW.{column}"
    hides = "OLD.hidden IS NOT 1 AND NEW.hidden = 1"
    shows = "NEW.hidden IS NOT 1 AND OLD.hidden = 1"
    hidden_now, shown_now, either = (
        f"{same} AND ({which}) AND {many('NEW')}" for which in (hides, shows, f"{hides} OR {shows}")
    )
    read = ("hidden", "user_id", column)
    update = [
        *few(reach("OLD") + " UNION ALL " + reach("NEW"), either),
        show("NEW", shown_now),
        *hide("NEW", hidden_now),
    ]
    named = [
        ("insert", "INSERT", [*few(reach("NEW"), hiding), *hide("NEW", hiding)], ""),
        ("delete", "DELETE", [*few(reach("OLD"), showing), show("OLD", showing)], ""),
        ("update", "UPDATE OF " + ", ".join(read), update, vt._changed(read)),
    ]
    return [
        (f"vis_{table}_{verb}", vt._trigger(f"vis_{table}_{verb}", event, table, body, when=when))
        for verb, event, body, when in named
    ]


async def _at_version(database: Database, version: int) -> None:
    """The library with the triggers versions 42 and 43 wrote, at that version."""
    with pytest.MonkeyPatch.context() as older:
        older.setattr(vt, "_hiding_large", _hiding_at_version_42)
        visibility._built.cache_clear()
        async with database.write() as connection:
            await visibility._drop_triggers(connection)
            await visibility._create_triggers(connection)
            await connection.execute(
                "UPDATE schema_version SET version = ? WHERE component = 'visibility'", (version,)
            )
    visibility._built.cache_clear()


async def _triggers(database: Database) -> dict[str, str]:
    rows = await database.fetch_all(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis\\_%'"
        " ESCAPE '\\'"
    )
    return {str(row["name"]): visibility._body_of(str(row["sql"])) for row in rows}


#: What a hide writes, and the counts a recount would write.
_KEPT_ROWS = tuple(
    splice("SELECT * FROM {{TABLE}}", TABLE=table)
    for table in (
        "viewer_assets",
        "visibility_owed",
        "visibility_owing",
        "visibility_members",
        "visibility_filing",
        "visibility_pending",
        "default_cover_owed",
        "viewer_entity_counts",
        "viewer_stats",
    )
)
_LARGEST = (
    "SELECT object_id FROM viewer_entity_counts WHERE user_id = ? AND kind = ?"
    " ORDER BY permitted DESC, object_id LIMIT 1"
)
_Rows = list[list[str]]


async def _kept_rows(connection: Connection) -> _Rows:
    return [
        sorted(repr(tuple(row)) for row in await connection.execute_fetchall(read))
        for read in _KEPT_ROWS
    ]


async def _rows_each_hide_leaves(database: Database, user: str, root: str) -> dict[str, _Rows]:
    """The rows as they stand, then after a hide, a show and a hide again of the largest thing of
    each kind; every one is taken back."""
    left = {}
    async with database.write() as connection:
        left["nothing hidden"] = await _kept_rows(connection)
        for kind in visibility_hide_steps._KIND_OF.values():
            found = await connection.execute_fetchall(_LARGEST, (user, kind))
            thing = root if kind == "root" else str(next(iter(found))[0])
            await connection.execute("SAVEPOINT pressed")
            for press, hidden in (("hide", True), ("show", False), ("hide again", True)):
                await connection.execute(*hidden_row(kind, thing, user, hidden=hidden))
                left[f"{press} {kind}"] = await _kept_rows(connection)
            await connection.execute("ROLLBACK TO pressed")
            await connection.execute("RELEASE pressed")
    return left


_STEP_43, _STEP_44 = "visibility.owed_read_from_their_files", "visibility.hides_unstaged"
_STEP_45, _STEP_53 = "visibility.sizes_in_thousands", "visibility.total_kept_whole"


async def test_a_library_from_before_hides_the_same_rows_and_recounts_nothing(
    library: Library,
) -> None:
    """The version 44 step, from 42 and from 43: the triggers rewritten as the library opens, every
    stored row kept but the counts by measure, which the version 45 step fills again."""
    lib, database, root = library
    # Every total one too many: a recount would put it right.
    await database.execute("UPDATE viewer_stats SET permitted = permitted + 1")
    await _at_version(database, 42)
    older = await _triggers(database)
    before = await _rows_each_hide_leaves(database, lib.admin, root)

    built = {name: visibility._body_of(ddl) for name, _table, ddl in visibility.triggers()}
    differ = {name for name, body in built.items() if older[name] != body}
    assert older.keys() == built.keys() and len(differ) == 3 * len(visibility_hide_steps._KIND_OF)
    opened: tuple[tuple[int, list[str]], ...] = (
        (42, [_STEP_43, _STEP_44, _STEP_45, _STEP_53]),
        (43, [_STEP_44, _STEP_45, _STEP_53]),
        (visibility.VERSION, []),
    )
    for at, steps in opened:
        if at == 43:
            await _at_version(database, at)
        await database.close()
        with structlog.testing.capture_logs() as said:
            database = await _opened(lib.path)
        try:
            events = [line["event"] for line in said if line["event"].startswith("visibility.")]
            assert events == steps
            assert await database.schema_version("visibility") == visibility.VERSION
            assert await _triggers(database) == built
            async with database.write() as connection:
                assert await visibility_made.by_a_build(connection)
            if steps:
                await visibility_by_media.fill_in_background(database)
                after = await _rows_each_hide_leaves(database, lib.admin, root)
                assert [name for name, rows in before.items() if after[name] != rows] == []
        except BaseException:
            await database.close()
            raise
    await database.close()
