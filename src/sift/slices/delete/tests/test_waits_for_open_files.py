# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete handed to a task waits for the files a program has open, once for all of them, says so
on its row, and is stopped or carried on from there with no file counted twice."""

from __future__ import annotations

import errno
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import IO, Any

import pytest

from sift.kernel import library_write
from sift.kernel.access import Repository, Viewer
from sift.kernel.content import ContentStore, FolderRow
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
)
from sift.slices.delete import service, task, unlinking
from sift.slices.delete.clearing import Clearing
from sift.slices.delete.service import Deleter, _Tally
from sift.slices.delete.tests import test_a_large_folder_goes_exactly as folders
from sift.slices.delete.tests import test_task as selections
from sift.slices.delete.tests.conftest import Library
from sift.slices.delete.unlinking import HeldWait

FILES, _again, _names, _row = folders.FILES, folders._again, folders._names, folders._row
claimed, filed, forgets, press, run = (
    folders.claimed,
    folders.filed,
    folders.forgets,
    folders.press,
    folders.run,
)
context_of = selections.context_of

#: How many tries the clock of these tests gives a wait: it goes on a second at each look.
TRIES = 6


class Held:
    """The files a program has open, by name, and what happens as the row says it waits."""

    def __init__(self) -> None:
        self.names: set[str] = set()
        self.tried: list[str] = []
        self.said: list[str] = []
        #: Where the bar stood each time.
        self.bars: list[float] = []
        self.then: Callable[[], None] = lambda: None

    def unlink(self, path: Path) -> None:
        if path.name in self.names:
            self.tried.append(path.name)
            raise OSError(errno.EBUSY, "in use", str(path))
        path.unlink()

    def free(self) -> None:
        self.names.clear()


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> Iterator[Held]:
    held = Held()
    moved = JobContext.set_progress
    looked = iter(range(1_000_000))

    async def noted(self: JobContext, fraction: float, words: str | None = None) -> None:
        await moved(self, fraction, words)
        if words is not None and words.startswith("Waiting for "):
            row = await _row(self.queue, self.job.id)
            assert (row.note, row.progress) == (words, fraction)
            held.said.append(words)
            held.bars.append(fraction)
            held.then()

    monkeypatch.setattr(JobContext, "set_progress", noted)
    monkeypatch.setattr(service, "_unlink", held.unlink)
    monkeypatch.setattr(unlinking, "HELD_WAIT_SECONDS", float(TRIES - 1))
    monkeypatch.setattr(library_write, "HELD_TRY_SECONDS", 0.0)
    monkeypatch.setattr(library_write, "time", SimpleNamespace(monotonic=lambda: next(looked)))
    yield held


def _stopped(monkeypatch: pytest.MonkeyPatch, why: str | None) -> None:
    monkeypatch.setattr(JobContext, "stopping", lambda _self: why)


ONE = "Waiting for 1 file that is open in another program."


async def test_a_folder_goes_whole_once_its_open_files_are_closed(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    held: Held,
) -> None:
    held.names = {"clip03.mp4", "clip20.mp4"}
    first = iter([lambda: held.names.discard("clip03.mp4"), held.free])
    held.then = lambda: next(first)()
    said = await press(filed[0], admin)

    await run(await claimed())

    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."
    assert not (managed.path / "harbor").exists()
    assert held.said == ["Waiting for 2 files that are open in another program.", ONE]
    assert held.bars == [(FILES - 2) / FILES, (FILES - 1) / FILES]


async def test_a_folder_with_a_file_open_past_the_wait_fails_as_it_did(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    held: Held,
) -> None:
    held.names = {"clip03.mp4"}
    await press(filed[0], admin)
    context = await claimed()

    with pytest.raises(JobFailedPermanently) as failed:
        await run(context)

    assert str(failed.value) == (
        f"Deleted {FILES - 1} files from disk. 1 file is open in another program and stayed."
    )
    assert _names(managed.path / "harbor") == {"clip03.mp4"}
    assert held.tried == ["clip03.mp4"] * (1 + TRIES - 1)
    assert held.said == [ONE]


async def test_a_cancel_ends_a_folders_wait_at_once(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    job_queue: JobQueue,
    held: Held,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held.names = {"clip03.mp4"}
    held.then = lambda: _stopped(monkeypatch, STOP_TO_CANCEL)
    said = await press(filed[0], admin)

    await run(await claimed())

    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {FILES - 1} files from disk. Stopped with 1 file still to do."
    )
    assert len(held.tried) == 2, "the page, and the one try the wait began with"


async def test_a_stop_of_sift_in_the_wait_is_carried_on_with_no_file_counted_twice(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    held: Held,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held.names = {"clip03.mp4"}
    held.then = lambda: _stopped(monkeypatch, STOP_TO_HAND_BACK)
    said = await press(filed[0], admin)
    context = await claimed()
    with pytest.raises(JobCanceled):
        await run(context)
    _stopped(monkeypatch, None)
    held.free()

    await run(await _again(context, job_queue))

    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."
    assert not (managed.path / "harbor").exists()


async def test_a_file_changed_during_the_wait_stays(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    held: Held,
) -> None:
    held.names = {"clip03.mp4"}

    def written_to() -> None:
        (managed.path / "harbor" / "clip03.mp4").write_bytes(b"another film altogether")
        held.free()

    held.then = written_to
    said = await press(filed[0], admin)

    await run(await claimed())

    assert _names(managed.path / "harbor") == {"clip03.mp4"}
    assert (await _row(job_queue, said.job_id)).note == (
        f"Deleted {FILES - 1} files from disk."
        " 1 file changed on the disk since Sift last looked, and stayed."
    )


async def test_a_file_refused_for_another_reason_in_the_wait_is_not_tried_again(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    held: Held,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held.names = {"clip03.mp4"}
    refused: list[str] = []

    def not_allowed(path: Path) -> None:
        refused.append(path.name)
        raise PermissionError(errno.EACCES, "Access is denied", str(path))

    held.then = lambda: monkeypatch.setattr(service, "_unlink", not_allowed)
    await press(filed[0], admin)
    context = await claimed()

    with pytest.raises(JobFailedPermanently, match="couldn't delete the file from the disk"):
        await run(context)

    assert refused == ["clip03.mp4"]


async def test_a_file_a_program_really_has_open_goes_once_it_is_closed(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    held: Held,
) -> None:
    """Windows deletes no file that is open; elsewhere it goes at the first try."""
    reading: IO[bytes] = (managed.path / "harbor" / "clip03.mp4").open("rb")
    held.then = reading.close
    said = await press(filed[0], admin)

    try:
        await run(await claimed())
    finally:
        reading.close()

    assert (await _row(job_queue, said.job_id)).note == f"Deleted {FILES} files from disk."
    assert not (managed.path / "harbor").exists()
    assert len(held.said) == (1 if os.name == "nt" else 0)


async def test_1500_open_files_cost_one_wait_and_a_stop_is_heard_between_their_pages(
    held: Held,
) -> None:
    names = [f"file{nth}" for nth in range(1500)]
    pages: list[int] = []
    going, closed = True, False

    async def all_open(page: Mapping[str, Any], *, again: bool) -> tuple[int, dict[str, OSError]]:
        assert again
        pages.append(len(page))
        return (
            (len(page), {})
            if closed
            else (0, {one: OSError(errno.EBUSY, "in use") for one in page})
        )

    async def told(_files: Sequence[str], _by_sift: bool) -> None: ...

    async def waited() -> tuple[str, ...]:
        run = Clearing({one: [] for one in names}, {}, all_open, recorded=False)
        run.kept.update({one: OSError(errno.EBUSY, "in use") for one in names})
        left = await run.wait(HeldWait(lambda: going, told))
        assert set(run.kept) | set(left) == (set() if closed else set(names))
        return left

    assert await waited() == ()
    assert sum(pages) == 1500 * (TRIES - 1)

    pages.clear()
    going = False
    assert len(await waited()) == 1500
    assert len(pages) == 1

    going = closed = True
    assert await waited() == ()


async def test_1500_open_files_of_a_selection_cost_one_wait_and_hear_a_stop(
    deleter: Deleter, held: Held, admin: Viewer, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages: list[int] = []
    going = True
    tally = _Tally(0, 0, None, None, False, waits=True)

    async def all_open(page: list[str], **_options: Any) -> None:
        pages.append(len(page))
        for one in page:
            tally.held_by(one, OSError(errno.EBUSY, "in use"))

    async def told(_files: Sequence[str], _by_sift: bool) -> None: ...

    monkeypatch.setattr(deleter, "_page", all_open)
    await all_open([f"file{nth}" for nth in range(1500)])
    pages.clear()
    await deleter.wait_for_held(actor=admin, tally=tally, wait=HeldWait(lambda: going, told))
    assert (sum(pages), len(tally.waiting)) == (1500 * (TRIES - 1), 1500)

    pages.clear()
    going = False
    await deleter.wait_for_held(actor=admin, tally=tally, wait=HeldWait(lambda: going, told))
    assert (len(pages), len(tally.waiting)) == (1, 1500)


async def _of_a_selection(
    context_of: Any, content: ContentStore, library: Library, held: Held
) -> JobContext:
    """A selection's task with two of its files open, one of them with a second copy that is not."""
    ids = await selections._stored_twice(library, content)
    held.names = {"many1.mp4", "many2.mp4"}
    context: JobContext = await context_of(ids)
    return context


async def test_a_selection_waits_for_its_open_files_and_counts_each_copy_once(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
    held: Held,
) -> None:
    context = await _of_a_selection(context_of, content_store, managed, held)
    held.names.add("many39.mp4")
    first = iter([lambda: held.names.discard("many39.mp4"), held.free])
    held.then = lambda: next(first)()

    await selections._run(context, deleter, access)

    row = await _row(job_queue, context.job.id)
    assert row.note == "Deleted 43 copies of 40 files from disk."
    assert [one for one in managed.path.iterdir() if one.is_file()] == []
    assert held.said == [
        "Waiting for 3 files that are open in another program.",
        "Waiting for 2 files that are open in another program.",
    ]
    assert held.bars == [37 / 40, 38 / 40]


async def test_a_selection_with_files_open_past_the_wait_fails_as_it_did(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    managed: Library,
    held: Held,
) -> None:
    context = await _of_a_selection(context_of, content_store, managed, held)

    with pytest.raises(JobFailedPermanently) as failed:
        await selections._run(context, deleter, access)

    assert str(failed.value) == (
        "Deleted 40 copies of 38 files from disk. 2 are open in another program and stayed."
    )
    assert held.tried.count("many2.mp4") == 1 + TRIES - 1


@pytest.mark.parametrize("why", [STOP_TO_CANCEL, STOP_TO_HAND_BACK])
async def test_a_selection_stopped_in_its_wait_says_what_is_left_and_finishes_it_later(
    why: str,
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
    held: Held,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await _of_a_selection(context_of, content_store, managed, held)
    held.then = lambda: _stopped(monkeypatch, why)

    if why == STOP_TO_CANCEL:
        await selections._run(context, deleter, access)
        note = (await _row(job_queue, context.job.id)).note
        assert note == "Deleted 40 copies of 38 files from disk. Stopped with 2 files still to do."
        return
    with pytest.raises(JobCanceled):
        await selections._run(context, deleter, access)
    _stopped(monkeypatch, None)
    held.free()
    await selections._run(await _again(context, job_queue), deleter, access)

    note = (await _row(job_queue, context.job.id)).note
    assert note == "Deleted 43 copies of 40 files from disk."


async def test_a_file_of_a_selection_changed_during_the_wait_stays(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    managed: Library,
    held: Held,
) -> None:
    context = await _of_a_selection(context_of, content_store, managed, held)

    def written_to() -> None:
        (managed.path / "many2.mp4").write_bytes(b"another film altogether")
        held.free()

    held.then = written_to
    with pytest.raises(JobFailedPermanently) as failed:
        await selections._run(context, deleter, access)

    assert str(failed.value) == (
        "Deleted 42 copies of 39 files from disk. 1 file failed. The file changed on the disk since Sift last looked, so it stayed."
    )
    assert (managed.path / "many2.mp4").read_bytes() == b"another film altogether"


@pytest.mark.parametrize(
    ("hidden", "by_sift", "said"),
    [
        (False, True, "Waiting for 2 files Sift is still reading."),
        (True, True, "Waiting for files Sift is still reading."),
        (True, False, "Waiting for files that are open in another program."),
    ],
)
async def test_the_row_says_who_has_the_files_and_no_number_where_hidden_holds_one(
    hidden: bool, by_sift: bool, said: str
) -> None:
    told: list[tuple[float, str]] = []

    async def set_progress(fraction: float, words: str) -> None:
        told.append((fraction, words))

    context: Any = SimpleNamespace(set_progress=set_progress)
    await task.SoFar(context, 9, "disk", hidden).waiting(7, 2, by_sift)

    assert told == [(7 / 9, said)]


async def test_sifts_own_tasks_let_go_of_a_file_being_deleted(
    press: Any,
    claimed: Any,
    run: Any,
    filed: tuple[FolderRow, list[str]],
    admin: Viewer,
    managed: Library,
    job_queue: JobQueue,
    held: Held,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A thumbnail and then a preview held the file open for all of the wait, and the delete failed
    with the file open in Sift. The tasks are stopped; one whose file stays all the same is queued
    again."""
    held.names = {"clip03.mp4", "clip20.mp4"}
    await press(filed[0], admin)
    context = await claimed()
    rows = await temp_db.fetch_all("SELECT filename, asset_id FROM asset_locations", ())
    named = {str(row["filename"]): str(row["asset_id"]) for row in rows}
    ids = {
        name: await job_queue.enqueue("thumbnail", {"asset_id": named[name]}, require_handler=False)
        for name in sorted(held.names)
    }
    await temp_db.execute(
        "UPDATE jobs SET state = 'running', claimed_by = 'w' WHERE type = 'thumbnail'", ()
    )
    stopped: list[str] = []
    cancel = JobQueue.cancel

    async def noted(self: JobQueue, job_id: str, **more: Any) -> list[str]:
        gone = await cancel(self, job_id, **more)
        stopped.extend(gone)
        # Open for as long as its task runs; the other is open in another program too.
        if ids["clip20.mp4"] in gone:
            held.names.discard("clip20.mp4")
        return gone

    monkeypatch.setattr(JobQueue, "cancel", noted)
    with pytest.raises(JobFailedPermanently):
        await run(context)

    assert _names(managed.path / "harbor") == {"clip03.mp4"}
    assert sorted(stopped) == sorted(ids.values())
    states = {name: (await _row(job_queue, one)).state for name, one in ids.items()}
    assert states == {"clip03.mp4": JobState.QUEUED, "clip20.mp4": JobState.CANCELED}
