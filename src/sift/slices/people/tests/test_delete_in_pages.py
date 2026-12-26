# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person or a Site deleted a page of its files per write: what every reader is shown and told
after each write of it, what a stop leaves and what is filed meanwhile, down to the last row."""

from __future__ import annotations

import contextlib
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from functools import partial
from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Effect, ObjectType, Repository, Viewer, merging, visibility
from sift.kernel.access import visibility_refill as refill
from sift.kernel.access.catalog import by_sift, ensure_site, people_named
from sift.kernel.access.viewer import Role
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.kernel.tests.cards_beside_walls import Shelf, settled, through
from sift.slices.people import deleting
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.service import PeopleService
from sift.testing.fixtures import Actors, create_user, hide
from sift.testing.writes import Writes, count_of, some_files

pytestmark = [pytest.mark.integration]

PAGE = 4
MANY = 14
FEW = 3
NAME = "Bryn Calloway"

_ROW = {
    PERSON: "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, 'bryn', 0)",
    SITE: "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, 'bryn', 0)",
}
_USERNAME = "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)"
_FILED = {
    PERSON: "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
    SITE: "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
}
_ON = {
    PERSON: "SELECT COUNT(*) AS n FROM asset_people WHERE person_id = ?",
    SITE: "SELECT COUNT(*) AS n FROM asset_usernames au JOIN usernames u ON u.id = au.username_id"
    " WHERE u.site_id = ?",
}
_THERE = {
    PERSON: "SELECT COUNT(*) AS n FROM people WHERE id = ?",
    SITE: "SELECT COUNT(*) AS n FROM sites WHERE id = ?",
}
_NAMED = {
    PERSON: "SELECT name FROM people WHERE name LIKE ?",
    SITE: "SELECT name FROM sites WHERE name LIKE ?",
}
_MARKS = "SELECT COUNT(*) AS n FROM merging"
_DELETED = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'deleted'"


async def _nothing(_rows: int) -> None:
    return None


@pytest.fixture(autouse=True)
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages of `PAGE`, whatever a write takes on a busy machine, and none run behind the test."""
    monkeypatch.setattr(deleting, "PagePacer", partial(PagePacer, target_ms=math.inf))
    monkeypatch.setattr(deleting, "PAGE_FIRST", PAGE)
    monkeypatch.setattr(deleting, "PAGE_MOST", PAGE)
    monkeypatch.setattr(refill, "RUN_PAGES", False)


class _Library:
    """One person or Site on most files, another on a few of them and on some of its own, a tag on
    half, and a User of every kind of share."""

    def __init__(self, database: Database, access: Repository, kind: str) -> None:
        self.db, self.access, self.kind = database, access, kind
        self.going, self.other, self.tag = new_id(), new_id(), new_id()
        self.under: dict[str, str] = {}
        self.files: list[str] = []
        self.of_going: list[str] = []
        self.who: dict[str, Viewer] = {}

    async def build(self) -> _Library:
        db = self.db
        self.files = await some_files(db, MANY + FEW)
        self.of_going = self.files[:MANY]
        admin = await create_user(db, Role.ADMIN)
        self.who = {
            "admin": admin,
            "shared the one going": await create_user(db, Role.GUEST),
            "shared the tag too": await create_user(db, Role.GUEST),
            "shared everything": await create_user(db, Role.GUEST),
            "restricted from the one going": await create_user(db, Role.GUEST),
        }
        async with db.write() as connection:
            root = new_id()
            await connection.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'R', ?, 0)",
                (root, f"/{root}"),
            )
            await connection.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
                " first_seen_at, last_seen_at) SELECT 'at-' || id, id, ?, id, id, 0, 0 FROM assets",
                (root,),
            )
            await connection.execute(
                "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'lent', 'lent', 0)",
                (self.tag,),
            )
            await connection.executemany(
                "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                [(one, self.tag) for one in self.files[::2]],
            )
            for one, name in ((self.going, NAME), (self.other, "Wren Halloway")):
                await connection.execute(_ROW[self.kind], (one, name))
                self.under[one] = one
                if self.kind == SITE:
                    self.under[one] = new_id()
                    await connection.execute(_USERNAME, (self.under[one], one, "bryn"))
            filed = [(one, self.under[self.going]) for one in self.of_going]
            filed += [(one, self.under[self.other]) for one in self.files[MANY - FEW :]]
            await connection.executemany(_FILED[self.kind], filed)
        shares: tuple[tuple[str, ObjectType, str | None, Effect], ...] = (
            ("shared the one going", ObjectType(self.kind), self.going, Effect.SHARE),
            ("shared the tag too", ObjectType(self.kind), self.going, Effect.SHARE),
            ("shared the tag too", ObjectType.TAG, self.tag, Effect.SHARE),
            ("shared everything", ObjectType.GLOBAL, None, Effect.SHARE),
            ("restricted from the one going", ObjectType.GLOBAL, None, Effect.SHARE),
            ("restricted from the one going", ObjectType(self.kind), self.going, Effect.RESTRICT),
        )
        for name, kind, thing, effect in shares:
            await self.access.grant(kind, thing, self.who[name].id, effect)
        await settled(db)
        return self

    async def shown(self) -> dict[str, set[str]]:
        """The files on each reader's wall, each total and each stored count told by them."""
        walls: dict[str, set[str]] = {}
        for name, viewer in self.who.items():
            page = await self.access.visible_assets(viewer, limit=100)
            walls[name] = {one.asset.id for one in page.items}
            assert page.total == len(walls[name]) == len(page.items), name
        return walls

    async def left(self) -> int:
        return await count_of(self.db, _ON[self.kind], (self.going,))

    async def begin(self) -> bool:
        return await deleting.begin(
            self.db, self.kind, self.going, actor=Actor.user(self.who["admin"].id)
        )

    async def carry_out(self) -> deleting.LetGo:
        return await deleting.carry_out(self.db, self.access, self.kind, self.going, moved=_nothing)


@contextlib.contextmanager
def _after_each_write(
    monkeypatch: pytest.MonkeyPatch, database: Database, look: Callable[[], Awaitable[None]]
) -> Any:
    real = database.write

    @contextlib.asynccontextmanager
    async def looked(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
        async with real(*args, **kwargs) as connection:
            yield connection
        await look()

    with monkeypatch.context() as held:
        held.setattr(database, "write", looked)
        yield


@pytest.fixture
async def library(temp_db: Database, access: Repository, kind: str) -> _Library:
    return await _Library(temp_db, access, kind).build()


both_kinds = pytest.mark.parametrize("kind", [PERSON, SITE])


@both_kinds
@pytest.mark.parametrize("hidden", [False, True], ids=["shown", "in Hidden"])
async def test_after_every_page_each_file_is_as_it_was_or_as_the_whole_delete_leaves_it(
    temp_db: Database, library: _Library, kind: str, hidden: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file is let go of by the page that takes it, never before: whoever may not be shown it
    until then is not told of it by a count either."""
    if hidden:
        await hide(temp_db, kind, library.going, library.who["admin"].id)
        await settled(temp_db)
    before = await library.shown()
    off = set(library.files) - set(library.of_going)
    if hidden:
        assert before["admin"] == off
    assert before["restricted from the one going"] == off
    after = {name: set(library.files) for name in library.who}
    after["shared the one going"] = set()
    after["shared the tag too"] = set(library.files[::2])
    seen: list[int] = []

    async def look() -> None:
        rows = await temp_db.fetch_all(
            "SELECT asset_id FROM asset_people WHERE person_id = ?"
            if kind == PERSON
            else "SELECT asset_id FROM asset_usernames WHERE username_id = ?",
            (library.under[library.going],),
        )
        still = {str(row["asset_id"]) for row in rows}
        seen.append(len(still))
        # The tag's files count by the same rule as the wall does: neither tells of the other.
        for name, wall in (await library.shown()).items():
            assert wall == {
                one for one in library.files if one in (before if one in still else after)[name]
            }, name
            tags = await library.access.visible_tags(library.who[name], [library.tag])
            told = tags[library.tag].asset_count if library.tag in tags else 0
            assert told == len(wall & set(library.files[::2])), name

    with _after_each_write(monkeypatch, temp_db, look):
        assert await library.begin()
        await library.carry_out()

    # Every page was looked at, and none took more than a page's files.
    assert sorted(set(seen), reverse=True) == [14, 10, 6, 2, 0]
    assert await library.shown() == after
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []
    assert await count_of(temp_db, _THERE[kind], (library.going,)) == 0
    assert await count_of(temp_db, _MARKS) == 0


@both_kinds
async def test_a_delete_cut_before_any_of_its_writes_is_finished_by_the_next_run(
    temp_db: Database, library: _Library, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every write fails once, as a crash there would: each run takes up where the last ended."""
    assert await library.begin()
    writes = Writes(temp_db, monkeypatch)
    lefts = [await library.left()]
    cuts = 0
    while True:
        # One write further than the run before it: a run whose rows have all gone writes too.
        writes.fail_at = writes.opened + 1 + cuts
        try:
            await library.carry_out()
        except RuntimeError:
            cuts += 1
            lefts.append(await library.left())
            assert await count_of(temp_db, _MARKS) > 0
            continue
        break
    assert cuts >= 4
    assert lefts == sorted(lefts, reverse=True) and lefts[-1] == 0
    assert await count_of(temp_db, _THERE[kind], (library.going,)) == 0
    assert await count_of(temp_db, _MARKS) == 0
    assert await count_of(temp_db, _DELETED) == 1
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


@both_kinds
async def test_what_is_filed_by_its_id_meanwhile_goes_too_and_by_its_name_makes_a_new_one(
    temp_db: Database, access: Repository, library: _Library, kind: str
) -> None:
    await library.begin()
    late, named = await some_files(temp_db, 2 * PAGE), (await some_files(temp_db, 1))[0]
    service = PeopleService(temp_db, access)
    if kind == PERSON:
        assert await people_named(temp_db, NAME) == []
        new = (await service.create_person(library.who["admin"], NAME, notes=None)).id
        await temp_db.execute(_FILED[PERSON], (named, new))
    else:
        assert await service.site_named(NAME) is None
        new = await ensure_site(temp_db, NAME, made=by_sift("download"))
        under = new_id()
        await temp_db.execute(_USERNAME, (under, new, "bryn"))
        await temp_db.execute(_FILED[SITE], (named, under))
    assert new != library.going
    async with temp_db.write() as connection:
        await connection.executemany(
            _FILED[kind], [(one, library.under[library.going]) for one in late]
        )

    let_go = await library.carry_out()

    assert let_go.files == {*library.of_going, *late}
    assert await count_of(temp_db, _ON[kind], (new,)) == 1
    names = await temp_db.fetch_all(
        _NAMED[kind],
        (f"{NAME}%",),
    )
    assert [row["name"] for row in names] == [NAME]


@both_kinds
async def test_many_files_filed_as_the_last_write_begins_are_let_go_in_pages_first(
    temp_db: Database, library: _Library, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await library.begin()
    late = await some_files(temp_db, 3 * PAGE)
    real = deleting._remove
    asked: list[bool] = []

    async def filed_then_removed(*args: Any) -> bool:
        if not asked:
            async with temp_db.write() as connection:
                await connection.executemany(
                    _FILED[kind], [(one, library.under[library.going]) for one in late]
                )
        asked.append(await real(*args))
        return asked[-1]

    if kind == SITE:
        # Kept there to be filed under: a page of usernames comes before the last write.
        monkeypatch.setattr(
            deleting, "_PAGED", {SITE: deleting._PAGED[SITE][:-1], PERSON: deleting._PAGED[PERSON]}
        )
    monkeypatch.setattr(deleting, "_remove", filed_then_removed)
    let_go = await library.carry_out()
    assert asked == [False, True]
    assert let_go.files == {*library.of_going, *late}


@both_kinds
async def test_two_of_one_name_can_be_going_at_the_same_time(
    temp_db: Database, access: Repository, library: _Library, kind: str
) -> None:
    await library.begin()
    again = new_id()
    await temp_db.execute(_ROW[kind], (again, NAME.upper()))
    actor = Actor.user(library.who["admin"].id)
    assert await deleting.begin(temp_db, kind, again, actor=actor)
    assert not await deleting.begin(temp_db, kind, again, actor=actor)
    third = new_id()
    await temp_db.execute(_ROW[kind], (third, NAME))
    assert [one.id for one in await merging.deleting(temp_db, kind)] == [library.going, again]
    for one in (again, library.going):
        await deleting.carry_out(temp_db, access, kind, one, moved=_nothing)
    assert await count_of(temp_db, _THERE[kind], (third,)) == 1
    assert await count_of(temp_db, _DELETED) == 2


async def test_a_site_under_the_one_going_is_part_of_nothing_and_its_files_stay_filed(
    temp_db: Database, access: Repository
) -> None:
    """The one going gives a User the files of the Site under it, and takes them with it."""
    library = await _Library(temp_db, access, SITE).build()
    await temp_db.execute(
        "UPDATE sites SET parent_id = ? WHERE id = ?", (library.going, library.other)
    )
    await settled(temp_db)
    assert (await library.shown())["shared the one going"] == set(library.files)
    assert not (await library.shown())["restricted from the one going"]
    assert await library.begin()
    # From the press on, the Site under it names no parent.
    assert "parent" not in await PeopleService(temp_db, access).site_record(library.other)
    await library.carry_out()
    await settled(temp_db)
    walls = await library.shown()
    assert walls["shared the one going"] == set()
    assert walls["restricted from the one going"] == set(library.files)
    assert await count_of(temp_db, _ON[SITE], (library.other,)) == 2 * FEW
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


@pytest.mark.parametrize("shut", [False, True], ids=["shown", "in Hidden"])
@both_kinds
async def test_every_card_and_wall_leaves_it_out_all_through(
    temp_db: Database, access: Repository, actors: Actors, kind: str, shut: bool
) -> None:
    shelf = await Shelf(temp_db, kind).build(files=12, kept=2, hidden=1, actors=actors)
    if shut:
        await hide(temp_db, kind, shelf.kept, actors.admin.id)
        await settled(temp_db)
    actor = Actor.user(actors.admin.id)

    async def carry_out() -> int:
        await deleting.carry_out(temp_db, access, kind, shelf.going, moved=_nothing)
        return 1

    await through(
        shelf,
        actors,
        lambda: deleting.begin(temp_db, kind, shelf.going, actor=actor),
        carry_out,
    )


async def test_no_cover_is_picked_for_somebody_going(temp_db: Database, access: Repository) -> None:
    """Sift's own pick follows the first file somebody is on, which every page of a delete moves."""
    library = await _Library(temp_db, access, PERSON).build()
    await temp_db.execute(
        "UPDATE people SET cover_asset_id = ?, cover_by_default = ? WHERE id = ?",
        (library.of_going[0], library.of_going[0], library.going),
    )
    cover = "SELECT cover_asset_id FROM people WHERE id = ?"
    covers = set()

    async def moved(_rows: int) -> None:
        row = await temp_db.fetch_one(cover, (library.going,))
        assert row is not None
        covers.add(row["cover_asset_id"])

    await library.begin()
    await deleting.carry_out(temp_db, access, PERSON, library.going, moved=moved)
    assert covers == {library.of_going[0]}


async def test_a_site_put_under_it_as_the_last_write_begins_is_parted_from_it_first(
    temp_db: Database, access: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = await _Library(temp_db, access, SITE).build()
    await library.begin()
    real = deleting._remove
    asked: list[bool] = []

    async def put_under_then_removed(*args: Any) -> bool:
        if not asked:
            await temp_db.execute(
                "UPDATE sites SET parent_id = ? WHERE id = ?", (library.going, library.other)
            )
        asked.append(await real(*args))
        return asked[-1]

    monkeypatch.setattr(deleting, "_remove", put_under_then_removed)
    await library.carry_out()
    assert asked == [False, True]
    alone = "SELECT COUNT(*) AS n FROM sites WHERE id = ? AND parent_id IS NULL"
    assert await count_of(temp_db, alone, (library.other,)) == 1
