# SPDX-License-Identifier: AGPL-3.0-or-later
"""A hide of many files holds them back a page a write, and its press answers after the last: every
file held back whatever was written between two pages, every count exact after each, and a hide a
stop left half way finished by the next start."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    Repository,
    Role,
    Viewer,
    default_covers,
    visibility,
    visibility_deferred,
    visibility_hiding,
    visibility_refill,
)
from sift.kernel.access import visibility_tables as vt
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, rehoming
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.slices.collections.service import CollectionService
from sift.slices.people.service import PeopleService
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.songs.service import SongService
from sift.slices.tags_ratings.service import TagService
from sift.testing import counts_read
from sift.testing.built_library import Built
from sift.testing.library import hidden_row

#: More than a press decides in its write.
_FILES = visibility_deferred.DEFER_FROM + 600
_PAGE = 1_000
_KINDS = ("root", "folder", *vt._HIDING_TABLES)
_ROWS = "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ?"
_UNDER_WAY = "SELECT kind FROM visibility_hiding"
_MOVE_COPY = "UPDATE asset_locations SET root_id = ?, folder_id = ? WHERE asset_id = ?"


@dataclass
class Many:
    """A library with a thing of every kind that can be hidden, each of the same many files."""

    database: Database
    path: Path
    admin: str
    guest: str
    files: list[str]
    #: A file in none of the things, and the location it is in.
    beside: str
    elsewhere: tuple[str, str]
    ids: dict[str, str]

    async def rows(self, user: str = "") -> dict[str, int]:
        found = await self.database.fetch_all(_ROWS, (user or self.admin,))
        return {str(row[0]): int(row[1]) for row in found}

    async def held_back(self, user: str = "") -> set[str]:
        return {file for file, concealed in (await self.rows(user)).items() if concealed}

    async def write(self, kind: str, *, hidden: bool, user: str = "") -> None:
        """The state row written by itself, as a write that pages nothing does."""
        await self.database.execute(
            *hidden_row(kind, self.ids[kind], user or self.admin, hidden=hidden)
        )

    async def press(self, kind: str, *, hidden: bool = True, user: str = "") -> None:
        """The hide or show as each kind's own press makes it."""
        db, thing, who = self.database, self.ids[kind], user or self.admin
        settings = Settings(data_dir=self.path / "data", cache_dir=self.path / "cache")
        access = Repository(db, ContentStore(db, settings))
        role = Role.ADMIN if who == self.admin else Role.GUEST
        viewer = Viewer(id=who, role=role, show_hidden=True)
        people = PeopleService(db, access)
        made: dict[str, Callable[[], Awaitable[object]]] = {
            "root": lambda: LibraryStore(db, settings).set_root_hidden(who, thing, hidden=hidden),
            "folder": lambda: access.set_folder_vault(viewer, thing, vault=hidden),
            "tag": lambda: TagService(db, access).set_vault(viewer, thing, vault=hidden),
            "person": lambda: people.set_person_vault(viewer, thing, vault=hidden),
            "site": lambda: people.set_site_vault(viewer, thing, vault=hidden),
            "collection": lambda: CollectionService(db, access).set_vault(
                viewer, thing, vault=hidden
            ),
            "photo_set": lambda: PhotoSetService(db, access).set_vault(viewer, thing, vault=hidden),
            "song": lambda: SongService(db).set_vault(viewer, thing, vault=hidden),
        }
        await made[kind]()

    async def settle(self) -> None:
        while await visibility_refill.next_page(self.database):
            pass

    async def whole(self) -> None:
        """Nothing under way, every answer, count and cover what the facts give."""
        assert await self.database.fetch_all(_UNDER_WAY) == []
        await self.settle()
        async with self.database.write() as connection:
            assert await visibility.differences(connection) == []
        assert await default_covers.due(self.database) == []


@dataclass
class Made:
    """The library as it was made, and what is in it once it is."""

    path: Path
    fields: dict[str, Any] | None = None


async def _things(path: Path) -> dict[str, Any]:
    database = Database(path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        return await _put_in_everything(database)
    finally:
        await database.close()


async def _put_in_everything(database: Database) -> dict[str, Any]:
    ids = {kind: new_id() for kind in (*_KINDS, "username", "top", "guest")}
    rows = await database.fetch_all("SELECT id FROM assets ORDER BY identity")
    every = [str(row["id"]) for row in rows]
    files = sorted(every[:_FILES])
    async with database.write() as connection:
        await visibility._drop_triggers(connection)
        run, many = connection.execute, connection.executemany
        for table, kind in (
            ("tags", "tag"),
            ("people", "person"),
            ("sites", "site"),
            ("songs", "song"),
            ("photo_sets", "photo_set"),
            ("collections", "collection"),
        ):
            await run(
                # nosemgrep: sift-no-string-built-sql (names from this test's own list)
                f"INSERT INTO {table} (id, name, name_sort, created_at)"  # noqa: S608
                " VALUES (?, 'many.example', 'many.example', 0)",
                (ids[kind],),
            )
        await run(
            "INSERT INTO usernames (id, site_id, name, name_sort, created_at)"
            " VALUES (?, ?, 'many', 'many', 0)",
            (ids["username"], ids["site"]),
        )
        await run(
            "INSERT INTO library_roots (id, name, abs_path, kind, created_at)"
            " VALUES (?, 'many', '/fixture/many', 'local', 0)",
            (ids["root"],),
        )
        await many(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            [
                (ids["top"], ids["root"], None, "", "many"),
                (ids["folder"], ids["root"], ids["top"], "in", "in"),
            ],
        )
        for sql in (
            "INSERT INTO asset_tags (tag_id, asset_id) VALUES (?, ?)",
            "INSERT INTO asset_people (person_id, asset_id) VALUES (?, ?)",
            "INSERT INTO asset_usernames (username_id, asset_id) VALUES (?, ?)",
            "INSERT OR REPLACE INTO song_files (song_id, asset_id, added_at) VALUES (?, ?, 0)",
            "INSERT INTO photo_set_items (photo_set_id, asset_id, added_at) VALUES (?, ?, 0)",
            "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
        ):
            kind = next(
                k
                for k in ("tag", "person", "username", "song", "photo_set", "collection")
                if f"({k}_id" in sql
            )
            await many(sql, [(ids[kind], one) for one in files])
        await many(_MOVE_COPY, [(ids["root"], ids["folder"], one) for one in files])
        await run(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (?, 'many-guest', 'x', 'guest', 0)",
            (ids["guest"],),
        )
        await run(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES (?, 'root', ?, ?, 'share', 0)",
            (new_id(), ids["root"], ids["guest"]),
        )
        # The one file the library itself keeps in Hidden is no part of this.
        await run("DELETE FROM asset_user_state")
        await run("DELETE FROM person_user_state")
        await visibility.refresh_everything(connection)
    at = await database.fetch_one(
        "SELECT root_id, folder_id FROM asset_locations WHERE asset_id = ?", (every[-1],)
    )
    assert at is not None
    return {
        "guest": ids["guest"],
        "files": files,
        "beside": every[-1],
        "elsewhere": (str(at[0]), str(at[1])),
        "ids": ids,
    }


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Made:
    """Where the first test keeps the library it made, for the rest to copy."""
    return Made(tmp_path_factory.mktemp("many") / "made.sqlite3")


@pytest.fixture
async def many(
    built_library: Built, made: Made, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Many]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    # A page of one size on any machine, once the first has been written.
    monkeypatch.setattr(
        visibility_hiding,
        "PagePacer",
        lambda _first, **_sizes: PagePacer(_PAGE, most=_PAGE, least=_PAGE),
    )
    path = tmp_path / "library.sqlite3"
    if made.fields is None:
        lib = await built_library(_FILES + 100, 7, path)
        made.fields = {"admin": lib.admin, **await _things(path)}
        shutil.copy(path, made.path)
    else:
        shutil.copy(made.path, path)
    database = Database(path, readers=2)
    await database.connect()
    await database.initialize_schema()
    try:
        yield Many(database=database, path=tmp_path, **made.fields)
    finally:
        await database.close()


@asynccontextmanager
async def _between_writes(
    many: Many, look: Callable[[int], Awaitable[None]]
) -> AsyncIterator[list[int]]:
    """After each write of what runs inside, before its next: `look`, given how many there were.
    What `look` itself writes is not counted."""
    written, count, looking = Database.write, [0], False

    @asynccontextmanager
    async def looked_at(self: Database) -> AsyncIterator[Connection]:
        nonlocal looking
        async with written(self) as connection:
            yield connection
        if looking or self is not many.database:
            return
        looking = True
        try:
            count[0] += 1
            await look(count[0])
        finally:
            looking = False

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(Database, "write", looked_at)
        yield count


# The press's own write, one a page of files, and the last with the covers.
_WRITES = 1 + -(-_FILES // _PAGE) + 1


@pytest.mark.parametrize("kind", _KINDS)
async def test_each_press_answers_with_every_file_held_back_a_page_a_write(
    many: Many, kind: str
) -> None:
    before = await many.held_back()
    assert not before & set(many.files)
    seen: set[str] = set()

    async def look(writes: int) -> None:
        nonlocal seen
        now = await many.held_back() - before
        assert seen <= now, "a file held back is shown again"
        assert len(now - seen) <= _PAGE, "one write held back more than its page"
        seen = now
        # Of one kind after every page, of the rest after one: the counts are read whole each time.
        if kind == "root" or writes == 3:
            assert await counts_read.apart(many.database, many.admin) == {}

    async with _between_writes(many, look) as writes:
        await many.press(kind)
        assert writes[0] >= _WRITES
    assert await many.held_back() == before | set(many.files)
    await many.whole()
    paged = await many.rows()

    await many.press(kind, hidden=False)
    await many.settle()
    assert await many.held_back() == before
    # The same hide in one write leaves the same rows.
    await many.write(kind, hidden=True)
    assert await many.rows() == paged


async def test_a_guests_hide_beside_an_admins_ends_whole_for_both(many: Many) -> None:
    await asyncio.gather(many.press("tag"), many.press("root", user=many.guest))
    for user in (many.admin, many.guest):
        assert await many.held_back(user) == set(many.files)
        assert await counts_read.apart(many.database, user) == {}
    await many.whole()


async def test_two_hides_of_one_user_answer_with_both_held_back(many: Many) -> None:
    await asyncio.gather(many.press("tag"), many.press("song"))
    assert await many.held_back() == set(many.files)
    await many.whole()


async def _moved_out(many: Many, file: str) -> None:
    await many.database.execute(_MOVE_COPY, (*many.elsewhere, file))


async def _taken_from(many: Many, kind: str, file: str) -> None:
    table, column = {
        "person": ("asset_people", "person_id"),
        "site": ("asset_usernames", "username_id"),
        "collection": ("collection_items", "collection_id"),
        "photo_set": ("photo_set_items", "photo_set_id"),
        "song": ("song_files", "song_id"),
        "tag": ("asset_tags", "tag_id"),
    }[kind]
    thing = many.ids["username" if kind == "site" else kind]
    # nosemgrep: sift-no-string-built-sql (names from the table above)
    await many.database.execute(
        # nosemgrep: sift-no-string-built-sql (names from this test's own constants)
        f"DELETE FROM {table} WHERE asset_id = ? AND {column} = ?",  # noqa: S608
        (file, thing),
    )


async def _put_in(many: Many, kind: str, file: str) -> None:
    if kind in ("root", "folder"):
        await many.database.execute(_MOVE_COPY, (many.ids["root"], many.ids["folder"], file))
        return
    sql = {
        "tag": "INSERT INTO asset_tags (tag_id, asset_id) VALUES (?, ?)",
        "person": "INSERT INTO asset_people (person_id, asset_id) VALUES (?, ?)",
        "site": "INSERT INTO asset_usernames (username_id, asset_id) VALUES (?, ?)",
        "song": "INSERT OR REPLACE INTO song_files (song_id, asset_id, added_at) VALUES (?, ?, 0)",
        "photo_set": "INSERT INTO photo_set_items (photo_set_id, asset_id, added_at)"
        " VALUES (?, ?, 0)",
        "collection": "INSERT INTO collection_items (collection_id, asset_id, added_at)"
        " VALUES (?, ?, 0)",
    }[kind]
    await many.database.execute(sql, (many.ids["username" if kind == "site" else kind], file))


@pytest.mark.parametrize("kind", _KINDS)
async def test_files_taken_put_in_and_deleted_between_two_pages(many: Many, kind: str) -> None:
    """The first and the last file taken from the thing, one before its page and one after; one of
    each deleted; and a file put in it that no page read."""
    first, last = many.files[0], many.files[-1]
    gone = {many.files[1], many.files[-2]}

    async def look(writes: int) -> None:
        if writes != 3:
            return
        held = await many.held_back()
        assert first in held and last not in held
        for file in (first, last):
            if kind in ("root", "folder"):
                await _moved_out(many, file)
            else:
                await _taken_from(many, kind, file)
        for file in gone:
            await many.database.execute("DELETE FROM assets WHERE id = ?", (file,))
        await _put_in(many, kind, many.beside)

    async with _between_writes(many, look):
        await many.press(kind)
    still = set(many.files) - gone - {first, last} | {many.beside}
    assert await many.held_back() == still
    assert await counts_read.apart(many.database, many.admin) == {}
    await many.whole()


async def test_a_file_tagged_between_two_pages_is_counted_under_the_tag(many: Many) -> None:
    tag = new_id()
    await many.database.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'late', 'late', 0)", (tag,)
    )

    async def look(writes: int) -> None:
        if writes == 3:
            for file in (many.files[0], many.files[-1]):
                await many.database.execute(
                    "INSERT INTO asset_tags (tag_id, asset_id) VALUES (?, ?)", (tag, file)
                )

    async with _between_writes(many, look):
        await many.press("root")
    assert await many.held_back() == set(many.files)
    assert await counts_read.apart(many.database, many.admin) == {}
    await many.whole()


@pytest.mark.parametrize("kind", ["root", "tag"])
async def test_a_show_pressed_while_the_hide_runs_ends_it_shown(many: Many, kind: str) -> None:
    shown: list[asyncio.Task[None]] = []

    async def look(writes: int) -> None:
        if writes == 3:
            shown.append(asyncio.create_task(many.press(kind, hidden=False)))
            await shown[0]
            assert await many.database.fetch_all(_UNDER_WAY) == []

    async with _between_writes(many, look) as writes:
        await many.press(kind)
        assert writes[0] < _WRITES, "the pages went on past the show"
    await many.whole()
    assert await many.held_back() == set()


async def test_a_hide_pressed_again_after_a_show_starts_from_its_first_file(many: Many) -> None:
    async def look(writes: int) -> None:
        if writes == 3:
            await many.write("root", hidden=False)
            # The hide keeps the pages out while it runs, so the show's are run past its lock.
            while await visibility_refill._next_page(
                many.database, visibility_refill.Paced.largest()
            ):
                pass
            assert await many.held_back() == set()
            async with many.database.write() as connection:
                await connection.execute(
                    visibility_hiding._ASK, (many.admin, "root", many.ids["root"], new_id())
                )
                await connection.execute(
                    *hidden_row("root", many.ids["root"], many.admin, hidden=True)
                )

    async with _between_writes(many, look):
        await many.press("root")
    assert await many.held_back() == set(many.files)
    await many.whole()


class _Stopped(Exception):
    pass


@pytest.mark.parametrize(
    ("kind", "after"),
    [*((kind, 3) for kind in _KINDS), ("person", 1), ("person", _WRITES - 1)],
)
async def test_a_stop_between_two_pages_is_finished_by_the_next_start(
    many: Many, kind: str, after: int
) -> None:
    async def look(writes: int) -> None:
        if writes == after:
            raise _Stopped

    async with _between_writes(many, look):
        with pytest.raises(_Stopped):
            await many.press(kind)
    assert len(await many.held_back()) == min((after - 1) * _PAGE, _FILES)
    assert [str(row[0]) for row in await many.database.fetch_all(_UNDER_WAY)] == [kind]
    await many.database.close()

    await many.database.connect()
    await many.database.initialize_schema()
    assert await many.held_back() == set(many.files)
    assert await counts_read.apart(many.database, many.admin) == {}
    await many.whole()


async def test_a_press_given_up_half_way_still_ends_hidden(many: Many) -> None:
    pressing: list[asyncio.Task[None]] = []

    async def look(writes: int) -> None:
        if writes == 3:
            pressing[0].cancel()
            await asyncio.sleep(0)

    async with _between_writes(many, look):
        pressing.append(asyncio.create_task(many.press("root")))
        with pytest.raises(asyncio.CancelledError):
            await pressing[0]
        # Nobody asks for them again: only the run the press left goes on.
        await asyncio.gather(*visibility_hiding._RUNNING[many.database].values())
    assert await many.held_back() == set(many.files)
    await many.whole()


async def test_the_next_hide_finishes_one_a_failed_page_left(many: Many) -> None:
    async def look(writes: int) -> None:
        if writes == 3:
            raise _Stopped

    async with _between_writes(many, look):
        with pytest.raises(_Stopped):
            await many.press("root")
    await many.press("song")
    assert await many.held_back() == set(many.files)
    await many.whole()


async def test_a_hide_of_few_files_and_one_pressed_again_leave_nothing_under_way(
    many: Many,
) -> None:
    async with many.database.write() as connection:
        await connection.execute(
            "DELETE FROM asset_tags WHERE tag_id = ? AND asset_id > ?",
            (many.ids["tag"], many.files[9]),
        )
    await many.settle()
    for _again in range(2):
        await many.press("tag")
        assert await many.held_back() == set(many.files[:10])
        await many.whole()


async def test_a_merge_of_somebody_whose_hide_is_under_way_leaves_none(many: Many) -> None:
    """The User's own state follows the merge, and the triggers on it decide every file."""
    kept = new_id()
    await many.database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, 'kept', 'kept', 0)",
        (kept,),
    )

    async def look(writes: int) -> None:
        if writes == 3:
            async with many.database.write() as connection:
                for sql in (
                    "UPDATE asset_people SET person_id = ? WHERE person_id = ?",
                    "UPDATE OR IGNORE person_user_state SET person_id = ? WHERE person_id = ?",
                ):
                    await connection.execute(sql, (kept, many.ids["person"]))
            assert await many.database.fetch_all(_UNDER_WAY) == []

    async with _between_writes(many, look):
        await many.press("person")
    assert await many.held_back() == set(many.files)
    await many.whole()


async def test_a_folder_made_a_library_folder_is_hidden_again_from_whoever_hid_its_own(
    many: Many,
) -> None:
    """Its files are held back already, so its write holds back none and leaves nothing to page."""
    await many.press("root")
    await many.settle()
    change = SimpleNamespace(folder_id=many.ids["folder"], from_root_id=many.ids["root"])
    async with many.database.write() as connection:
        await rehoming._give_what_reached_it(connection, cast("Any", change), now=0)
        owed = await connection.execute_fetchall(
            "SELECT 1 FROM visibility_owed WHERE user_id = ?", (many.admin,)
        )
        assert list(owed) == []
    state = await many.database.fetch_one(
        "SELECT hidden FROM folder_user_state WHERE user_id = ?", (many.admin,)
    )
    assert state is not None and state["hidden"] == 1
    assert await many.held_back() == set(many.files)
    await many.whole()


async def test_a_page_asks_of_each_file_what_the_whole_hide_reads(many: Many) -> None:
    for kind in _KINDS:
        bound = {"user": many.admin, "object": many.ids[kind]}
        # nosemgrep: sift-no-string-built-sql (module constants)
        whole = await many.database.fetch_all(visibility_hiding.REACH[kind], bound)
        one_by_one = await many.database.fetch_all(
            # nosemgrep: sift-no-string-built-sql (module constants)
            f"SELECT v.id AS asset_id FROM (SELECT id, id AS asset_id FROM assets) v"  # noqa: S608
            f" WHERE EXISTS ({visibility_hiding.REACHES[kind]})",
            {"object": many.ids[kind]},
        )
        assert {row["asset_id"] for row in whole} == {row["asset_id"] for row in one_by_one}, kind
        assert len(whole) == _FILES


async def test_a_library_at_version_forty_seven_gains_the_pages_without_a_rebuild(
    many: Many,
) -> None:
    before = await many.rows()
    async with many.database.write() as connection:
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE visibility_hiding")
        await visibility.initialize(connection, 47)
    assert await many.rows() == before
    await many.press("tag")
    assert await many.held_back() == set(many.files)
    await many.whole()
