# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several moves of many files wait together, whatever the kind of each and whether one is inside
another. After every page each kept count is what the test counts itself: every file by the facts of
just before the first move it waits on, kept aside as that move was made."""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from itertools import combinations, count
from pathlib import Path

import pytest

from sift.kernel.access import (
    visibility,
    visibility_beside,
    visibility_moving,
    visibility_refill,
)
from sift.kernel.access.visibility_due import PREFIX
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_moved_recorded import (
    _GRANT,
    _MOVE_FOLDER,
    _MOVE_SITE,
    _MOVE_USERNAME,
    _differences,
    _nothing_left,
    _rows_wrong,
)
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary

_MOVE_PERSON = "UPDATE people SET country = ? WHERE id = ?"
_PAGE = 150

#: What each file is a member of, of every kind a move changes: (kind, thing) once a file.
_Facts = dict[str, frozenset[tuple[str, str]]]


class Tree:
    """Usernames on Sites under Sites, folders under folders and two people, each of enough
    files to wait, and many of the files in several of them."""

    def __init__(self, database: Database, users: tuple[str, ...]) -> None:
        self.database, self.users = database, users
        self.ids: dict[str, str] = {}
        self.at: dict[int, _Facts] = {}
        self.now: _Facts = {}

    async def facts(self) -> _Facts:
        held: dict[str, set[tuple[str, str]]] = {}
        for one in visibility.counted():
            if not visibility_moving.moved_by([one]):
                continue
            # nosemgrep: sift-no-string-built-sql (module constants)
            for row in await self.database.fetch_all(
                # nosemgrep: sift-no-string-built-sql (names from this test's own constants)
                f"SELECT asset_id, {one.column} FROM {one.source}"  # noqa: S608
            ):
                held.setdefault(str(row[0]), set()).add((one.kind, str(row[1])))
        return {file: frozenset(things) for file, things in held.items()}

    async def move(self, sql: str, thing: str, to: str | None) -> None:
        """One move, the facts just before it kept under the number it was given."""
        before, known = await self.facts(), await self.numbers()
        await self.database.execute(sql, (self.ids.get(to, to) if to else None, self.ids[thing]))
        kept, self.now = await self.numbers(), await self.facts()
        # The same one number: put back, and whatever waits holds the facts of just before it.
        for number in kept - known or kept:
            self.at[number] = before
        await _nothing_left(self.database)
        assert "extra" not in await _rows_wrong(self.database)

    async def numbers(self) -> set[int]:
        return {
            int(row[0]) for row in await self.database.fetch_all("SELECT seq FROM visibility_move")
        }

    async def true(self) -> None:
        """Every count of a kind a move changes, of every User, as it should now be."""
        now = self.now
        since = {
            str(row[0]): self.at[int(row[1])]
            for row in await self.database.fetch_all(
                "SELECT asset_id, since FROM visibility_move_files"
            )
        }
        owed = {
            (str(row[0]), str(row[1]))
            for row in await self.database.fetch_all(
                "SELECT user_id, asset_id FROM visibility_owed"
            )
        }
        owing = {
            str(row[0]): int(row[1])
            for row in await self.database.fetch_all("SELECT user_id, theirs FROM visibility_owing")
        }
        kinds = [one.kind for one in visibility.counted() if visibility_moving.moved_by([one])]
        for user in self.users:
            if user not in owing and any(pair[0] == user for pair in owed):
                continue  # filed again for them: their counts read less until the fold.
            expected: Counter[tuple[str, str]] = Counter()
            for row in await self.database.fetch_all(
                "SELECT asset_id FROM viewer_assets WHERE user_id = ?", (user,)
            ):
                file = str(row[0])
                as_now = owing.get(user) == 1 or (user, file) in owed
                expected.update((now if as_now else since.get(file, now)).get(file, ()))
            read: Counter[tuple[str, str]] = Counter()
            for row in await self.database.fetch_all(
                "SELECT kind, object_id, permitted FROM viewer_entity_counts WHERE user_id = ?",
                (user,),
            ):
                if str(row[0]) in kinds:
                    read[str(row[0]), str(row[1])] += int(row[2])
            for kind in kinds if user in owing else ():
                # nosemgrep: sift-no-string-built-sql (module constants)
                for row in await self.database.fetch_all(
                    # nosemgrep: sift-no-string-built-sql (names from this test's own constants)
                    f"SELECT object_id, permitted FROM {PREFIX}{kind} WHERE user_id = ?",  # noqa: S608
                    (user,),
                ):
                    read[kind, str(row[0])] += int(row[1])
            read = Counter({thing: n for thing, n in read.items() if n})
            assert read == expected, (user, read - expected, expected - read)

    async def pages(self, most: int | None = None) -> int:
        """Pages of a few files, every count true after each; whether any was left."""
        paced = visibility_refill.Paced()
        for name in ("filing", "leftover", "refill", "fold"):
            setattr(paced, name, PagePacer(_PAGE, most=_PAGE, least=_PAGE))
        for taken in count():
            await self.true()
            if taken == most or not await visibility_refill.next_page(self.database, paced):
                return taken
        raise AssertionError  # pragma: no cover

    async def part_counted(self) -> None:
        """Pages until some of the files that wait are counted, and not all."""
        waiting = before = await self.waiting()
        while waiting == before:
            assert await self.pages(1), "no page was left"
            waiting = await self.waiting()
        assert waiting

    async def waiting(self) -> int:
        rows = await self.database.fetch_all("SELECT COUNT(*) FROM visibility_move_files")
        return int(rows[0][0])

    async def settled(self) -> None:
        await self.pages()
        assert not await self.numbers()
        await _nothing_left(self.database)
        assert await _differences(self.database) == []


async def _planted(connection: Connection, ids: dict[str, str]) -> None:
    """`site` under `old` under `above`, and `new` and `aside` under none, each but `above` with a
    Username of its own. A top folder `top` of a library folder holds `left` and `right`, and `left`
    holds `moved`, which holds `within`."""
    for name in ("above", "old", "new", "aside", "site"):
        ids[name] = new_id()
    for name, under in (
        ("above", None),
        ("old", "above"),
        ("new", None),
        ("aside", None),
        ("site", "old"),
    ):
        await connection.execute(
            "INSERT INTO sites (id, name, kind, parent_id, created_at) VALUES (?, ?, 'site', ?, 0)",
            (ids[name], name, ids[under] if under else None),
        )
    files = [
        str(row[0])
        for row in await connection.execute_fetchall("SELECT id FROM assets ORDER BY id")
    ]
    # A file carries two of them where they meet, so one move counts it while another has it wait.
    for name, on, some in (
        ("first", "site", files[0:250]),
        ("second", "aside", files[125:375]),
        ("inner", "old", files[300:550]),
        ("third", "new", files[500:750]),
    ):
        ids[name] = new_id()
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
            (ids[name], ids[on], name),
        )
        for file in some:
            await connection.execute(
                "INSERT INTO asset_usernames (username_id, asset_id) VALUES (?, ?)",
                (ids[name], file),
            )
    [root] = await connection.execute_fetchall(
        "SELECT root_id FROM asset_locations GROUP BY root_id ORDER BY COUNT(*) DESC LIMIT 1"
    )
    for name, holder in (
        ("top", None), ("left", "top"), ("right", "top"), ("moved", "left"), ("within", "moved")
    ):  # fmt: skip
        ids[name] = new_id()
        await connection.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (ids[name], str(root[0]), ids[holder] if holder else None, name, name),
        )
    # A copy each, beside the ones the files have, and two where the folders meet.
    for name, some in (
        ("within", files[50:250]),
        ("moved", files[200:400]),
        ("right", files[350:550]),
    ):
        for file in some:
            await connection.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), file, str(root[0]), ids[name], f"{name}/{file}", file),
            )
    for name, some in (("person", files[0:300]), ("other", files[150:450])):
        ids[name] = new_id()
        await connection.execute(
            "INSERT INTO people (id, name, name_sort, country, created_at) VALUES (?, ?, ?, 'fr', 0)",
            (ids[name], name, name),
        )
        for file in some:
            await connection.execute(
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (file, ids[name])
            )


@pytest.fixture
async def tree(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Tree]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(900, 11, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield await _grown(lib, database)
    finally:
        await database.close()


async def _grown(lib: FixtureLibrary, database: Database) -> Tree:
    made = Tree(database, (lib.admin, *lib.guests[:2]))
    async with database.write() as connection:
        await _planted(connection, made.ids)
        # The first guest loses files to a move and is given others by it.
        for kind, thing in (("site", "old"), ("folder", "left")):
            await connection.execute(_GRANT, (new_id(), kind, made.ids[thing], lib.guests[0]))
    made.now = await made.facts()
    await made.settled()
    return made


#: Each move by a name of its own: what it writes, of which thing, where to and where back.
_MOVES: dict[str, tuple[str, str, str | None, str | None]] = {
    "a username": (_MOVE_USERNAME, "first", "aside", "site"),
    "another username": (_MOVE_USERNAME, "second", "new", "aside"),
    "a site": (_MOVE_SITE, "site", "new", "old"),
    "the parent it left": (_MOVE_SITE, "old", "aside", "above"),
    "the parent it has": (_MOVE_SITE, "new", "aside", None),
    "a folder": (_MOVE_FOLDER, "moved", "right", "left"),
    "a folder within it": (_MOVE_FOLDER, "within", "top", "moved"),
    "the folder it has": (_MOVE_FOLDER, "right", None, "top"),
    "a person": (_MOVE_PERSON, "person", "de", "fr"),
    "another person": (_MOVE_PERSON, "other", "de", "fr"),
}
#: Every two of the moves that read one fact, and one of each kind beside one of every other.
_ONE_FACT = (tuple(_MOVES)[:5], tuple(_MOVES)[5:8], tuple(_MOVES)[8:])
_ONE_EACH = ("a username", "a site", "a folder", "a person")


async def together(tree: Tree, first: str, second: str) -> None:
    """The first move, then the second while the first waits part counted, then each put back while
    both wait, the first before the second, with a page between any two."""
    (sql, thing, there, back), (other, beside, to, home) = _MOVES[first], _MOVES[second]
    await tree.move(sql, thing, there)
    assert len(await tree.numbers()) == 1
    await tree.part_counted()
    await tree.move(other, beside, to)
    assert len(await tree.numbers()) == 2
    # Neither write read a file.
    assert not await tree.database.fetch_all("SELECT 1 FROM visibility_members")
    await tree.part_counted()
    await tree.move(sql, thing, back)
    await tree.part_counted()
    await tree.move(other, beside, home)
    await tree.settled()


#: Each two once: a put-back leaves them waiting the other way round.
_PAIRS = [
    (first, second)
    for first, second in combinations(_MOVES, 2)
    if any({first, second} <= set(of) for of in (*_ONE_FACT, _ONE_EACH))
]


@pytest.mark.parametrize("at", range(0, len(_PAIRS), 3))
async def test_a_move_waits_beside_any_other_and_every_count_is_true_after_every_page(
    tree: Tree, at: int
) -> None:
    for first, second in _PAIRS[at : at + 3]:
        await together(tree, first, second)


async def test_a_thing_moved_again_and_again_while_no_file_is_read_ends_exact(tree: Tree) -> None:
    for sql, thing, ways in (
        (_MOVE_USERNAME, "first", ("aside", "old", "site")),
        (_MOVE_FOLDER, "moved", ("right", "top", "left")),
    ):
        for to in ways:
            await tree.move(sql, thing, to)
        assert len(await tree.numbers()) == len(ways)
        # All of them since the first, by whose facts they are counted.
        since = await tree.database.fetch_all("SELECT DISTINCT since FROM visibility_move_files")
        assert [int(row[0]) for row in since] == [1]
        await tree.settled()


async def test_a_write_to_files_two_moves_left_waiting_counts_each_once(tree: Tree) -> None:
    await tree.move(_MOVE_USERNAME, "first", "aside")
    await tree.part_counted()
    await tree.move(_MOVE_FOLDER, "within", "right")
    rows = await tree.database.fetch_all(
        "SELECT f.asset_id FROM visibility_move_files f JOIN asset_usernames u"
        " ON u.asset_id = f.asset_id AND u.username_id = ? JOIN asset_locations l"
        " ON l.asset_id = f.asset_id AND l.folder_id = ? ORDER BY f.since, f.asset_id",
        (tree.ids["first"], tree.ids["within"]),
    )
    # Of the files in both, some wait since the first move and some, counted for it, the second.
    both = [str(row[0]) for row in rows]
    for file, change in (
        (both[0], "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?"),
        (both[-1], "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ?"),
        (both[1], "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"),
        (both[-2], "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"),
        (both[2], "DELETE FROM assets WHERE id = ? AND id <> ?"),
        (both[-3], "DELETE FROM assets WHERE id = ? AND id <> ?"),
    ):
        named = tree.ids["third" if change.startswith("INSERT") else "first"]
        # nosemgrep: sift-no-string-built-sql (a literal of this test)
        await tree.database.execute(change, (file, named))
        tree.now = await tree.facts()
        await tree.true()
    await tree.settled()


async def test_a_stop_while_two_moves_wait_is_paged_after_the_start_and_ends_exact(
    tree: Tree,
) -> None:
    await tree.move(_MOVE_SITE, "site", "new")
    await tree.part_counted()
    await tree.move(_MOVE_SITE, "old", "aside")
    await tree.part_counted()
    numbers, database = await tree.numbers(), tree.database
    assert len(numbers) == 2
    await database.close()
    try:
        tree.database = Database(database.path, readers=1)
        await tree.database.connect()
        await tree.database.initialize_schema()
        assert await tree.numbers() == numbers
        await tree.settled()
    finally:
        await tree.database.close()
        await database.connect()


async def test_a_move_past_the_most_kept_reads_what_waits_first(tree: Tree) -> None:
    await tree.move(_MOVE_SITE, "site", "new")
    few = [new_id() for _ in range(visibility_moving.MOST_MOVES)]
    async with tree.database.write() as connection:
        for person in few:
            await connection.execute(
                "INSERT INTO people (id, name, name_sort, country, created_at)"
                " VALUES (?, ?, ?, 'fr', 0)",
                (person, person, person),
            )
    tree.ids |= {person: person for person in few}
    # Moves of no file are numbered too: a file that waits may read any of them as it was.
    for person in few[1:]:
        await tree.move(_MOVE_PERSON, person, "de")
        await tree.true()
    assert len(await tree.numbers()) == visibility_moving.MOST_MOVES
    await tree.move(_MOVE_PERSON, few[0], "de")
    assert await tree.numbers() == set()
    await tree.settled()


#: The tables of the version before, which kept one move.
_ONE_MOVE = (
    "CREATE TABLE visibility_move (kind TEXT NOT NULL PRIMARY KEY, object_id TEXT NOT NULL,"
    " was TEXT) WITHOUT ROWID",
    "CREATE TABLE visibility_move_files (asset_id TEXT NOT NULL PRIMARY KEY"
    " REFERENCES assets(id) ON DELETE CASCADE) WITHOUT ROWID",
    "CREATE TABLE visibility_move_ancestry (folder_id TEXT NOT NULL, ancestor_id TEXT NOT NULL,"
    " depth INTEGER NOT NULL, PRIMARY KEY (folder_id, ancestor_id)) WITHOUT ROWID",
    "CREATE TABLE visibility_was_ancestry (folder_id TEXT NOT NULL, ancestor_id TEXT NOT NULL,"
    " depth INTEGER NOT NULL, PRIMARY KEY (folder_id, ancestor_id)) WITHOUT ROWID",
)


@pytest.mark.parametrize("waiting", ["a site", "a folder", None])
async def test_a_library_at_version_forty_six_goes_on_with_the_move_that_waits(
    tree: Tree, waiting: str | None
) -> None:
    if waiting is not None:
        sql, thing, there, _back = _MOVES[waiting]
        await tree.move(sql, thing, there)
        await tree.part_counted()
    async with tree.database.write() as connection:
        await visibility._drop_triggers(connection)
        for table, columns in (
            ("visibility_move", "kind, object_id, was"),
            ("visibility_move_files", "asset_id"),
            ("visibility_move_ancestry", "folder_id, ancestor_id, 0"),
        ):
            # nosemgrep: sift-no-string-built-sql (literal names)
            await connection.execute(
                # nosemgrep: sift-no-string-built-sql (names from this test's own constants)
                f"CREATE TEMP TABLE kept_{table} AS SELECT {columns} FROM {table}"  # noqa: S608
            )
            # nosemgrep: sift-no-string-built-sql (a literal table name)
            await connection.execute(f"DROP TABLE {table}")
        for statement in _ONE_MOVE:
            await connection.execute(statement)
        for table in ("visibility_move", "visibility_move_files", "visibility_move_ancestry"):
            # nosemgrep: sift-no-string-built-sql (a literal table name)
            await connection.execute(f"INSERT INTO {table} SELECT * FROM temp.kept_{table}")  # noqa: S608
            # nosemgrep: sift-no-string-built-sql (a literal table name)
            await connection.execute(f"DROP TABLE temp.kept_{table}")
        before = await connection.execute_fetchall("SELECT COUNT(*) FROM visibility_move_files")
        # Another component's step writes before this one's, with a share still being filed.
        await connection.execute(
            "INSERT INTO visibility_filing (user_id, object_type, object_id) VALUES (?, 'folder', ?)"
            " ON CONFLICT DO UPDATE SET after = ''",
            (tree.users[1], tree.ids["left"]),
        )
        await visibility_beside.keep_filings_whole(connection)
        await visibility.initialize(connection, 46)
        await visibility.keep_true(connection)
        after = await connection.execute_fetchall("SELECT COUNT(*) FROM visibility_move_files")
        gone = "SELECT 1 FROM sqlite_master WHERE name = 'visibility_was_ancestry'"
        assert not await connection.execute_fetchall(gone)
        # The whole-library check keeps its own.
        left = "SELECT name FROM sqlite_temp_master WHERE name <> 'visibility_expected'"
        assert not await connection.execute_fetchall(left)
    assert [tuple(row) for row in after] == [tuple(row) for row in before]
    if waiting is not None:
        assert await tree.numbers() == {1}
        await tree.part_counted()
        await tree.move(_MOVE_USERNAME, "second", "new")
        assert await tree.numbers() == {1, 2}
    await tree.settled()
