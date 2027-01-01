# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library folder removed: its files are taken from everybody in pages before the delete, which
then decides nothing for them, and what is left is what the delete alone leaves."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from sift.kernel.access import (
    folders_gone,
    visibility,
    visibility_refill,
    visibility_settled,
    visibility_withdrawing,
)
from sift.kernel.access.viewer import Role
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.testing.built_library import Built
from sift.testing.fixtures import Actors, World, create_user, hide
from sift.testing.library import hidden_row

pytestmark = pytest.mark.anyio

_COPY = (
    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
    " first_seen_at, last_seen_at) SELECT ?, ?, root_id, id, rel_path || ?, ?, 0, 0"
    " FROM folders WHERE id = ?"
)
#: The folder inside the removed library folder's one folder.
_INNER = "0" * 26
_FOLDER = (
    "INSERT INTO folders (id, root_id, parent_id, rel_path, name) SELECT ?, root_id, id,"
    " rel_path || '/inner', 'inner' FROM folders WHERE id = ?"
)
_HIDE_FILE = (
    "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
    " VALUES (?, ?, 1, 0, 0) ON CONFLICT DO UPDATE SET hidden = 1"
)
_SHOWN = "SELECT user_id, asset_id FROM viewer_assets WHERE concealed = 0"
_ROWS = "SELECT user_id, asset_id, concealed FROM viewer_assets"
_KEPT = (
    _ROWS,
    "SELECT user_id, kind, thing_id, known, held FROM gone_from_hidden",
    "SELECT user_id, asset_id, held, through FROM held_carried",
    "SELECT user_id, asset_id, hidden FROM asset_user_state",
    "SELECT subject_user_id, object_type, object_id, effect FROM acl_grants",
    "SELECT user_id, kind, object_id, permitted, concealed FROM viewer_entity_counts",
    "SELECT * FROM viewer_stats",
)


class Coast(NamedTuple):
    """A library folder with files nowhere else, one with a copy in another library folder, and one
    in it twice; one User hides a folder of it and another a file."""

    db: Database
    store: LibraryStore
    root: str
    admin: str
    other: str
    guest: str
    #: A file nowhere else, the one with a copy elsewhere, and the one there twice.
    alone: str
    elsewhere: str
    twice: str

    async def rows(self, sql: str) -> set[tuple[object, ...]]:
        return {tuple(row) for row in await self.db.fetch_all(sql)}

    async def held_kept(self) -> None:
        folders = await self.store.folder_ids_in_root(self.root)
        await folders_gone.keep_held(self.db, folders, root_id=self.root)

    async def removed(self) -> None:
        await self.held_kept()
        assert await self.store.delete_root(self.root, actor=Actor.user(self.admin))

    async def settled(self) -> None:
        while await visibility_refill.next_page(self.db):
            pass
        async with self.db.write() as connection:
            assert await visibility.differences(connection) == []

    async def left(self) -> list[set[tuple[object, ...]]]:
        await self.settled()
        return [await self.rows(sql) for sql in _KEPT]


async def _coast(where: Path, built_library: Built) -> Coast:
    lib = await built_library(900, 2, where / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    [root, away] = [
        str(row["id"])
        for row in await database.fetch_all(
            "SELECT root_id AS id FROM asset_locations GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 2"
        )
    ]
    # The files of a small made-up library folder are all in one folder: a third go to one inside it.
    [top, far] = [
        str(row["id"])
        for row in await database.fetch_all(
            "SELECT DISTINCT folder_id AS id, root_id <> :root FROM asset_locations"
            " WHERE root_id IN (:root, :away) ORDER BY 2",
            {"root": root, "away": away},
        )
    ]
    await database.execute(_FOLDER, (_INNER, top))
    await database.execute(
        "UPDATE asset_locations SET folder_id = ? WHERE id IN (SELECT id FROM asset_locations"
        " WHERE root_id = ? ORDER BY asset_id DESC LIMIT 70)",
        (_INNER, root),
    )
    files = [
        str(row["id"])
        for row in await database.fetch_all(
            "SELECT asset_id AS id FROM asset_locations GROUP BY 1"
            " HAVING COUNT(*) = 1 AND MAX(root_id) = ? AND MAX(folder_id) <> ? ORDER BY 1 LIMIT 4",
            (root, _INNER),
        )
    ]
    alone, elsewhere, twice, hidden = files
    await database.execute(_COPY, (new_id(), elsewhere, "/far.jpg", "far.jpg", far))
    await database.execute(_COPY, (new_id(), twice, "/again.jpg", "again.jpg", _INNER))
    other = await create_user(database, Role.ADMIN)
    await database.execute(*hidden_row("folder", _INNER, lib.admin))
    for file in (hidden, elsewhere):
        await database.execute(_HIDE_FILE, (file, other.id))
    settings = Settings(data_dir=where / "data", cache_dir=where / "cache")
    store = LibraryStore(database, settings)
    made = Coast(database, store, root, lib.admin, other.id, lib.guests[0], alone, elsewhere, twice)
    await made.settled()
    return made


@pytest.fixture
async def coast(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Coast]:
    # Small pages of one size, so a removal of this few files is many of them.
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    monkeypatch.setattr(visibility_withdrawing, "FIRST_PAIRS", 400)
    monkeypatch.setattr(PagePacer, "held", lambda _self, _ms: None)
    made = await _coast(tmp_path, built_library)
    yield made
    await made.db.close()


def _after_each_write(
    monkeypatch: pytest.MonkeyPatch, database: Database, then: Callable[[int], Awaitable[None]]
) -> list[int]:
    """`then` called behind each write but its own, with how many were made."""
    real, made = database.write, [0]
    inside = False

    @asynccontextmanager
    async def write(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        nonlocal inside
        async with real(*args, **kwargs) as connection:
            yield connection
        if not inside:
            inside, made[0] = True, made[0] + 1
            await then(made[0])
            inside = False

    monkeypatch.setattr(database, "write", write)
    return made


async def test_a_removal_in_pages_leaves_what_the_delete_alone_leaves(
    coast: Coast, tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everybody's rows, whose Hidden each file was in, what holds it now, and every count; and no
    write on the way shows anybody a file they were not shown before."""
    beside = await _coast(tmp_path / "beside", built_library)
    await beside.held_kept()
    await beside.db.execute("DELETE FROM library_roots WHERE id = ?", (beside.root,))

    before = await coast.rows(_SHOWN)

    async def nothing_more(_write: int) -> None:
        assert await coast.rows(_SHOWN) <= before

    writes = _after_each_write(monkeypatch, coast.db, nothing_more)
    await coast.removed()
    assert writes[0] > 5
    # The two hands name their Users apart: the second is made by each.
    kept, expected = await coast.left(), await beside.left()
    for ours, theirs in zip(kept, expected, strict=True):
        named = {tuple(coast.other if v == beside.other else v for v in row) for row in theirs}
        assert ours == named
    assert any(row[0] == coast.other and row[1] == "asset" for row in kept[1])
    assert any(row[0] == coast.admin and row[1] == "asset" for row in kept[1])
    # The copy elsewhere is still there, in the Hidden of the one who hid the file.
    assert {(coast.other, coast.elsewhere, 1), (coast.admin, coast.elsewhere, 0)} <= kept[0]
    assert not {row for row in kept[0] if row[1] in (coast.alone, coast.twice)}
    await beside.db.close()


@pytest.mark.parametrize("paged", [True, False], ids=["in pages", "in one statement"])
@pytest.mark.parametrize("hidden", [None, "file", "folder", "root"])
async def test_a_file_there_twice_is_kept_as_hidden_for_whoever_hid_it_and_nobody_else(
    coast: Coast, hidden: str | None, paged: bool
) -> None:
    """Its first place gone, the other is in a library folder no longer there. That holds it back
    from nobody: a mark for a User who never hid it would keep its lines from them."""
    if hidden == "file":
        await coast.db.execute(_HIDE_FILE, (coast.twice, coast.other))
    elif hidden is not None:
        [above] = await coast.db.fetch_all(
            "SELECT parent_id AS folder, root_id AS root FROM folders WHERE id = ?", (_INNER,)
        )
        await coast.db.execute(*hidden_row(hidden, str(above[hidden]), coast.other))
    await coast.settled()
    row = (coast.other, coast.twice, int(hidden is not None))
    assert row in await coast.rows(_ROWS)

    if paged:
        await coast.removed()
    else:
        await coast.held_kept()
        await coast.db.execute("DELETE FROM library_roots WHERE id = ?", (coast.root,))

    marks = {row[:3] for row in await coast.rows(_KEPT[1])}
    assert ((coast.other, "asset", coast.twice) in marks) == (hidden is not None)


async def test_a_file_somebody_changes_between_two_pages_is_gone_all_the_same(
    coast: Coast, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A press on a file already taken decides it again, while its place is there: what comes back
    is what its reader had, and the delete takes it."""
    before = await coast.rows(_SHOWN)
    back: list[bool] = []

    async def pressed(_write: int) -> None:
        theirs = {row[0] for row in await coast.rows(_ROWS) if row[1] == coast.alone}
        if not theirs and not back:
            await coast.db.execute(_HIDE_FILE, (coast.alone, coast.other))
            now = {tuple(row) for row in await coast.rows(_ROWS) if row[1] == coast.alone}
            back.append((coast.other, coast.alone, 1) in now)
        assert await coast.rows(_SHOWN) <= before

    _after_each_write(monkeypatch, coast.db, pressed)
    await coast.removed()
    assert back == [True]
    await coast.settled()
    assert not {row for row in await coast.rows(_ROWS) if row[1] == coast.alone}


async def test_a_removal_stopped_part_way_gives_every_file_back(coast: Coast) -> None:
    before = await coast.rows(_ROWS)
    with pytest.raises(RuntimeError, match="stopped"):
        async with visibility_withdrawing.root_taken_first(coast.db, coast.root):
            taken = {row for row in await coast.rows(_ROWS) if row[1] == coast.alone}
            assert not taken
            raise RuntimeError("stopped")
    await coast.settled()
    assert await coast.rows(_ROWS) == before


async def test_a_copy_nobody_has_the_file_of_costs_no_decision(coast: Coast) -> None:
    """The whole write, once everybody's rows are taken: under half of what it costs with them,
    its files decided once at its end."""

    await coast.held_kept()

    async def steps(*, taken: bool) -> int:
        counted = 0

        def one() -> int:
            nonlocal counted
            counted += 1
            return 0

        try:
            async with coast.db.write() as connection:
                if taken:
                    await connection.execute("DELETE FROM viewer_assets")
                    await connection.execute("DELETE FROM visibility_owed")
                await connection.set_progress_handler(one, 100)
                await connection.execute("DELETE FROM library_roots WHERE id = ?", (coast.root,))
                await visibility_settled.move_counts_once(connection)
                await connection.set_progress_handler(lambda: 0, 0)
                raise RuntimeError
        except RuntimeError:
            return counted

    assert await steps(taken=True) * 2 < await steps(taken=False)


async def test_a_folder_that_holds_no_file_keeps_nothing_as_it_goes(
    temp_db: Database, world: World, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(
        folders_gone, "log", SimpleNamespace(info=lambda event, **_about: said.append(event))
    )
    await hide(temp_db, "folder", world.mid, actors.admin.id)
    await folders_gone.keep_held(temp_db, [new_id()])
    assert said == []


async def test_a_library_without_its_groups_yet_keeps_every_grant_at_a_start(
    temp_db: Database, world: World, actors: Actors
) -> None:
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES ('g', 'folder', 'gone', ?, 'share', 0)",
            (actors.guest.id,),
        )
        await connection.execute("ALTER TABLE acl_group_grants RENAME TO later")
        await folders_gone.forget_grants_of_no_place(connection)
        await connection.execute("ALTER TABLE later RENAME TO acl_group_grants")
        left = "SELECT id FROM acl_grants WHERE id = 'g'"
        assert await connection.execute_fetchall(left)
        await folders_gone.forget_grants_of_no_place(connection)
        assert not await connection.execute_fetchall(left)
