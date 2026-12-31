# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turns of the access rules a library takes seldom: the steps that only write their triggers
again, a file's own grants, and the reads of App History with nothing to read."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest

import sift.slices.workbench.schema  # noqa: F401 (the record these reads are of)
from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    default_covers,
    folders_gone,
    held_follows,
    held_paths,
    history_entity,
    history_feed,
    history_held_lines,
    history_held_presses,
    visibility,
    visibility_hiding,
    visibility_moving,
    visibility_refill,
    visibility_settled,
    visibility_withdrawing,
)
from sift.kernel.access.granted import held_on_files
from sift.kernel.access.history import Actor, Event
from sift.kernel.audience import NOBODY
from sift.kernel.db import Connection, Database
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.integration

_TRIGGERS = "SELECT name, sql FROM sqlite_master WHERE type IN ('trigger', 'view') ORDER BY name"


async def _made(connection: Connection) -> list[tuple[str, str]]:
    return [
        (str(row["name"]), str(row["sql"])) for row in await connection.execute_fetchall(_TRIGGERS)
    ]


@pytest.mark.parametrize(
    "step",
    [
        visibility.read_only_what_a_thing_going_is_under,
        visibility.page_large_narrowings,
        visibility.lead_with_the_folders_above,
        visibility.add_up_large_losses,
        visibility.pass_over_copies_nobody_has,
        visibility.list_no_file_for_a_show,
    ],
)
async def test_a_step_that_writes_the_triggers_again_leaves_them_as_a_new_library_has_them(
    temp_db: Database, step: Callable[[Connection], Awaitable[None]]
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        before = await _made(connection)
        for _twice in range(2):
            await step(connection)
            assert await _made(connection) == before


async def test_the_step_that_gives_a_held_place_the_row_that_went_keeps_its_rows(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        before = await _made(connection)
        await held_paths.initialize(connection, 1)
        assert await _made(connection) == before


async def test_a_files_own_grants_are_read_for_one_guest(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, world.twin, actors.guest.id, Effect.RESTRICT)
    asked = [world.solo, world.twin, world.loose]
    assert await held_on_files(temp_db, asked, actors.guest.id) == {
        world.solo: {"share"},
        world.twin: {"restrict"},
    }
    assert await held_on_files(temp_db, asked, actors.admin.id) == {}


async def test_a_page_of_presses_the_record_keeps_no_total_of_is_read_line_by_line(
    temp_db: Database, actors: Actors
) -> None:
    values: dict[str, object] = {"viewer": actors.admin.id}
    assert await history_feed._kept_lines(temp_db, values, [["01FIRST", "01TOP"]], "[]") == {}


async def test_only_the_lines_without_words_are_worded() -> None:
    def line(unsaid: str | None, kind: str = "named") -> Event:
        return Event(at=1, actor=Actor.SIFT, actor_name=None, kind=kind, pieces=(), unsaid=unsaid)

    asked: list[Any] = []

    async def lines(rows: Any, _every: Any, _told: Any) -> list[Event]:
        asked.append([row["id"] for row in rows])
        return [line("a"), line("a", "undone")]

    page = cast(Any, SimpleNamespace(rows=[{"id": "a"}, {"id": "b"}], lines=lines))
    said = history_entity._Decided.said
    told = await said(page, [line("a"), line("a", "undone"), line(None)])
    assert ([one.unsaid for one in told], asked) == ([None, None, None], [["a"]])
    assert [one.kind for one in told] == ["named", "undone", "named"]
    alone = [line(None)]
    assert await said(page, alone) == alone and len(asked) == 1


async def test_folders_that_hold_nothing_for_anybody_leave_nothing_kept(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await hide(temp_db, "folder", world.leaf, actors.admin.id)
    await folders_gone.keep_held(temp_db, ["01GONE"])
    assert await temp_db.fetch_all("SELECT 1 FROM held_carried") == []


async def test_a_library_from_before_groups_forgets_no_grant_at_its_start(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.SHARE)
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE acl_group_grants")
        await folders_gone.forget_grants_of_no_place(connection)
    assert len(await temp_db.fetch_all("SELECT 1 FROM acl_grants")) == 1


async def test_a_hold_a_file_was_given_names_the_place_it_left(
    temp_db: Database, world: World, actors: Actors
) -> None:
    """A folder or a library folder that is there, and one nothing on record names any more."""
    through = {world.solo: world.leaf, world.twin: world.root, world.loose: "01GONE"}
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO held_carried (user_id, asset_id, held, at, through)"
            " VALUES (?, ?, 'hidden', 0, ?)",
            [(actors.admin.id, file, place) for file, place in through.items()],
        )
    told = {}
    for file in through:
        [one] = await held_follows.carried(temp_db, file)
        told[file] = (one.kind, one.place_id, one.name is None)
    assert told == {
        world.solo: ("folder", world.leaf, False),
        world.twin: ("root", world.root, False),
        world.loose: (None, None, True),
    }
    # With Hidden locked nothing is said of what is in it.
    assert await held_follows.still_hidden_through(temp_db, actors.admin, world.leaf) == 0
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    opened = replace(actors.admin, show_hidden=True)
    await temp_db.execute(
        "INSERT OR IGNORE INTO held_carried (user_id, asset_id, held, at, through)"
        " VALUES (?, ?, 'hidden', 0, ?)",
        (actors.admin.id, world.solo, world.leaf),
    )
    assert await held_follows.still_hidden_through(temp_db, opened, world.leaf) == 1


@pytest.mark.parametrize("on_disk", [1, 2, 3])
async def test_a_step_of_the_holds_files_carry_is_taken_from_any_version(
    temp_db: Database, on_disk: int
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        before = await _made(connection)
        await held_follows.initialize(connection, on_disk)
        await held_paths.initialize(connection, 2)
        assert await _made(connection) == before


class _Answers:
    """A database that answers each read in turn."""

    def __init__(self, *answers: list[dict[str, object]]) -> None:
        self.answers = list(answers)

    async def fetch_all(self, _statement: str, _values: object = ()) -> list[dict[str, object]]:
        return self.answers.pop(0)


async def test_a_file_in_hidden_is_not_taken_off_its_press_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def row(part: int, thing: str, **more: object) -> dict[str, object]:
        return {"press_id": "p", "part": part, "kind": "asset", "thing": thing, "acts": 1, **more}

    kept = {"kept_acts": 1, "kept_name": "a.mp4", "kept_at": 1, "kept_latest": "d"}

    async def withheld(*_asked: object) -> list[dict[str, object]]:
        return [row(3, "a"), row(2, "a", **kept), row(2, "b", **kept)]

    monkeypatch.setattr(history_held_lines, "acts_withheld", withheld)
    less, _others = await history_held_lines.less_by_press(
        cast(Any, _Answers([], [])), {"viewer": "u"}, ["p"], '[["d", 1]]'
    )
    assert (less["p"].objects_gone, less["p"].gone["asset"], set(less["p"].subjects)) == (
        0,
        1,
        {("asset", "b")},
    )


async def test_a_thing_whose_last_act_told_of_went_between_two_reads_leaves_its_line() -> None:
    def part() -> history_held_lines.Part:
        return history_held_lines.Part(acts=1, name="old", at=1, latest="d")

    listing = history_held_lines.Listing("p", "person", False, {"a": part(), "b": part()})
    newest = {
        "press_id": "p",
        "kind": "person",
        "thing": "a",
        "name": "Ada",
        "at": 7,
        "latest": "e",
    }
    await history_held_lines.settle(
        cast(Any, _Answers([], [newest])), "u", "[]", [listing], shown=5
    )
    assert set(listing.parts) == {"a"}
    ada = listing.parts["a"]
    assert (ada.name, ada.at, ada.latest, ada.settled) == ("Ada", 7, "e", True)


async def test_the_covers_a_hide_moved_are_picked_a_page_at_a_time(
    temp_db: Database, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages: list[list[object]] = []

    async def due(_database: Database) -> list[object]:
        return [1, 2, 3]

    async def pick(_connection: Connection, page: list[object]) -> None:
        pages.append(page)

    monkeypatch.setattr(default_covers, "due", due)
    monkeypatch.setattr(default_covers, "pick_these", pick)
    monkeypatch.setattr(visibility_hiding, "FIRST_COVERS", 1)
    hidden = visibility_hiding._Hide(actors.admin.id, "folder", "01GONE", "now")
    await visibility_hiding._pick_covers(temp_db, hidden)
    assert len(pages) > 1 and [one for page in pages for one in page] == [1, 2, 3]


async def test_a_file_already_in_hidden_is_neither_written_nor_recorded_again(
    temp_db: Database, access: Repository, world: World, actors: Actors
) -> None:
    opened = replace(actors.admin, show_hidden=True)
    for _twice in range(2):
        assert await access.set_asset_vault(opened, world.solo, vault=True)
    acts = await temp_db.fetch_all("SELECT 1 FROM workbench_decisions WHERE verb = 'hidden'")
    assert len(acts) == 1


async def test_a_task_waiting_on_a_move_is_told_of_the_files_each_page_read_out(
    monkeypatch: pytest.MonkeyPatch, temp_db: Database
) -> None:
    waiting, told = [5, 5, 2, 0], []

    async def left(_database: Database) -> int:
        return waiting.pop(0)

    async def page(_database: Database, _paced: object) -> bool:
        return True

    async def settled(files: int) -> None:
        told.append(files)

    async def waits(_statement: str) -> object:
        return 1 if waiting else None

    monkeypatch.setattr(visibility_refill, "_waiting", left)
    monkeypatch.setattr(visibility_refill, "next_page", page)
    monkeypatch.setattr(temp_db, "fetch_one", waits)
    await visibility_refill.until_no_move_waits(temp_db, settled)
    assert told == [3, 2]


async def test_what_is_owed_is_settled_by_a_fold_then_added_up_then_read_again(
    monkeypatch: pytest.MonkeyPatch, temp_db: Database, actors: Actors
) -> None:
    did: list[str] = []
    paced = visibility_refill.Paced.largest()
    paced.folds_first = 1

    async def asked(statement: str, _values: object = ()) -> object:
        if statement == visibility_settled.ANY_FILE_OWED:
            return 1 if len(did) < 3 else None
        return 1 if statement != visibility_refill._REFILLED or len(did) == 2 else None

    def does(name: str, answer: object) -> Callable[..., Awaitable[object]]:
        async def step(*_asked: object, **_more: object) -> object:
            did.append(name)
            return answer

        return step

    async def none_emptied(*_asked: object) -> bool:
        return False

    monkeypatch.setattr(visibility_refill, "PACED", lambda: paced)
    monkeypatch.setattr(visibility_refill, "_drop_emptied", none_emptied)
    monkeypatch.setattr(visibility_refill, "_add_up", does("added up", True))
    monkeypatch.setattr(visibility_refill, "refill_page", does("read again", actors.guest.id))
    monkeypatch.setattr(visibility_settled, "fold_owed", does("folded", NOBODY))
    monkeypatch.setattr(temp_db, "fetch_one", asked)
    await visibility_refill.settle_what_is_owed(temp_db)
    assert did == ["folded", "added up", "read again"]


async def test_a_library_folder_is_taken_after_the_files_of_a_move_that_waits_are_read(
    monkeypatch: pytest.MonkeyPatch, temp_db: Database, world: World, actors: Actors
) -> None:
    read: list[Database] = []

    async def the_waiting(database: Database) -> None:
        read.append(database)

    monkeypatch.setattr(visibility_moving, "ANY_WAITING", "SELECT 1")
    monkeypatch.setattr(visibility_withdrawing, "_read_the_waiting", the_waiting)
    async with visibility_withdrawing.root_taken_first(temp_db, "01GONE"):
        pass
    assert read == [temp_db]
    # Nothing is left to take: the users named are told of the end all the same.
    await visibility_withdrawing.finish_taking(temp_db, [actors.guest.id])


async def test_a_write_that_drops_the_record_of_holds_ends_with_nothing_to_count(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await history_held_presses.settle(connection)
        await connection.execute("DROP TABLE workbench_held_owed")
        await history_held_presses.settle(connection)
        # It is not asked for again by this connection.
        await history_held_presses.settle(connection)
