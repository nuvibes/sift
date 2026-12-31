# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's rule moves its finished files to another folder, on the queue, and waits for a
target that is away or full.

The two library folders are two folders of one temporary disk, told apart by answering the "same
disk?" question no, so every move here is the copy, the check and the repoint of a real move to
another disk. Free space and a target that is away are faked at the one question each is asked.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import Ended, Ending, JobContext, JobHeld, JobPaused, JobQueue
from sift.kernel.sizes import size_said
from sift.kernel.storage_waits import digest_past_cache
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import DOER, Named, Recorded
from sift.slices.organize import moving, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.moving import (
    AWAY,
    FULL,
    MOVE_FILES,
    Mover,
    MoveReceipts,
    pace_of,
    register_mover,
    waited,
)
from sift.slices.organize.rules import Rule, RuleStore, Timing
from sift.slices.organize.service import Organized, Organizer, OrganizeRefused
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.fixtures import FakeClock

from .conftest import Library

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def two_disks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)


class _Owed:
    """The files the library still owes something, as the import policy would say."""

    def __init__(self) -> None:
        self.owed: set[str] = set()

    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]:
        return {one for one in asset_ids if one in self.owed}


class _Task:
    """The job's context as the task reads it."""

    def __init__(self, payload: dict[str, Any], *, stop: str | None = None) -> None:
        self.job = SimpleNamespace(requested_by=None)
        self.payload = payload
        self.notes: list[str] = []
        self.units: list[int] = []
        self.reported: list[float] = []
        self._stop = stop

    def require_str(self, key: str, why: str) -> str:
        value = self.payload.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(why)
        return value

    async def set_note(self, note: str) -> None:
        self.notes.append(note)

    async def set_units(self, units: int) -> None:
        self.units.append(units)

    async def report_progress(self, fraction: float) -> None:
        self.reported.append(fraction)

    async def raise_if_canceled(self) -> None:
        return None

    def stopping(self) -> str | None:
        return self._stop


@pytest.fixture
async def queue(temp_db: Database) -> JobQueue:
    await temp_db.initialize_schema()
    return JobQueue(temp_db)


@pytest.fixture
def owed() -> _Owed:
    return _Owed()


@pytest.fixture
def told() -> list[list[str]]:
    return []


def _mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    queue: JobQueue,
    access: Repository,
    owed: _Owed,
    told: list[list[str]],
) -> Mover:
    async def touched(ids: Sequence[str]) -> None:
        if ids:
            told.append(list(ids))

    made = Mover(
        organizer,
        RuleStore(temp_db, library_store),
        content_store,
        library_store,
        queue,
        access,
        temp_db,
        finished=owed,
        touched=touched,
    )
    return made


@pytest.fixture
def mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    queue: JobQueue,
    access: Repository,
    owed: _Owed,
    told: list[list[str]],
) -> Mover:
    made = _mover(organizer, temp_db, content_store, library_store, queue, access, owed, told)
    register_mover(made)
    return made


async def _folder(library_store: LibraryStore, library: Library, rel_path: str = "") -> str:
    if rel_path:
        return (await library_store.upsert_folder(library.root.id, rel_path)).id
    top = await library_store.root_folder(library.root.id)
    assert top is not None
    return top.id


async def _rule(
    mover: Mover,
    library_store: LibraryStore,
    source: Library,
    target: Library,
    *,
    at: str = "",
    to: str = "",
    timing: Timing = Timing.FINISHED,
) -> Rule:
    return await mover.rules.put(
        await _folder(library_store, source, at),
        await _folder(library_store, target, to),
        timing,
        now=1,
    )


def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


async def _where(content_store: ContentStore, asset_id: str) -> list[tuple[str, str]]:
    return [(one.root_id, one.rel_path) for one in await content_store.locations(asset_id)]


# --- which rule, and where the file lands ------------------------------------------------------


async def test_the_nearest_rule_above_a_file_is_the_one_that_moves_it(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    outer = await _rule(mover, library_store, managed, second_managed, to="outer")
    inner = await _rule(mover, library_store, managed, second_managed, at="inner", to="inner")
    top = await add_file(managed, "a.mp4")
    deep = await add_file(managed, "inner/b.mkv", source="accepted.mkv")

    outer_placed = await mover.rules.placed(outer)
    inner_placed = await mover.rules.placed(inner)
    assert outer_placed is not None and inner_placed is not None

    assert [one.location.asset_id for one in await mover.ready(outer_placed)] == [top.asset.id]
    assert [one.location.asset_id for one in await mover.ready(inner_placed)] == [deep.asset.id]


async def test_the_folders_below_the_ruled_one_are_kept_at_the_target(
    mover: Mover,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    told: list[list[str]],
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed, at="in", to="kept")
    added = await add_file(managed, "in/a/b/x.mp4")
    # The target folder is there already; the folders below it are not, until the file needs them.
    (second_managed.path / "kept").mkdir()
    task = _Task({"rule_id": rule.id})

    ended = await mover.run(task)  # type: ignore[arg-type]

    assert _files(second_managed.path) == ["kept/a/b/x.mp4"]
    assert _files(managed.path) == []
    assert await _where(content_store, added.asset.id) == [
        (second_managed.root.id, "kept/a/b/x.mp4")
    ]
    folder = await library_store.folder_at(second_managed.root.id, "kept/a/b")
    assert folder is not None
    assert (await content_store.locations(added.asset.id))[0].folder_id == folder.id
    assert task.units == [1] and task.reported == [1.0]
    assert ended == Ended(None, f"Moved 1 file ({size_said(added.location.size_bytes or 0)}).")
    assert told == [[added.asset.id]]
    after = await mover.rules.get(rule.id)
    assert after is not None and replace(after, said_at=rule.said_at) == rule


async def test_a_file_with_work_queued_or_something_lacking_stays_and_a_finished_one_goes(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    owed: _Owed,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    busy = await add_file(managed, "busy.mp4")
    lacking = await add_file(managed, "lacking.mkv", source="accepted.mkv")
    await add_file(managed, "done.webm", source="accepted.webm")
    await queue.enqueue("probe", {"asset_id": busy.asset.id}, require_handler=False)
    owed.owed = {lacking.asset.id}

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert _files(managed.path) == ["busy.mp4", "lacking.mkv"]
    assert _files(second_managed.path) == ["done.webm"]


async def test_the_oldest_finished_file_goes_first(
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    first, second, third = [
        await add_file(managed, name, source=source)
        for name, source in (
            ("a.mp4", "accepted.mp4"),
            ("b.mkv", "accepted.mkv"),
            ("c.webm", "accepted.webm"),
        )
    ]
    # Arrived in the other order from the one they were made in.
    async with temp_db.write() as connection:
        for added, seen in ((first, 30), (second, 10), (third, 20)):
            await connection.execute(
                "UPDATE asset_locations SET first_seen_at = ? WHERE id = ?",
                (seen, added.location.id),
            )
    placed = await mover.rules.placed(rule)
    assert placed is not None

    ready = await mover.ready(placed)

    assert [one.location.asset_id for one in ready] == [
        second.asset.id,
        third.asset.id,
        first.asset.id,
    ]


# --- when ---------------------------------------------------------------------------------------


async def test_a_rule_only_when_pressed_never_moves_by_itself(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    await add_file(managed, "a.mp4")

    assert await mover.look() == 0
    assert await queue.live_payloads(MOVE_FILES) == []


async def test_a_rule_as_files_finish_is_queued_once_while_files_are_ready(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    assert await mover.look() == 0
    await add_file(managed, "a.mp4")

    assert await mover.look() == 1
    assert await mover.look() == 1
    assert await queue.live_payloads(MOVE_FILES) == [{"rule_id": rule.id}]


async def test_move_finished_files_now_queues_every_rule_or_one(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
) -> None:
    one = await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    other = await _rule(mover, library_store, managed, second_managed, at="in", to="in")

    assert len(await mover.press(one.id, by=admin.id)) == 1
    assert len(await mover.press(None, by=admin.id)) == 2
    assert await mover.press("no-such-rule", by=admin.id) == []
    payloads = await queue.live_payloads(MOVE_FILES)
    assert sorted(p["rule_id"] for p in payloads) == sorted([one.id, other.id])


async def test_a_rule_with_nothing_ready_says_so(
    mover: Mover, library_store: LibraryStore, managed: Library, second_managed: Library
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    task = _Task({"rule_id": rule.id})
    ended = await mover.run(task)  # type: ignore[arg-type]
    assert ended == Ended(Ending.NOTHING_TO_DO, moving.NOTHING_READY)


async def test_a_rule_gone_or_whose_folder_went_moves_nothing(
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed, to="gone")
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE move_rules SET target_folder_id = ? WHERE id = ?", ("gone", rule.id)
        )
    gone, moved = _Task({"rule_id": "no-such-rule"}), _Task({"rule_id": rule.id})

    for task, why in ((gone, moving.RULE_GONE), (moved, moving.FOLDER_GONE)):
        ended = await mover.run(task)  # type: ignore[arg-type]
        assert ended == Ended(Ending.NO_LONGER_APPLIES, why)
    assert await mover.look() == 0


# --- a target away or full ---------------------------------------------------------------------


async def test_a_target_that_is_away_holds_the_rule_longer_each_time_and_then_it_moves(
    mover: Mover,
    organizer: Organizer,
    clock: FakeClock,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    away = second_managed.path.with_name("unplugged")
    second_managed.path.rename(away)

    holds = []
    for _ in range(3):
        with pytest.raises(
            JobHeld,
            match=r"Sift can't connect to the destination folder. It tries again automatically.",
        ) as held:
            await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
        holds.append(held.value.retry_in)
        waiting = await mover.rules.get(rule.id)
        assert waiting is not None and waiting.said == AWAY
        # Looked at again while it waits: nothing is queued, so nothing loops.
        assert await mover.look() == 0

    assert holds == [60, 120, 240]
    assert _files(managed.path) == ["a.mp4"]

    away.rename(second_managed.path)
    clock.advance(10_000)
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert _files(second_managed.path) == ["a.mp4"]
    settled = await mover.rules.get(rule.id)
    assert settled is not None and (settled.said, settled.waits, settled.wait_until) == (None, 0, 0)


def test_the_wait_doubles_up_to_an_hour() -> None:
    assert [waited(n) for n in (1, 2, 3, 7, 8, 40)] == [60, 120, 240, 3600, 3600, 3600]


async def test_a_full_target_holds_the_rule_and_moves_nothing(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    monkeypatch.setattr(transfer, "room_for", lambda directory, size: False)

    with pytest.raises(JobHeld) as held:
        await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert str(held.value) == FULL
    assert _files(managed.path) == ["a.mp4"] and _files(second_managed.path) == []


async def test_a_target_that_goes_away_part_way_holds_the_rule(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    asked: list[int] = []

    def room_until_the_copy(directory: Path, size: int) -> bool:
        asked.append(size)
        # Room when asked first; the share is gone once the copy has started.
        if len(asked) > 1:
            shutil.rmtree(second_managed.path)
        return len(asked) == 1

    monkeypatch.setattr(transfer, "room_for", room_until_the_copy)

    with pytest.raises(
        JobHeld,
        match=(
            r"Sift can't connect to the destination folder. It tries again "
            r"automatically."
        ),
    ):
        await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert _files(managed.path) == ["a.mp4"]


async def test_a_file_the_target_refuses_stays_and_the_rule_says_why(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    (second_managed.path / "a.mp4").write_bytes(b"somebody else's")

    ended = await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert (second_managed.path / "a.mp4").read_bytes() == b"somebody else's"
    assert _files(managed.path) == ["a.mp4"]
    said = await mover.rules.get(rule.id)
    assert said is not None and said.said is not None
    assert said.said == (
        '1 file wasn\'t moved. A file or folder named "a.mp4" already exists in '
        "the destination folder, so Sift didn't move the file."
    )
    assert ended == Ended(Ending.PARTLY, f"Moved 0 files (0 B). {said.said}")


async def test_several_files_the_target_refuses_are_counted_in_the_plural(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    for name, source in (("a.mp4", "accepted.mp4"), ("b.webm", "accepted.webm")):
        await add_file(managed, name, source)
        (second_managed.path / name).write_bytes(b"somebody else's")

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    said = await mover.rules.get(rule.id)
    assert said is not None and said.said is not None
    assert said.said == f"2 files weren't moved. {transfer.SAME_NAME}"


async def test_files_that_stay_for_different_reasons_are_counted_by_each(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first reason was said for all of them, and in the system's own words."""
    rule = await _rule(mover, library_store, managed, second_managed)
    names = {"a.mp4": "accepted.mp4", "b.webm": "accepted.webm", "c.mkv": "accepted.mkv"}
    for name, source in names.items():
        await add_file(managed, name, source)
    (second_managed.path / "a.mp4").write_bytes(b"somebody else's")

    def not_there(source: Path, staging: Path) -> tuple[int, str]:
        raise FileNotFoundError(2, "No such file or directory", str(staging))

    monkeypatch.setattr(transfer, "copy_checked", not_there)

    ended = await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    said = await mover.rules.get(rule.id)
    assert said is not None and said.said == (
        "3 files weren't moved. 2 files: Sift couldn't copy the file to "
        "the destination folder because Sift couldn't find the file or folder. "
        '1 file: A file or folder named "a.mp4" already '
        "exists in the destination folder, so Sift didn't move the file."
    )
    assert ended == Ended(Ending.PARTLY, f"Moved 0 files (0 B). {said.said}")


async def test_a_pause_between_two_files_loses_no_file(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")

    with pytest.raises(JobPaused):
        await mover.run(_Task({"rule_id": rule.id}, stop="pause"))  # type: ignore[arg-type]
    assert _files(managed.path) == ["a.mp4"] and _files(second_managed.path) == []


# --- the check, and what stays with the file ---------------------------------------------------


async def test_the_copy_is_read_back_past_the_cache_before_it_is_named(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    read: list[str] = []

    def spied(path: Path, side: Any) -> tuple[int, str, bool]:
        read.append(path.name)
        return digest_past_cache(path, side)

    monkeypatch.setattr("sift.slices.organize.transfer.digest_past_cache", spied)

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert len(read) == 1 and read[0].endswith(transfer.WORKING_SUFFIX)
    assert _files(second_managed.path) == ["a.mp4"]


async def test_people_tags_a_rating_and_a_loop_stay_with_a_moved_file(
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    from sift.kernel.content.user_state import UserStateStore

    rule = await _rule(mover, library_store, managed, second_managed)
    added = await add_file(managed, "a.mp4")
    asset = added.asset.id
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES ('p1', 'Rowan Vale', 1)"
        )
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, 'p1')", (asset,)
        )
        await connection.execute(
            "INSERT INTO tags (id, name, created_at) VALUES ('t1', 'beach', 1)"
        )
        await connection.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, 't1')", (asset,)
        )
        await connection.execute(
            "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_at) "
            "VALUES ('l1', ?, 1000, 2000, 1)",
            (asset,),
        )
    ratings = UserStateStore(temp_db)
    await ratings.set_rating(asset, admin.id, 8)

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert _files(second_managed.path) == ["a.mp4"]
    people = await temp_db.fetch_all(
        "SELECT person_id FROM asset_people WHERE asset_id = ?", (asset,)
    )
    tags = await temp_db.fetch_all("SELECT tag_id FROM asset_tags WHERE asset_id = ?", (asset,))
    loops = await temp_db.fetch_all("SELECT id, start_ms FROM loops WHERE asset_id = ?", (asset,))
    assert [row["person_id"] for row in people] == ["p1"]
    assert [row["tag_id"] for row in tags] == ["t1"]
    assert [(row["id"], row["start_ms"]) for row in loops] == [("l1", 1000)]
    assert (await ratings.state_of(asset, admin.id)).rating == 8


# --- surviving a restart, and a Move somebody pressed -------------------------------------------


async def _run_claimed(queue: JobQueue, mover: Mover) -> None:
    job = await queue.claim("worker-one")
    assert job is not None and job.type == MOVE_FILES
    await mover.run(JobContext(job=job, worker_id="worker-one", queue=queue))


async def test_a_queued_rule_survives_a_restart_and_runs_after_it(
    mover: Mover,
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    owed: _Owed,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    await add_file(managed, "a.mp4")
    await mover.press(rule.id, by=admin.id)

    # A new start: a new queue and a new mover over the same database.
    again = JobQueue(temp_db)
    restarted = _mover(organizer, temp_db, content_store, library_store, again, access, owed, [])
    await _run_claimed(again, restarted)

    assert _files(second_managed.path) == ["a.mp4"] and _files(managed.path) == []


async def test_a_pressed_move_to_another_disk_runs_as_a_task_and_can_be_undone(
    mover: Mover,
    organizer: Organizer,
    queue: JobQueue,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "a.mp4")
    other = await add_file(managed, "b.mkv", source="accepted.mkv")
    target = await _folder(library_store, second_managed)
    assert await organizer.across_disks(added.asset.id, folder_id=target, actor=admin)

    await mover.queue_move(
        [added.asset.id, other.asset.id, "gone"], folder_id=target, by=admin.id, location_id=None
    )
    await _run_claimed(queue, mover)

    assert _files(second_managed.path) == ["a.mp4", "b.mkv"]
    # App History names the person who pressed it, not the task that carried it out.
    receipts = await temp_db.fetch_all(
        "SELECT actor_id, object_id FROM workbench_decisions WHERE queue = 'file-move'"
    )
    assert [tuple(one) for one in receipts] == [(admin.id, target), (admin.id, target)]
    latest = await organizer.undoable(added.asset.id)
    assert latest is not None
    await organizer.undo(latest[0], actor=admin)
    assert _files(managed.path) == ["a.mp4"]


async def test_a_pressed_move_run_again_counts_what_is_already_there_and_waits_for_room(
    mover: Mover,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added = await add_file(managed, "a.mp4")
    other = await add_file(managed, "b.mkv", source="accepted.mkv")
    target = await _folder(library_store, second_managed)
    payload = {
        "actor_id": admin.id,
        "folder_id": target,
        "asset_ids": [added.asset.id, other.asset.id],
        "location_id": added.location.id,
    }
    first = _Task({**payload, "asset_ids": [added.asset.id]})
    await mover.run(first)  # type: ignore[arg-type]
    assert _files(second_managed.path) == ["a.mp4"]

    monkeypatch.setattr(transfer, "room_for", lambda directory, size: False)
    holds = []
    for _ in range(2):
        with pytest.raises(JobHeld) as held:
            await mover.run(_Task(dict(payload)))  # type: ignore[arg-type]
        holds.append(held.value.retry_in)
    assert holds == [60, 120]
    assert _files(managed.path) == ["b.mkv"]


async def test_a_pressed_move_for_somebody_gone_or_a_folder_gone_moves_nothing(
    mover: Mover, managed: Library, add_file: Any, admin: Viewer, library_store: LibraryStore
) -> None:
    added = await add_file(managed, "a.mp4")
    nobody = _Task({"actor_id": "nobody", "folder_id": "x", "asset_ids": [added.asset.id]})
    nowhere = _Task({"actor_id": admin.id, "folder_id": "x", "asset_ids": "not a list"})

    for task, why in ((nobody, moving.NOBODY), (nowhere, moving.FOLDER_GONE)):
        ended = await mover.run(task)  # type: ignore[arg-type]
        assert ended == Ended(Ending.NO_LONGER_APPLIES, why)
    assert _files(managed.path) == ["a.mp4"]


# --- the edges -----------------------------------------------------------------------------------


async def test_a_mover_with_nobody_to_ask_owes_every_file_nothing(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    queue: JobQueue,
    access: Repository,
) -> None:
    async def touched(ids: Sequence[str]) -> None:
        return None

    plain = Mover(
        organizer,
        RuleStore(temp_db, library_store),
        content_store,
        library_store,
        queue,
        access,
        temp_db,
        touched=touched,
    )
    assert await plain.finished.unfinished_among(["a", "b"]) == set()
    assert await plain._cannot_take(None, "a.mp4", 1) == AWAY


async def test_a_picture_whose_archive_is_not_on_the_disk_is_not_ready(
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    """Everything else about it is ready, so only the look at the disk can say no."""
    rule = await _rule(mover, library_store, managed, second_managed)
    added = await add_file(managed, "a.mp4")
    (managed.path / "a.mp4").rename(managed.path / "day.zip")
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET rel_path = 'day.zip/a.mp4', "
            "archive_rel_path = 'day.zip', member_path = 'a.mp4' WHERE id = ?",
            (added.location.id,),
        )
    placed = await mover.rules.placed(rule)
    assert placed is not None
    assert [one.archive for one in await mover.ready(placed)] == ["day.zip"]

    (managed.path / "day.zip").unlink()

    assert await mover.ready(placed) == []


async def test_an_archive_in_a_library_folder_removed_meanwhile_is_not_ready(
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    added = await add_file(managed, "a.mp4")
    (managed.path / "a.mp4").rename(managed.path / "day.zip")
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET rel_path = 'day.zip/a.mp4', "
            "archive_rel_path = 'day.zip', member_path = 'a.mp4' WHERE id = ?",
            (added.location.id,),
        )
    placed = await mover.rules.placed(rule)
    assert placed is not None
    assert [one.archive for one in await mover.ready(placed)] == ["day.zip"]

    monkeypatch.setattr(library_store, "get_root", _nowhere)

    assert await mover.ready(placed) == []


async def test_the_look_keeps_going_until_told_to_stop_and_outlives_a_failure(
    mover: Mover, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    stop = asyncio.Event()
    looks: list[int] = []

    async def look() -> int:
        looks.append(1)
        if len(looks) == 2:
            stop.set()
        raise RuntimeError("a database that went away")

    monkeypatch.setattr(mover, "look", look)
    await asyncio.wait_for(mover.keep_going(stop, every=0.01), EVENTUALLY_SECONDS)
    assert len(looks) == 2


async def test_a_pressed_move_of_one_copy_names_the_copy(
    mover: Mover, queue: JobQueue, admin: Viewer
) -> None:
    await mover.queue_move(["a"], folder_id="f", by=admin.id, location_id="copy")
    (payload,) = await queue.live_payloads(MOVE_FILES)
    assert payload["location_id"] == "copy"


async def test_sifts_own_move_is_refused_as_a_move_is(
    organizer: Organizer, managed: Library, second_managed: Library, add_file: Any
) -> None:
    from sift.slices.organize.service import OrganizeRefused

    added = await add_file(managed, "a.mp4")
    with pytest.raises(OrganizeRefused):
        await organizer.move_to("no-such-copy", root_id=second_managed.root.id, rel_path="a.mp4")
    with pytest.raises(
        OrganizeRefused, match=r"Windows doesn't allow that filename. Choose a different name."
    ):
        await organizer.move_to(added.location.id, root_id=second_managed.root.id, rel_path="../a")
    with pytest.raises(OrganizeRefused, match="already in that folder"):
        await organizer.move_to(added.location.id, root_id=managed.root.id, rel_path="a.mp4")


async def test_a_library_already_carrying_the_rules_table_is_left_as_it_is(
    temp_db: Database,
) -> None:
    from sift.slices.organize.rules import initialize

    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await initialize(connection, 1)
    assert await temp_db.fetch_all("SELECT id FROM move_rules") == []


# --- room on a full disk ------------------------------------------------------------------------


async def test_a_full_disk_queues_the_rules_that_take_finished_files_off_it(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    # The full disk holds the ruled folder, and the folder it moves to is on another one.
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other: other == managed.path)

    room = await mover.make_room(managed.path, 1)

    assert room is not None and room.coming and room.said == moving.MAKING_ROOM
    assert await queue.live_payloads(MOVE_FILES) == [{"rule_id": rule.id}]


async def test_a_full_disk_whose_files_move_only_when_asked_says_so_and_moves_nothing(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _rule(mover, library_store, managed, second_managed, timing=Timing.PRESSED)
    await add_file(managed, "a.mp4")
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other: other == managed.path)

    room = await mover.make_room(managed.path, 1)

    assert room is not None and not room.coming and room.said == moving.ONLY_WHEN_ASKED
    assert await queue.live_payloads(MOVE_FILES) == []


async def test_no_room_is_promised_where_moving_frees_nothing_on_that_disk(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")

    def away(one: Path, other: Path) -> bool:
        return other == managed.path

    # A disk the ruled folder is not on; a target on the same disk; a library folder unread.
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other: False)
    assert await mover.make_room(managed.path, 1) is None
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other: True)
    assert await mover.make_room(managed.path, 1) is None
    monkeypatch.setattr(moving, "same_filesystem", away)
    monkeypatch.setattr(library_store, "get_root", _nowhere)
    assert await mover.make_room(managed.path, 1) is None
    assert await queue.live_payloads(MOVE_FILES) == []


async def _nowhere(root_id: str) -> None:
    del root_id


async def test_a_full_disk_with_nothing_finished_on_it_is_not_helped(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    owed: _Owed,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _rule(mover, library_store, managed, second_managed)
    owed.owed = {(await add_file(managed, "a.mp4")).asset.id}
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other: other == managed.path)

    assert await mover.make_room(managed.path, 1) is None


# --- one move at a time, each in its turn ------------------------------------------------------


async def test_a_long_move_gives_a_waiting_move_its_turn_and_goes_again_behind_it(
    mover: Mover,
    queue: JobQueue,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed, to="far")
    await add_file(managed, "a.mp4")
    await add_file(managed, "b.mkv", source="accepted.mkv")
    other = await add_file(managed, "local/c.mp4")
    local = await _folder(library_store, managed, "elsewhere")
    await mover.queue_move([other.asset.id], folder_id=local, by=admin.id, location_id=None)
    monkeypatch.setattr(moving, "TURN", 0)

    ended = await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    # Nothing moved this run: the waiting move goes first, and the rule's own task is behind it.
    assert ended is not None and ended.ending is None
    assert (ended.said or "").endswith(moving.GAVE_WAY)
    waiting = await queue.queued_payloads(MOVE_FILES)
    assert [one.get("rule_id") for one in waiting] == [None, rule.id]


async def test_a_long_move_with_nobody_waiting_keeps_going(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, managed, second_managed)
    await add_file(managed, "a.mp4")
    await add_file(managed, "b.mkv", source="accepted.mkv")
    monkeypatch.setattr(moving, "TURN", 0)

    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert _files(second_managed.path) == ["a.mp4", "b.mkv"]


async def test_of_a_file_stored_twice_only_the_copy_under_the_rule_is_ready(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    inner = await _rule(mover, library_store, managed, second_managed, at="inner", to="inner")
    ruled = await add_file(managed, "inner/b.mkv", source="accepted.mkv")
    other = await add_file(managed, "elsewhere/b.mkv", source="accepted.mkv")
    assert other.asset.id == ruled.asset.id and other.location.id != ruled.location.id

    placed = await mover.rules.placed(inner)
    assert placed is not None

    assert [one.location.id for one in await mover.ready(placed)] == [ruled.location.id]


async def test_a_move_to_a_library_folder_removed_meanwhile_goes_one_file_at_a_time() -> None:
    assert (await pace_of(None)).width == 1


# --- the line on App History ----------------------------------------------------------------------


def test_a_moves_line_names_the_file_and_the_folder_where_it_knows_them() -> None:
    receipts = MoveReceipts(None, touched=_nowhere)  # type: ignore[arg-type]

    def line(*subjects: Subject, folder: str | None = None) -> tuple[object, ...] | None:
        worded = receipts.worded(
            Recorded(
                id="r",
                queue="file-move",
                payload="{}",
                title="",
                detail="",
                decided_at=0,
                subjects=subjects,
                object_id=folder,
                object_name="Trips",
            )
        )
        return None if worded is None else worded.said

    beach = Subject(kind="asset", id="a1", name="beach.mp4")
    file = Named(kind="asset", id="a1", recorded="beach.mp4")
    trips = Named(kind="folder", id="f1", recorded="Trips", kind_said=True)
    assert line(beach, folder="f1") == (DOER, " moved ", file, " to ", trips)
    assert line(beach) == (DOER, " moved ", file)
    assert line(folder="f1") is None, "a line that names no file is left to the record's own words"


async def test_a_moves_line_draws_no_pictures() -> None:
    receipts = MoveReceipts(None, touched=_nowhere)  # type: ignore[arg-type]
    viewer = Viewer(id="u", role=Role.ADMIN)
    assert await receipts.pictures_of(viewer, '{"moves": ["m1"]}') == ()


async def test_an_archive_no_picture_is_indexed_from_is_not_ready(
    mover: Mover, library_store: LibraryStore, managed: Library, second_managed: Library
) -> None:
    placed = await mover.rules.placed(await _rule(mover, library_store, managed, second_managed))
    assert placed is not None
    waiting: set[str] = set()
    found = await mover._archive_ready(placed, managed.root.id, "day.zip", set(), waiting)
    assert (found, waiting) == (None, set())


async def test_a_file_refused_as_a_library_folder_of_its_rule_leaves_is_not_kept_as_tried(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    placed = await mover.rules.placed(await _rule(mover, library_store, managed, second_managed))
    assert placed is not None
    await add_file(managed, "a.mp4")
    (one,) = await mover.ready(placed)

    async def refuses(*_args: Any) -> None:
        raise OrganizeRefused("the disk refused it")

    async def none(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def kept(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("there is no folder to look at it in")

    monkeypatch.setattr(mover, "_move_ready", refuses)
    monkeypatch.setattr(mover, "_cannot_take", none)
    monkeypatch.setattr(mover, "_bases", none)
    monkeypatch.setattr(mover._left, "refused", kept)
    nobody: Any = None
    tally = moving._Tally(nobody, total=1)
    await mover._one_ready(one, placed, None, tally)
    assert tally.assets == []


async def test_a_move_with_no_line_on_history_counts_none(
    mover: Mover, organizer: Organizer, admin: Viewer, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def moved(asset_id: str, **_kwargs: Any) -> Organized:
        return Organized(asset_id, "l", "one.mp4", None, "m")

    async def told(*_args: Any) -> None:
        return None

    monkeypatch.setattr(organizer, "move", moved)
    nobody: Any = None
    tally = moving._Tally(nobody, total=1)
    monkeypatch.setattr(tally, "moved", told)
    await mover._one_pressed("a", "f", admin, None, tally, 1)
    assert (tally.act, tally.acts) == ("", 0)
