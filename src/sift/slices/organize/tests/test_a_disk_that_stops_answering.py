# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library folder that stops answering part way through a move: the move is given up, only the
disk that stopped is held stuck, and every file is where the index says once it answers again."""

from __future__ import annotations

import errno
import json
import os
from collections.abc import Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes, library_write, uncached
from sift.kernel.access import Repository, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobHeld, JobQueue
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.organize import batch, changing, moving, rules, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.batch import BatchRenamer
from sift.slices.organize.moving import (
    AWAY,
    MAKING_ROOM,
    MOVE_FILES,
    SILENT_NOW,
    Mover,
    MoveReceipts,
    cannot_take,
    pace_of,
    register_mover,
)
from sift.slices.organize.router import _refusal
from sift.slices.organize.rules import RuleRefused, RuleStore
from sift.slices.organize.service import LeftAlone, Organizer, OrganizeRefused
from sift.testing.eventually import until

from .conftest import Library
from .test_batch import _nothing, _Recorder
from .test_moving import _rule, _Task

pytestmark = pytest.mark.anyio


@pytest.fixture
def disks(
    monkeypatch: pytest.MonkeyPatch, managed: Library, second_managed: Library
) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, first=managed.path, second=second_managed.path)
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: one == other)
    yield silent
    silent.release()


@pytest.fixture
def two_folders(managed: Library, second_managed: Library) -> dict[str, Library]:
    return {"first": managed, "second": second_managed}


@pytest.fixture
async def mover(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    temp_db: Database,
) -> Mover:
    await temp_db.initialize_schema()

    async def told(_ids: object) -> None:
        return None

    return Mover(
        organizer,
        RuleStore(temp_db, library_store),
        content_store,
        library_store,
        JobQueue(temp_db),
        access,
        temp_db,
        touched=told,
    )


def _files(*folders: Path) -> list[str]:
    return sorted(one.name for folder in folders for one in folder.rglob("*") if one.is_file())


async def _top(library_store: LibraryStore, library: Library) -> str:
    folder = await library_store.root_folder(library.root.id)
    assert folder is not None
    return folder.id


#: Where a move between two disks stops: what hangs, and the disk it is about.
STEPS: dict[str, tuple[Any, str, str]] = {
    "the file will not open": (transfer, "open", "first"),
    "the copy will not open": (transfer, "open", "second"),
    "the copy's time will not be set": (os, "utime", "second"),
    "the copy will not read back": (uncached, "_range", "second"),
    "the copy will not take its name": (transfer, "place", "second"),
    "the room is not said": (transfer, "room_for", "second"),
}


@pytest.mark.parametrize("step", STEPS)
async def test_a_move_between_disks_blames_the_one_that_stopped_and_leaves_one_file(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    add_file: Any,
    admin: Viewer,
    step: str,
) -> None:
    module, name, silent = STEPS[step]
    managed, second = two_folders["first"], two_folders["second"]
    other = "second" if silent == "first" else "first"
    added = await add_file(managed, "clip.mp4")
    folder_id = await _top(library_store, second)
    disks.hangs(module, name, about=two_folders[silent].path)

    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await organizer.move(added.asset.id, folder_id=folder_id, actor=admin)

    assert stopped.value.storage == silent
    assert lanes.stuck() == {silent: 1}
    assert await lanes.ask(two_folders[other].path / "any", lambda: "answers") == "answers"
    assert (managed.path / "clip.mp4").is_file(), "the first copy is never touched"
    assert await organizer.settle_moves() <= 1

    await disks.answers()
    assert await organizer.settle_moves() == 0
    located = (await content_store.locations(added.asset.id))[0]
    held = await content_store.path_of(located)
    assert held.is_file() and _files(managed.path, second.path) == ["clip.mp4"]
    if located.root_id == managed.root.id:
        await organizer.move(added.asset.id, folder_id=folder_id, actor=admin)
        assert _files(managed.path) == [] and _files(second.path) == ["clip.mp4"]


async def test_a_copy_the_disk_runs_out_of_room_for_is_taken_back_and_said(
    two_folders: dict[str, Library],
    disks: SilentDisk,
    organizer: Organizer,
    library_store: LibraryStore,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Room asked for before the copy and gone before its end."""
    managed, second = two_folders["first"], two_folders["second"]
    added = await add_file(managed, "clip.mp4")
    folder_id = await _top(library_store, second)

    def full(_fd: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OrganizeRefused) as refused:
        await organizer.move(added.asset.id, folder_id=folder_id, actor=admin)
    assert str(refused.value) == transfer.NO_ROOM
    assert _files(managed.path) == ["clip.mp4"] and _files(second.path) == []
    assert lanes.stuck() == {} and await organizer.settle_moves() == 0


@pytest.mark.parametrize("after", [False, True])
async def test_a_rename_that_finishes_after_it_was_given_up_on_is_put_back(
    disks: SilentDisk,
    managed: Library,
    organizer: Organizer,
    add_file: Any,
    admin: Viewer,
    after: bool,
) -> None:
    added = await add_file(managed, "clip.mp4")
    disks.hangs(os, "replace", about=managed.path, after=after)

    with pytest.raises(lanes.StoppedAnswering):
        await organizer.rename(added.asset.id, new_name="later.mp4", actor=admin)

    await disks.answers()
    assert _files(managed.path) == ["clip.mp4"], "whoever asked was told nothing changed"
    await organizer.rename(added.asset.id, new_name="later.mp4", actor=admin)
    assert _files(managed.path) == ["later.mp4"]


async def test_a_produced_file_named_after_it_was_given_up_on_is_removed(
    disks: SilentDisk, managed: Library, organizer: Organizer, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(added.asset.id, filename="cut.mp4", actor=admin)
    staged.working.write_bytes((managed.path / "clip.mp4").read_bytes())
    disks.hangs(os, "replace", about=managed.path, after=True)

    with pytest.raises(lanes.StoppedAnswering):
        await organizer.keep(staged)

    await organizer.discard(staged)
    await disks.answers()
    assert _files(managed.path) == ["clip.mp4"], "the task's next run finds the name free"


async def test_a_scratch_file_goes_even_once_its_disk_has_stopped(
    disks: SilentDisk, managed: Library, organizer: Organizer, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(added.asset.id, filename="cut.mp4", actor=admin)
    staged.working.write_bytes(b"part")
    disks.hangs(os, "unlink", about=managed.path)
    with pytest.raises(lanes.StoppedAnswering):
        await lanes.ask(staged.working, lambda: os.unlink(managed.path / "not-there"))
    await organizer.discard(staged)
    await disks.answers()
    await until(lambda: not staged.working.exists())


async def test_the_task_waits_for_the_target_and_goes_back_in_line_for_the_source(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    mover: Mover,
    library_store: LibraryStore,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(two_folders["first"], "clip.mp4")
    folder_id = await _top(library_store, two_folders["second"])
    payload = {"actor_id": admin.id, "folder_id": folder_id, "asset_ids": [added.asset.id]}
    with pytest.MonkeyPatch.context() as once:
        silent = SilentDisk(once, **{name: one.path for name, one in two_folders.items()})
        silent.hangs(transfer, "open", about=two_folders["second"].path)
        with pytest.raises(
            JobHeld,
            match="Sift can't connect to",
        ):
            await mover.run(_Task(payload))  # type: ignore[arg-type]
        await silent.answers()
    disks.hangs(transfer, "open", about=two_folders["first"].path)
    with pytest.raises(lanes.StoppedAnswering):
        await mover.run(_Task(payload))  # type: ignore[arg-type]
    await disks.answers()
    ended = await mover.run(_Task(payload))  # type: ignore[arg-type]
    assert ended is not None and (ended.said or "").startswith("Moved 1 file")
    assert _files(two_folders["first"].path) == []
    assert _files(two_folders["second"].path) == ["clip.mp4"]


Question = Callable[[Organizer, Mover, str, Viewer, Library], Awaitable[Any]]


#: Each short question organizing asks a library folder: what hangs, who asks it, and what is said.
QUESTIONS: dict[str, tuple[Any, str, Question, Any]] = {
    "whether Sift may write": (
        library_write,
        "check_folder_writable",
        lambda o, m, a, v, lib: o.organizability(a, actor=v),
        lambda said: (said.can_organize, said.reason) == (False, NOT_ANSWERING),
    ),
    "what a folder of a batch is on": (
        organize_service,
        "is_remote",
        lambda o, m, a, v, lib: o.places([a], actor=v),
        lambda said: (
            [one.reason for one in said.values() if isinstance(one, LeftAlone)] == [NOT_ANSWERING]
        ),
    ),
    "whether a target can take a file": (
        transfer,
        "room_for",
        lambda o, m, a, v, lib: cannot_take(lib.root, "x.mp4", 1),
        lambda said: said == AWAY,
    ),
    "how fast a target takes files": (
        moving,
        "pace_for",
        lambda o, m, a, v, lib: pace_of(lib.root),
        lambda said: said.width == 1,
    ),
}


@pytest.mark.parametrize("question", QUESTIONS)
async def test_a_question_that_goes_unanswered_is_an_answer_of_its_own(
    disks: SilentDisk,
    managed: Library,
    organizer: Organizer,
    mover: Mover,
    add_file: Any,
    admin: Viewer,
    question: str,
) -> None:
    module, name, asks, right = QUESTIONS[question]
    added = await add_file(managed, "clip.mp4")
    disks.hangs(module, name, about=managed.path)
    said = await asks(organizer, mover, added.asset.id, admin, managed)
    assert lanes.stuck() == {"first": 1}, "the question was given up, not waited out"
    assert right(said)


async def test_a_batch_whose_folder_will_not_list_is_refused_in_a_sentence(
    disks: SilentDisk,
    managed: Library,
    organizer: Organizer,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    disks.hangs(batch, "_listing", about=managed.path)
    renamer = BatchRenamer(organizer, None, None, touched=None)  # type: ignore[arg-type]
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await renamer.plan([added.asset.id], "{name}", on_clash="skip", actor=admin)
    refused = _refusal(stopped.value)
    assert (refused.status_code, refused.detail) == (409, NOT_ANSWERING)


async def test_a_rule_is_refused_while_a_folder_that_may_hold_it_is_silent(
    disks: SilentDisk, two_folders: dict[str, Library], mover: Mover, tmp_path: Path
) -> None:
    first, second = two_folders["first"].path, two_folders["second"].path
    disks.hangs(rules, "confine", about=first)
    assert await mover.rules.folder_at(str(second)), "another library folder still answers"
    for asked in (tmp_path, first):
        with pytest.raises(
            RuleRefused,
            match="Sift can't connect to",
        ):
            await mover.rules.folder_at(str(asked))


async def test_a_folder_s_other_files_and_its_empty_folders_are_given_up_too(
    disks: SilentDisk, two_folders: dict[str, Library]
) -> None:
    old, new = two_folders["first"].path / "day", two_folders["second"].path / "day"
    (old / "inner").mkdir(parents=True)
    (old / "notes.txt").write_text("kept")
    disks.hangs(transfer, "open", about=new)
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await transfer.carry_the_loose(old, new, "t", set())
    assert stopped.value.storage == "second"
    await disks.answers()
    moved, stayed = await transfer.carry_the_loose(old, new, "t", set())
    assert (moved, stayed.files) == (1, 0)
    assert _files(old, new) == ["notes.txt"]
    assert await transfer.prune(old)


async def test_a_folder_to_move_that_does_not_answer_is_not_planned(
    disks: SilentDisk,
    managed: Library,
    tmp_path: Path,
    settings: Any,
    temp_db: Database,
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    add_file: Any,
) -> None:
    await add_file(managed, "day/clip.mp4")
    folder = await library_store.folder_at(managed.root.id, "day")
    assert folder is not None
    changer = changing.FolderChanger(
        temp_db,
        organizer,
        content_store,
        library_store,
        JobQueue(temp_db),
        RuleStore(temp_db, library_store),
        settings,
    )
    disks.hangs(os.path, "isdir", about=managed.path)
    with pytest.raises(lanes.StoppedAnswering):
        await changer.plan(folder.id, str(tmp_path / "elsewhere"))


async def test_a_batch_leaves_the_file_whose_disk_stopped_and_renames_the_rest(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    organizer: Organizer,
    temp_db: Database,
    add_file: Any,
    admin: Viewer,
) -> None:
    first, second = two_folders["first"], two_folders["second"]
    silent = await add_file(first, "one.mp4")
    answering = await add_file(second, "two.mkv", source="accepted.mkv")
    renamer = BatchRenamer(organizer, temp_db, _Recorder(), touched=_nothing)
    ids = [silent.asset.id, answering.asset.id]
    planned = await renamer.plan(ids, "Trip {n}", on_clash="number", actor=admin)
    disks.hangs(os, "replace", about=first.path)

    applied = await renamer.carry_out(planned, "Trip {n}", actor=admin)

    assert (applied.renamed, applied.skipped, applied.reason) == (1, 1, NOT_ANSWERING)
    assert applied.kept == (batch.Kept(silent.asset.id, "one.mp4", NOT_ANSWERING),)
    await disks.answers()
    assert _files(first.path, second.path) == ["Trip 2.mkv", "one.mp4"]


async def test_an_archive_whose_disk_is_silent_is_ready_once_it_answers(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    add_file: Any,
) -> None:
    first = two_folders["first"]
    rule = await _rule(mover, library_store, first, two_folders["second"])
    added = await add_file(first, "a.mp4")
    (first.path / "a.mp4").rename(first.path / "day.zip")
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET rel_path = 'day.zip/a.mp4', "
            "archive_rel_path = 'day.zip', member_path = 'a.mp4' WHERE id = ?",
            (added.location.id,),
        )
    placed = await mover.rules.placed(rule)
    assert placed is not None
    disks.hangs(moving, "_size_or_none", about=first.path)

    assert await mover.ready(placed) == []

    assert lanes.stuck() == {"first": 1}, "the question was given up, not waited out"
    await disks.answers()
    assert [one.archive for one in await mover.ready(placed)] == ["day.zip"]


async def test_a_full_disk_that_is_silent_is_promised_no_room_until_it_answers(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    mover: Mover,
    library_store: LibraryStore,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    register_mover(mover)
    first = two_folders["first"]
    rule = await _rule(mover, library_store, first, two_folders["second"])
    await add_file(first, "a.mp4")
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other: one == other)
    disks.hangs(moving, "same_filesystem", about=first.path)

    assert await mover.make_room(first.path, 1) is None
    assert await mover._queue.live_payloads(MOVE_FILES) == []

    await disks.answers()
    room = await mover.make_room(first.path, 1)
    assert room is not None and room.said == MAKING_ROOM
    assert await mover._queue.live_payloads(MOVE_FILES) == [{"rule_id": rule.id}]


async def test_a_rule_whose_source_stops_part_way_tells_of_what_it_moved_and_goes_back_in_line(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    mover: Mover,
    temp_db: Database,
    library_store: LibraryStore,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = two_folders["first"], two_folders["second"]
    rule = await _rule(mover, library_store, first, second)
    moved = await add_file(first, "a.mp4")
    held = await add_file(first, "b.mkv", source="accepted.mkv")
    async with temp_db.write() as connection:
        for added, seen in ((moved, 10), (held, 20)):
            await connection.execute(
                "UPDATE asset_locations SET first_seen_at = ? WHERE id = ?",
                (seen, added.location.id),
            )
    told: list[list[str]] = []

    async def touched(ids: Sequence[str]) -> None:
        told.append(list(ids))

    monkeypatch.setattr(mover, "_touched", touched)
    disks.hangs(transfer, "open", about=first.path / "b.mkv")

    with pytest.raises(lanes.StoppedAnswering):
        await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]

    assert told == [[moved.asset.id]]
    assert _files(second.path) == ["a.mp4"]
    await disks.answers()
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    assert _files(second.path) == ["a.mp4", "b.mkv"] and _files(first.path) == []


async def test_an_undo_of_several_moves_puts_back_what_answers_and_says_why_of_the_rest(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    organizer: Organizer,
    library_store: LibraryStore,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: True)
    done = []
    for name, source in (("first", "accepted.mp4"), ("second", "accepted.mkv")):
        added = await add_file(two_folders[name], f"day/{source}", source=source)
        top = await _top(library_store, two_folders[name])
        done.append(await organizer.move(added.asset.id, folder_id=top, actor=admin))
    told: list[Sequence[str]] = []

    async def touched(ids: Sequence[str]) -> None:
        told.append(ids)

    payload = json.dumps({"moves": [one.move_id for one in done]})
    disks.hangs(os, "replace", about=two_folders["second"].path)

    answer = await MoveReceipts(organizer, touched=touched).reverse(admin, "receipt-1", payload)

    assert (answer.put_back, answer.of, answer.said) == (
        1,
        2,
        "Sift moved 1 of 2 files back. The other file wasn't moved back. " + SILENT_NOW,
    )
    assert told == [[done[0].asset_id]]
    await disks.answers()
    assert (two_folders["first"].path / "day" / "accepted.mp4").is_file()
    assert (two_folders["second"].path / "accepted.mkv").is_file()


async def test_an_undo_into_a_library_folder_that_does_not_answer_is_refused_by_its_name(
    disks: SilentDisk,
    two_folders: dict[str, Library],
    organizer: Organizer,
    library_store: LibraryStore,
    add_file: Any,
    admin: Viewer,
) -> None:
    first, second = two_folders["first"], two_folders["second"]
    added = await add_file(first, "clip.mp4")
    top = await _top(library_store, second)
    done = await organizer.move(added.asset.id, folder_id=top, actor=admin)
    disks.hangs(os.path, "isdir", about=first.path)

    with pytest.raises(OrganizeRefused, match="Sift can't connect to the library folder '"):
        await organizer.undo(done.move_id, actor=admin)

    assert _files(second.path) == ["clip.mp4"]
    await disks.answers()
    await organizer.undo(done.move_id, actor=admin)
    assert _files(first.path) == ["clip.mp4"] and _files(second.path) == []
