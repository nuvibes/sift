# SPDX-License-Identifier: AGPL-3.0-or-later
"""Under one person, one Site and what a viewer opened, the Folder column counts each name as
choosing it filters, every file in a folder of that name or anywhere below one, for an admin and
for a guest; off the counts kept under it, so its read follows that question's values and no file;
and a guest's read does not follow files they may not see."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility,
)
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access.repository.asset_facets import (
    BY_THING_COLUMNS,
    BY_VIEWED_COLUMNS,
    folders_named,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.tests.test_folder_column_counts_the_subtree import _file, _library
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration

_VIEW = (
    "INSERT INTO asset_user_state (asset_id, user_id, view_count, last_viewed_at, updated_at)"
    " VALUES (?, ?, 1, 1, 0) ON CONFLICT (asset_id, user_id) DO UPDATE SET last_viewed_at = 1"
)
#: Part-way through a long file and never viewed: opened by its resume point alone.
_HELD = (
    "INSERT INTO asset_user_state (asset_id, user_id, resume_ms, updated_at) VALUES (?, ?, ?, 0)"
)
_LONG = 3_600_000
#: The shortest file a resume point opens.
_MINIMUM = 60_000


def _filter(term: Where, *more: Any) -> AssetFilter:
    where = AllOf((term, *more)) if more else term
    return AssetFilter(where=where, resume_min_ms=_MINIMUM)


async def _walls(access: Repository, viewer: Viewer, base: tuple[Where, ...]) -> dict[str, int]:
    """Each name's wall total when it is chosen beside `base`, over the folders it resolves to."""
    named = folders_named(await access.visible_folders(viewer), "", viewer)
    walls: dict[str, int] = {}
    for name, folders in named.items():
        asked = AssetFilter(
            where=AllOf((*base, Where("folder", (0,)))),
            folder_scope=(tuple(folders),),
            resume_min_ms=_MINIMUM,
        )
        total = (await access.visible_assets(viewer, limit=1, asset_filter=asked)).total
        if total:
            walls[name] = total
    return walls


class _Read:
    """A plain connection that counts the statement steps every read takes and keeps its text."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.sent: list[str] = []
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        text = getattr(statement, "sql", statement)
        self.sent.append(text)
        return self.connection.execute(text, params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _things(db: Database, actors: Actors) -> dict[str, str]:
    """One person and one Site on every other file and on both files of the unshared folder; each
    viewer's views of every third file, and one file each opened by its resume point alone."""
    files = [str(row["id"]) for row in await db.fetch_all("SELECT id FROM assets ORDER BY id")]
    person, site, username = new_id(), new_id(), new_id()
    await db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Bryn Calloway', 0)", (person,)
    )
    await db.execute(
        "INSERT INTO sites (id, name, name_sort, parent_id, created_at) VALUES (?, ?, ?, NULL, 0)",
        (site, "Harbor", sort_key("Harbor")),
    )
    await db.execute(
        "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, ?, ?, 0)",
        (username, site, "vela", sort_key("vela")),
    )
    other = await db.fetch_all("SELECT asset_id FROM asset_locations WHERE rel_path LIKE 'mid/%'")
    for asset in {*files[::2], *(str(row["asset_id"]) for row in other)}:
        await _on(db, asset, person, username)
    await db.execute("UPDATE assets SET duration_ms = ?", (_LONG,))
    for n, asset in enumerate(files):
        if n % 3 == 0:
            await db.execute(_VIEW, (asset, actors.admin.id))
        if n % 3 == 1:
            await db.execute(_VIEW, (asset, actors.guest.id))
    # In the deepest folder, which its own folder alone would not count under those above it.
    for viewer in (actors.admin, actors.guest):
        held = await db.fetch_one(
            "SELECT l.asset_id FROM asset_locations l WHERE l.rel_path LIKE 'top/mid/leaf/%'"
            " AND NOT EXISTS (SELECT 1 FROM asset_user_state s"
            " WHERE s.asset_id = l.asset_id AND s.user_id = ?) ORDER BY l.asset_id LIMIT 1",
            (viewer.id,),
        )
        assert held is not None
        await db.execute(_HELD, (str(held["asset_id"]), viewer.id, 120_000))
    return {"person": person, "site": site, "username": username}


async def _on(db: Database, asset: str, person: str, username: str) -> None:
    await db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset, person)
    )
    await db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (asset, username)
    )


def _asked(things: dict[str, str]) -> dict[str, Where]:
    return {
        "person": Where("people", (things["person"],)),
        "site": Where("sites", (things["site"],)),
        "viewed": Where("opened"),
    }


def _kept(thing: str, viewer: Viewer) -> str:
    """The statement the column under `thing` reads its kept counts by."""
    kept = BY_VIEWED_COLUMNS["in"] if thing == "viewed" else BY_THING_COLUMNS[thing]["in"]
    return stored_for(kept, theirs=not viewer.is_admin)


async def _read(db: Database, viewer: Viewer, term: Where) -> tuple[int, list[str], object]:
    read = _Read(db.path)
    try:
        reads = FileReads(cast(Any, read), cast(Any, None))
        column = await reads.facet_counts(viewer, "in", asset_filter=_filter(term))
        return read.steps, read.sent, sorted((one.value, one.count) for one in column)
    finally:
        read.connection.close()


def _walked(sent: list[str]) -> bool:
    """Whether a read went through the files: a column's walk or a name's."""
    return any("COUNT(DISTINCT a.id)" in one for one in sent)


@pytest.mark.parametrize("thing", ["person", "site", "viewed"])
async def test_the_folder_column_under_a_thing_counts_what_choosing_each_folder_shows(
    temp_db: Database, access: Repository, actors: Actors, thing: str
) -> None:
    await _library(temp_db, access, actors)
    term = _asked(await _things(temp_db, actors))[thing]
    for viewer in (actors.admin, actors.guest):
        walls = await _walls(access, viewer, (term,))
        assert walls, viewer.role
        column = await access.facet_counts(viewer, "in", asset_filter=_filter(term))
        assert {one.value: one.count for one in column} == walls, viewer.role
        assert _kept(thing, viewer) in (await _read(temp_db, viewer, term))[1]
    # The top folder holds every level below it; the guest is not shown the second "mid".
    admin = await access.facet_counts(actors.admin, "in", asset_filter=_filter(term))
    guest = await access.facet_counts(actors.guest, "in", asset_filter=_filter(term))
    assert {one.value for one in guest} <= {one.value for one in admin}
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


@pytest.mark.parametrize("thing", ["person", "site", "viewed"])
async def test_the_folder_column_under_a_thing_reads_its_kept_counts_and_no_file(
    temp_db: Database, access: Repository, actors: Actors, thing: str
) -> None:
    """Every folder of each name shown to both viewers, so each name is read off the counts: the
    same steps with 5 and with 205 files outside the question.
    The first 5 come after the question's own files, so no seek of theirs ends its index."""
    library = await _library(temp_db, access, actors)
    term = _asked(await _things(temp_db, actors))[thing]
    other = library["folders"]["other"]
    await access.grant(ObjectType.FOLDER, other, actors.guest.id, Effect.SHARE)
    leaf = library["folders"]["leaf"]
    read: list[dict[str, tuple[int, object]]] = []
    for more in (5, 200):
        for n in range(more):
            path = f"top/mid/leaf/x{more}-{n}"
            await _file(temp_db, library["root"], leaf, path, "image", None)
        read.append({})
        for viewer in (actors.admin, actors.guest):
            steps, sent, rows = await _read(temp_db, viewer, term)
            assert _kept(thing, viewer) in sent and not _walked(sent), viewer.role
            read[-1][viewer.role] = (steps, rows)
    assert read[0] == read[1]


@pytest.mark.parametrize("thing", ["person", "site", "viewed"])
async def test_a_guests_folder_column_under_a_thing_costs_the_same_whatever_hidden_files_it_holds(
    temp_db: Database, access: Repository, actors: Actors, thing: str
) -> None:
    """Files the guest may not see, in folders they are shown and in one they are not, first
    outside the question, then inside it: the guest's read and its answer the same either way;
    an admin's read moves."""
    library = await _library(temp_db, access, actors)
    things = await _things(temp_db, actors)
    term = _asked(things)[thing]
    folders = library["folders"]
    hidden = [
        await _file(temp_db, library["root"], folders["other"], f"mid/h{n}", "video", None)
        for n in range(20)
    ]
    for n in range(20):
        withheld = await _file(
            temp_db, library["root"], folders["leaf"], f"top/mid/leaf/h{n}", "video", None
        )
        await access.grant(ObjectType.ITEM, withheld, actors.guest.id, Effect.RESTRICT)
        hidden.append(withheld)
    guest_before = await _read(temp_db, actors.guest, term)
    admin_before = await _read(temp_db, actors.admin, term)
    for asset in hidden:
        if thing == "viewed":
            await temp_db.execute(_VIEW, (asset, actors.admin.id))
        else:
            await _on(temp_db, asset, things["person"], things["username"])
    guest_after = await _read(temp_db, actors.guest, term)
    assert (guest_after[0], guest_after[2]) == (guest_before[0], guest_before[2])
    if thing != "viewed":
        assert (await _read(temp_db, actors.admin, term))[2] != admin_before[2]


async def test_a_library_at_version_33_drops_its_folder_counts_and_fills_them_after_start(
    temp_db: Database, access: Repository, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The version 34 step: nothing rebuilt, the set made stale so nothing of it is held, and run
    again it changes nothing; the column walks until the old rows are dropped and the fill makes
    the counts whole, then reads them."""
    await _library(temp_db, access, actors)
    term = _asked(await _things(temp_db, actors))["person"]
    async with temp_db.write() as connection:
        # Version 33 kept none of the fourth set's other kinds, nor its marker.
        for kind in ("orientation", "nationality"):
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await connection.execute("DROP TABLE visibility_by_column")
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 33)
    monkeypatch.undo()
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_column")
    assert (str(held["upto"]), int(held["done"])) == (bm.STALE, 0)
    walls = await _walls(access, actors.admin, (term,))
    _, sent, rows = await _read(temp_db, actors.admin, term)
    assert _walked(sent) and dict(cast(Any, rows)) == walls
    await bm.fill_in_background(temp_db)
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []
    _, sent, rows = await _read(temp_db, actors.admin, term)
    assert not _walked(sent) and dict(cast(Any, rows)) == walls
