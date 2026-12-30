# SPDX-License-Identifier: AGPL-3.0-or-later
"""An Undo of a rule's move lasts, and takes the folders the move created at its target."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import Ended, JobQueue
from sift.kernel.vocabulary import MOVE_QUEUE
from sift.slices.organize import moving, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.moving import (
    LEFT_AFTER_UNDO,
    MOVE_FILES,
    Mover,
    MoveReceipts,
    register_mover,
)
from sift.slices.organize.rules import Rule, RuleStore, Timing
from sift.slices.organize.service import Organizer
from sift.testing.fixtures import FakeClock

from .conftest import Library

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True, params=["one disk", "two disks"])
def disks(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    same = request.param == "one disk"
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: same)


class _Task:
    """The job's context as a rule's run reads it."""

    def __init__(self, rule: Rule, *, by: str | None) -> None:
        self.job = SimpleNamespace(requested_by=by)
        self.payload: dict[str, Any] = {"rule_id": rule.id}

    async def set_units(self, units: int) -> None:
        return None

    async def report_progress(self, fraction: float) -> None:
        return None

    async def raise_if_canceled(self) -> None:
        return None

    def stopping(self) -> str | None:
        return None


async def _untold(ids: Sequence[str]) -> None:
    return None


Make = Callable[[], tuple[Mover, Organizer]]


@pytest.fixture
async def made(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    clock: FakeClock,
) -> Make:
    """A mover and its organizer, as each start of Sift builds them."""
    await temp_db.initialize_schema()

    def make() -> tuple[Mover, Organizer]:
        organizer = Organizer(temp_db, content_store, library_store, access, clock=clock.now)
        queue = JobQueue(temp_db)
        rules = RuleStore(temp_db, library_store)
        mover = Mover(
            organizer,
            rules,
            content_store,
            library_store,
            queue,
            access,
            temp_db,
            touched=_untold,
        )
        return mover, organizer

    return make


@pytest.fixture
def start(made: Make) -> tuple[Mover, Organizer]:
    mover, organizer = made()
    register_mover(mover)
    return mover, organizer


@pytest.fixture
async def rule(
    start: tuple[Mover, Organizer],
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
) -> Rule:
    (managed.path / "in").mkdir()
    (second_managed.path / "kept").mkdir()
    source = await library_store.upsert_folder(managed.root.id, "in")
    target = await library_store.upsert_folder(second_managed.root.id, "kept")
    return await start[0].rules.put(source.id, target.id, Timing.FINISHED, now=1)


async def _run(mover: Mover, rule: Rule, *, by: str | None = None) -> Ended | None:
    return await mover.run(_Task(rule, by=by))  # type: ignore[arg-type]


async def _undo_all(database: Database, organizer: Organizer, admin: Viewer) -> str | None:
    """Undo every file's line, newest first, as App History does; what the last one said."""
    said = None
    for line in reversed(await _lines(database)):
        receipts = MoveReceipts(organizer, touched=_untold)
        said = (await receipts.reverse(admin, line["id"], line["payload"])).said
    return said


async def _lines(database: Database) -> list[Any]:
    """The files' own lines of App History."""
    return list(
        await database.fetch_all(
            "SELECT * FROM workbench_decisions WHERE queue = ? AND verb = 'moved' ORDER BY id",
            (MOVE_QUEUE,),
        )
    )


def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def _folders(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_dir())


@pytest.fixture
async def undone(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    admin: Viewer,
    add_file: Any,
) -> Any:
    """One file the rule moved and an Undo put back."""
    added = await add_file(managed, "in/a/b/one.mp4")
    await _run(start[0], rule)
    assert _files(managed.path) == []
    await _undo_all(temp_db, start[1], admin)
    assert _files(managed.path) == ["in/a/b/one.mp4"]
    return added


# --- the rule leaves it ------------------------------------------------------------------------


async def test_the_rules_next_look_takes_nothing_an_undo_put_back(
    start: tuple[Mover, Organizer], rule: Rule, managed: Library, undone: Any
) -> None:
    assert await start[0].look() == 0
    await _run(start[0], rule)
    assert _files(managed.path) == ["in/a/b/one.mp4"]


async def test_it_is_left_after_a_restart_too(
    made: Make, rule: Rule, managed: Library, undone: Any
) -> None:
    mover, _organizer = made()
    assert await mover.look() == 0


async def test_a_new_file_beside_it_goes_and_it_stays(
    start: tuple[Mover, Organizer], rule: Rule, managed: Library, undone: Any, add_file: Any
) -> None:
    await add_file(managed, "in/two.jpg", source="accepted.jpg")

    assert await start[0].look() == 1
    await _run(start[0], rule)

    assert _files(managed.path) == ["in/a/b/one.mp4"]


async def _written_to(database: Database, added: Any, at: float) -> None:
    async with database.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET mtime = ? WHERE id = ?", (int(at), added.location.id)
        )


async def test_a_file_written_to_since_is_taken(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    clock: FakeClock,
    undone: Any,
) -> None:
    await _written_to(temp_db, undone, clock.now() + 5)
    clock.advance(10)

    assert await start[0].look() == 1
    await _run(start[0], rule)

    assert _files(managed.path) == []


async def test_a_time_still_to_come_is_no_change(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    clock: FakeClock,
    undone: Any,
) -> None:
    """A camera whose clock is ahead."""
    await _written_to(temp_db, undone, clock.now() + 9_000)
    assert await start[0].look() == 0


async def test_another_file_under_the_same_name_is_taken(
    start: tuple[Mover, Organizer], rule: Rule, managed: Library, undone: Any, add_file: Any
) -> None:
    """Other bytes, whatever their time: the scan gives them another id."""
    await add_file(managed, "in/a/b/one.mp4", source="accepted.mkv")

    assert await start[0].look() == 1


async def test_a_file_somebody_moved_away_and_back_has_arrived_anew(
    start: tuple[Mover, Organizer],
    rule: Rule,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    undone: Any,
) -> None:
    top = await library_store.root_folder(managed.root.id)
    ruled = await library_store.folder_at(managed.root.id, "in")
    assert top is not None and ruled is not None
    await start[1].move(undone.asset.id, folder_id=top.id, actor=admin)
    await start[1].move(undone.asset.id, folder_id=ruled.id, actor=admin)

    assert await start[0].look() == 1


async def test_an_undo_of_a_persons_own_move_holds_no_rule_back(
    start: tuple[Mover, Organizer],
    rule: Rule,
    library_store: LibraryStore,
    managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    added = await add_file(managed, "in/one.mp4")
    top = await library_store.root_folder(managed.root.id)
    assert top is not None
    done = await start[1].move(added.asset.id, folder_id=top.id, actor=admin)
    await start[1].undo(done.move_id, actor=admin)

    assert await start[0].look() == 1


async def test_a_new_name_is_no_change(
    start: tuple[Mover, Organizer], rule: Rule, admin: Viewer, undone: Any
) -> None:
    await start[1].rename(undone.asset.id, new_name="beach.mp4", actor=admin)
    assert await start[0].look() == 0


# --- Move now takes it --------------------------------------------------------------------------


async def test_move_now_takes_it_and_an_undo_of_that_lasts_as_well(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    admin: Viewer,
    undone: Any,
) -> None:
    mover, organizer = start
    await mover.press(rule.id, by=admin.id)
    await _run(mover, rule, by=admin.id)
    assert _files(managed.path) == []

    move = await organizer.last_move(undone.asset.id)
    assert move is not None
    await organizer.undo(move, actor=admin)

    assert await mover.look() == 0
    await _run(mover, rule)
    assert _files(managed.path) == ["in/a/b/one.mp4"]


async def test_a_press_while_the_rules_own_task_waits_is_not_lost(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    admin: Viewer,
    add_file: Any,
    undone: Any,
) -> None:
    """The press joins the task that is queued already, which nobody asked for."""
    await add_file(managed, "in/two.jpg", source="accepted.jpg")
    assert await start[0].look() == 1
    await start[0].press(rule.id, by=admin.id)
    assert len(await JobQueue(temp_db).live_payloads(MOVE_FILES)) == 1

    await _run(start[0], rule)

    assert _files(managed.path) == []


async def test_a_press_during_a_run_counts_for_the_next_one(
    start: tuple[Mover, Organizer],
    rule: Rule,
    managed: Library,
    admin: Viewer,
    add_file: Any,
    undone: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_file(managed, "in/two.jpg", source="accepted.jpg")
    move_to = start[1].move_to

    async def pressed_meanwhile(*args: Any, **named: Any) -> Any:
        await start[0].press(rule.id, by=admin.id)
        return await move_to(*args, **named)

    monkeypatch.setattr(start[1], "move_to", pressed_meanwhile)
    await _run(start[0], rule)
    monkeypatch.undo()
    assert _files(managed.path) == ["in/a/b/one.mp4"]

    await _run(start[0], rule)

    assert _files(managed.path) == []


async def test_a_pressed_run_that_gives_way_goes_on_as_pressed(
    start: tuple[Mover, Organizer],
    rule: Rule,
    managed: Library,
    admin: Viewer,
    undone: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def another_waits(_type: str) -> list[dict[str, str]]:
        return [{"rule_id": "another"}]

    monkeypatch.setattr(moving, "TURN", 0)
    monkeypatch.setattr(start[0]._queue, "queued_payloads", another_waits)
    await _run(start[0], rule, by=admin.id)
    monkeypatch.undo()
    assert _files(managed.path) == ["in/a/b/one.mp4"]

    await _run(start[0], rule)

    assert _files(managed.path) == []


# --- what the Undo leaves and says --------------------------------------------------------------


async def test_every_file_a_rule_moves_has_its_line_in_app_history(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    add_file: Any,
) -> None:
    await add_file(managed, "in/a/one.mp4")
    await add_file(managed, "in/two.jpg", source="accepted.jpg")

    await _run(start[0], rule)

    lines = await _lines(temp_db)
    assert [one["title"] for one in lines] == ["Moved one.mp4", "Moved two.jpg"]
    assert {(one["actor_kind"], one["actor_id"], one["object_kind"]) for one in lines} == {
        ("sift", "move_rule", "folder")
    }
    assert "made" not in json.loads(lines[1]["payload"]), "that folder was there already"


async def test_the_undo_says_how_long_it_lasts(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    await add_file(managed, "in/a/one.mp4")
    await _run(start[0], rule)
    assert await _undo_all(temp_db, start[1], admin) == LEFT_AFTER_UNDO

    await start[0].press(rule.id, by=admin.id)
    await add_file(managed, "in/a/two.jpg", source="accepted.jpg")
    await _run(start[0], rule, by=admin.id)
    emptied = await temp_db.fetch_one(
        "SELECT * FROM workbench_decisions WHERE queue = ? AND verb = 'decided' ORDER BY id DESC",
        (MOVE_QUEUE,),
    )
    assert emptied is not None
    receipts = MoveReceipts(start[1], touched=_untold)
    answer = await receipts.reverse(admin, emptied["id"], emptied["payload"])

    assert (answer.put_back, answer.said) == (2, LEFT_AFTER_UNDO)
    assert all(one["reversed_at"] is not None for one in (await _lines(temp_db))[-2:])


async def test_the_emptied_folders_line_is_undone_with_the_last_of_its_files(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    """Else it offers an Undo with nothing left to put back."""
    await add_file(managed, "in/a/one.mp4")
    await add_file(managed, "in/b/two.jpg", source="accepted.jpg")
    await _run(start[0], rule)
    receipts = MoveReceipts(start[1], touched=_untold)

    stood = []
    for line in await _lines(temp_db):
        await receipts.reverse(admin, line["id"], line["payload"])
        emptied = await temp_db.fetch_one(
            "SELECT reversed_at FROM workbench_decisions WHERE verb = 'decided'"
        )
        assert emptied is not None
        stood.append(emptied["reversed_at"] is None)

    assert stood == [True, False]


async def test_a_persons_own_move_says_nothing_of_a_rule(
    start: tuple[Mover, Organizer],
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    added = await add_file(managed, "one.mp4")
    (second_managed.path / "mine").mkdir()
    folder = await library_store.upsert_folder(second_managed.root.id, "mine")
    done = await start[1].move(added.asset.id, folder_id=folder.id, actor=admin)
    receipts = MoveReceipts(start[1], touched=_untold)

    answer = await receipts.reverse(admin, "r", json.dumps({"moves": [done.move_id]}))

    assert (answer.put_back, answer.said) == (1, None)
    assert (second_managed.path / "mine").is_dir()


async def test_the_folders_the_move_created_at_the_target_go(
    second_managed: Library, library_store: LibraryStore, undone: Any
) -> None:
    assert _folders(second_managed.path) == ["kept"]
    assert await library_store.folder_at(second_managed.root.id, "kept/a") is None


async def test_the_last_file_out_takes_the_folder_whoever_was_first_in(
    start: tuple[Mover, Organizer],
    made: Make,
    rule: Rule,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    """Also over a restart between the two moves."""
    first = await add_file(managed, "in/a/one.mp4")
    await _run(start[0], rule)
    mover, organizer = made()
    second = await add_file(managed, "in/a/two.jpg", source="accepted.jpg")
    await _run(mover, rule)

    for one, left in ((first, ["kept", "kept/a"]), (second, ["kept"])):
        move = await organizer.last_move(one.asset.id)
        assert move is not None
        await organizer.undo(move, actor=admin)
        assert _folders(second_managed.path) == left


async def test_a_target_folder_holding_a_file_sift_does_not_know_stays(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    await add_file(managed, "in/a/b/one.mp4")
    await _run(start[0], rule)
    (second_managed.path / "kept/a/notes.txt").write_text("mine")

    await _undo_all(temp_db, start[1], admin)

    assert _files(second_managed.path) == ["kept/a/notes.txt"]
    assert _folders(second_managed.path) == ["kept", "kept/a"]


async def test_a_folder_that_was_there_before_the_move_stays(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    (second_managed.path / "kept/a").mkdir()
    await add_file(managed, "in/a/b/one.mp4")
    await _run(start[0], rule)

    await _undo_all(temp_db, start[1], admin)

    assert _folders(second_managed.path) == ["kept", "kept/a"]


async def test_a_created_folder_with_a_rule_or_sharing_of_its_own_stays(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    library_store: LibraryStore,
    access: Repository,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    guest: Viewer,
    add_file: Any,
) -> None:
    await add_file(managed, "in/shared/one.mp4")
    await add_file(managed, "in/ruled/two.jpg", source="accepted.jpg")
    await _run(start[0], rule)
    shared = await library_store.folder_at(second_managed.root.id, "kept/shared")
    ruled = await library_store.folder_at(second_managed.root.id, "kept/ruled")
    top = await library_store.upsert_folder(managed.root.id, "elsewhere")
    assert shared is not None and ruled is not None
    await access.grant(ObjectType.FOLDER, shared.id, guest.id, Effect.RESTRICT)
    await start[0].rules.put(top.id, ruled.id, Timing.PRESSED, now=2)

    await _undo_all(temp_db, start[1], admin)

    assert _folders(second_managed.path) == ["kept", "kept/ruled", "kept/shared"]


async def test_a_disk_that_stops_answering_leaves_the_folder_and_the_undo_stands(
    start: tuple[Mover, Organizer],
    rule: Rule,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_file(managed, "in/a/one.mp4")
    await _run(start[0], rule)

    def silent(directory: Path) -> bool:
        raise lanes.StoppedAnswering(directory, "disk")

    monkeypatch.setattr(transfer, "remove_empty", silent)

    assert await _undo_all(temp_db, start[1], admin) == LEFT_AFTER_UNDO
    assert _files(managed.path) == ["in/a/one.mp4"]
    assert _folders(second_managed.path) == ["kept", "kept/a"]
