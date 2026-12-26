# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the writes of a delete cost, in the engine's own steps: the largest that a press waits for,
one page of a large one, and never a move that somebody else left waiting."""

from __future__ import annotations

import contextlib
import math
from collections.abc import AsyncIterator
from functools import partial
from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Effect, ObjectType, Repository, visibility_refill
from sift.kernel.access.viewer import Role
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.people import deleting
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.service import PeopleService
from sift.slices.people.tests.test_merge_shown_between_pages import (
    _NATIONALITY,
    _WAITING,
    MANY,
    SETTLED,
    _pages_by_hand,
)
from sift.testing.fixtures import create_user, hide
from sift.testing.writes import count_of, some_files

pytestmark = [pytest.mark.integration, pytest.mark.parametrize("kind", [PERSON, SITE])]

#: Engine steps, in hundreds, for a guest it is shared with and hidden by: every write a press waits
#: for with the most files (2,382 and 4,297 taken), and any one page of five (365 and 682).
A_PRESS = {PERSON: 3000, SITE: 5400}
A_PAGE = {PERSON: 460, SITE: 860}
_ROW = {
    PERSON: "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
    SITE: "INSERT INTO sites (id, name, created_at) VALUES (?, ?, 0)",
}


class _Steps:
    """The engine's steps, in hundreds, of each write opened while it watches."""

    def __init__(self, database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
        self.writes: list[int] = []
        real = database.write

        @contextlib.asynccontextmanager
        async def counted(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
            async with real(*args, **kwargs) as connection:
                steps = 0

                def step() -> int:
                    nonlocal steps
                    steps += 1
                    return 0

                await connection.set_progress_handler(step, 100)
                try:
                    yield connection
                finally:
                    await connection.set_progress_handler(lambda: 0, 0)
                    self.writes.append(steps)

        monkeypatch.setattr(database, "write", counted)


async def _filed(database: Database, access: Repository, kind: str, files: int) -> str:
    """A person or a Site on this many files, shared with a guest and hidden by them, as costly to
    let go as one is; its files on a second one too."""
    one, second = new_id(), new_id()
    under = {one: one, second: second}
    named = await some_files(database, files)
    guest = await create_user(database, Role.GUEST)
    async with database.write() as connection:
        for each in (one, second):
            await connection.execute(
                _ROW[kind],
                (each, each),
            )
            if kind == SITE:
                under[each] = new_id()
                await connection.execute(
                    "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'b', 0)",
                    (under[each], each),
                )
        link = (
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)"
            if kind == PERSON
            else "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"
        )
        await connection.executemany(
            link, [(file, under[each]) for each in (one, second) for file in named]
        )
        root = new_id()
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'Harbor', ?, 0)",
            (root, f"/{root}"),
        )
        await connection.executemany(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, 'one', 0, 0)",
            [(new_id(), file, root, file) for file in named],
        )
    await access.grant(ObjectType(kind), one, guest.id, Effect.SHARE)
    await hide(database, kind, one, guest.id)
    while await visibility_refill.next_page(database):
        pass
    return one


async def test_the_largest_delete_a_press_waits_for_costs_a_press(
    temp_db: Database, access: Repository, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    going = await _filed(temp_db, access, kind, deleting.MOST_WHILE_WAITING)
    admin = await create_user(temp_db, Role.ADMIN)
    service = PeopleService(temp_db, access)
    steps = _Steps(temp_db, monkeypatch)
    delete = service.delete_person if kind == PERSON else service.delete_site
    assert await delete(admin, going)
    assert not await service.still_deleting(kind, going)
    assert sum(steps.writes) <= A_PRESS[kind], steps.writes


async def test_no_write_of_a_large_delete_costs_more_than_its_page(
    temp_db: Database, access: Repository, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    going = await _filed(temp_db, access, kind, 4 * deleting.MOST_WHILE_WAITING)
    admin = await create_user(temp_db, Role.ADMIN)
    monkeypatch.setattr(deleting, "PagePacer", partial(PagePacer, target_ms=math.inf))
    monkeypatch.setattr(deleting, "PAGE_MOST", deleting.PAGE_FIRST)
    steps = _Steps(temp_db, monkeypatch)
    assert await deleting.begin(temp_db, kind, going, actor=Actor.user(admin.id))
    await deleting.carry_out(temp_db, access, kind, going, moved=_nothing)
    assert max(steps.writes) <= A_PAGE[kind], steps.writes


async def _nothing(_rows: int) -> None:
    return None


@pytest.mark.parametrize("when", ["before the press", "after a page", "after the last page"])
async def test_a_delete_never_settles_a_waiting_move_in_a_write_of_its_own(
    temp_db: Database,
    access: Repository,
    kind: str,
    monkeypatch: pytest.MonkeyPatch,
    when: str,
) -> None:
    """Somebody on many other files is given a nationality, before the press or as its pages run."""
    _pages_by_hand(monkeypatch)
    # Files by Users is what makes a change large enough to wait.
    admin = await create_user(temp_db, Role.ADMIN)
    for _each in range(3):
        await create_user(temp_db, Role.GUEST)
    going, another = await _filed(temp_db, access, kind, SETTLED), new_id()
    theirs = await some_files(temp_db, MANY)
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Wren Halloway', 0)", (another,)
        )
        await connection.executemany(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            [(file, another) for file in theirs],
        )
    while await visibility_refill.next_page(temp_db):
        pass
    if when == "before the press":
        await temp_db.execute(_NATIONALITY, ("NO", another))
        assert await count_of(temp_db, _WAITING) == MANY
    settled: list[int] = []
    real = temp_db.write

    async def waiting(connection: Connection) -> int:
        (row,) = await connection.execute_fetchall(_WAITING)
        return int(row["n"])

    @contextlib.asynccontextmanager
    async def counted(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
        async with real(*args, **kwargs) as connection:
            before = await waiting(connection)
            yield connection
            settled.append(before - await waiting(connection))

    monkeypatch.setattr(temp_db, "write", counted)
    assert await deleting.begin(temp_db, kind, going, actor=Actor.user(admin.id))
    given = when == "before the press"

    async def moved(_rows: int) -> None:
        nonlocal given
        if given:
            return
        if when == "after a page" or not await deleting.rows_of(temp_db, kind, going):
            given = True
            await temp_db.execute(_NATIONALITY, ("NO", another))
            assert await count_of(temp_db, _WAITING) == MANY

    await deleting.carry_out(temp_db, access, kind, going, moved=moved)
    assert sum(one for one in settled if one > 0) == MANY
    assert max(settled) <= SETTLED, f"one write settled {max(settled)} files"


async def test_a_site_under_the_one_going_is_parted_from_it_before_the_last_write(
    temp_db: Database, access: Repository, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its many files are taken from whoever saw them through the one going, a page at a time."""
    if kind == PERSON:
        pytest.skip("nobody is under a person")
    going = await _filed(temp_db, access, kind, deleting.PAGE_FIRST)
    child = await _filed(temp_db, access, kind, 4 * deleting.MOST_WHILE_WAITING)
    await temp_db.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (going, child))
    while await visibility_refill.next_page(temp_db):
        pass
    assert not await deleting.small(temp_db, kind, going)
    admin = await create_user(temp_db, Role.ADMIN)
    assert await deleting.begin(temp_db, kind, going, actor=Actor.user(admin.id))
    steps = _Steps(temp_db, monkeypatch)
    await deleting.carry_out(temp_db, access, kind, going, moved=_nothing)
    assert steps.writes[-1] <= A_PAGE[kind], steps.writes
