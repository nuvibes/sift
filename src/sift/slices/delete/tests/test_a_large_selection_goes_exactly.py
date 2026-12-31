# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large selection's delete, stopped wherever it is: the disk, the list, the row and History say
the same of every file."""

from __future__ import annotations

import asyncio
import errno
import threading
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel import ledger
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    STOP_TO_PAUSE,
    Job,
    JobContext,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
    Workspaces,
)
from sift.kernel.tests.test_history_deletes import _line
from sift.slices.delete import gone, service, task
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import Library
from sift.slices.delete.tests.test_a_delete_in_pages import _filed
from sift.slices.delete.unlinking import PAGE_FILES
from sift.testing.eventually import HELD_SECONDS, until
from sift.testing.writes import count_of

FILES = PAGE_FILES + 5
RECORDED = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'deleted'"
ENDED = (JobState.DONE, JobState.FAILED, JobState.CANCELED)


@pytest.fixture
async def ids(
    content_store: ContentStore, library_store: LibraryStore, managed: Library
) -> list[str]:
    return (await _filed(content_store, library_store, managed, FILES))[1]


@pytest.fixture
async def pool_of(
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    content_store: ContentStore,
    library_store: LibraryStore,
    tmp_path: Path,
    clean_handlers: None,
) -> AsyncIterator[Callable[[], Any]]:
    """Starts the workers the application runs its tasks with, as often as it is asked."""
    gone.register_handlers(
        deleter=deleter, content=content_store, library=library_store, access=access
    )
    started: list[WorkerPool] = []

    async def start() -> WorkerPool:
        pool = WorkerPool(
            job_queue,
            concurrency=1,
            capabilities=SystemCapabilities(
                content=content_store,
                library=library_store,
                workspaces=Workspaces(tmp_path / "work"),
            ),
            poll_interval=0.01,
            heartbeat_interval=0.01,
            # Only ends a hang: a page let go is finished, however long the machine takes.
            shutdown_grace=HELD_SECONDS,
        )
        started.append(pool)
        await pool.start()
        return pool

    yield start
    for pool in started:
        await pool.stop()


class Disk:
    """The disk, answering no delete from the `nth` on until it is let go."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, nth: int) -> None:
        self.reached, self.go = threading.Event(), threading.Event()
        self._lock, self._asked, self._answered = threading.Lock(), 0, 0
        real = service._unlink

        def unlink(path: Path) -> None:
            with self._lock:
                self._asked += 1
                held = self._asked >= nth
            try:
                if held:
                    self.reached.set()
                    assert self.go.wait(HELD_SECONDS)
                real(path)
            finally:
                with self._lock:
                    self._answered += 1

        monkeypatch.setattr(service, "_unlink", unlink)

    def quiet(self) -> bool:
        with self._lock:
            return self._asked == self._answered


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch) -> Any:
    made: list[Disk] = []

    def hold(nth: int = 9) -> Disk:
        made.append(Disk(monkeypatch, nth))
        return made[-1]

    yield hold
    for one in made:
        one.go.set()


def _on_disk(library: Library) -> set[str]:
    return {one.name for one in (library.path / "harbor").iterdir()}


async def _listed(database: Database) -> set[str]:
    rows = await database.fetch_all("SELECT filename FROM asset_locations")
    return {str(row["filename"]) for row in rows}


async def _row(queue: JobQueue, job_id: str) -> Job:
    job = await queue.get(job_id)
    assert job is not None
    return job


async def _over(queue: JobQueue, job_id: str) -> Job | None:
    row = await _row(queue, job_id)
    return row if row.state in ENDED else None


async def _told(pool: WorkerPool, why: str) -> JobContext:
    [running] = pool._running.values()
    await until(lambda: running.stopping() == why, "the task told to stop")
    return running


async def _canceled(pool: WorkerPool, queue: JobQueue, job_id: str) -> None:
    """Cancel the task under way; back once it was told and the pool has let go of it."""
    [running] = pool._running.values()
    await queue.cancel(job_id)
    await until(lambda: running.stopping() == STOP_TO_CANCEL, "the task told of the cancel")
    await until(lambda: not pool._running, "the pool ending the task")


def at_one_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    """History dates every act alike: it folds acts into one line by the time between them."""
    now = time.time()
    monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: now))


@pytest.mark.parametrize("mode", ["disk", "sift"])
async def test_a_cancel_part_way_through_a_page_leaves_no_file_half_deleted(
    mode: Any,
    pool_of: Any,
    slow: Any,
    ids: list[str],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pressed while files are going, before Sift has forgotten all of the page."""
    at_one_moment(monkeypatch)
    disk = slow()
    if mode == "sift":
        # Nothing leaves the disk: held at the second write of the page instead.
        real, writes = content_store.forget_locations, [0]

        async def forget(*args: Any, **options: Any) -> list[str]:
            writes[0] += 1
            if writes[0] == 2:
                disk.reached.set()
                assert await asyncio.to_thread(disk.go.wait, HELD_SECONDS)
            return await real(*args, **options)

        monkeypatch.setattr(content_store, "forget_locations", forget)
    job_id = await task.start(job_queue, ids, mode=mode, actor=admin)
    pool = await pool_of()
    await until(disk.reached.is_set, "a file of the first page being deleted")

    await _canceled(pool, job_queue, job_id)
    disk.go.set()
    await until(disk.quiet, "the disk answering")
    await pool.stop()

    listed = await _listed(temp_db)
    left = len(listed)
    went = FILES - left
    if mode == "disk":
        assert _on_disk(managed) == listed, "what is listed is what is there"
    else:
        assert len(_on_disk(managed)) == FILES
    assert 0 < went < FILES
    assert await count_of(temp_db, RECORDED) == went, "History has a line for each that went"
    row = await _row(job_queue, job_id)
    assert row.state is JobState.CANCELED
    did = (
        f"Deleted {went} files from disk."
        if mode == "disk"
        else f"Removed {went} files from Sift. They're still on your disk."
    )
    assert row.note == f"{did} Stopped with {left} files remaining."
    lines = (await lines_for(temp_db, access, admin, {"row": row.payload}))["row"]
    assert text_of(lines.note) == row.note, "the row on Activity says it"
    actors: Any = SimpleNamespace(admin=admin)
    where = "from the disk" if mode == "disk" else "from Sift"
    assert f"{went} files {where}" in (await _line(temp_db, actors)).what


async def test_a_cancel_before_the_first_page_deletes_nothing(
    pool_of: Any,
    ids: list[str],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    deleter: Deleter,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real, reached, go = deleter.standing_of, asyncio.Event(), asyncio.Event()

    async def standing(*args: Any, **options: Any) -> list[str]:
        reached.set()
        await go.wait()
        return await real(*args, **options)

    monkeypatch.setattr(deleter, "standing_of", standing)
    job_id = await task.start(job_queue, ids, mode="disk", actor=admin)
    pool = await pool_of()
    await reached.wait()
    await job_queue.cancel(job_id)
    await until(lambda: not pool._running, "the pool ending the task")
    go.set()
    await pool.stop()

    assert len(_on_disk(managed)) == FILES == len(await _listed(temp_db))
    row = await _row(job_queue, job_id)
    assert (row.state, row.note) == (
        JobState.CANCELED,
        f"Nothing was deleted. Stopped with {FILES} files remaining.",
    )


async def test_a_canceled_delete_run_again_deletes_the_rest_and_tries_what_stayed(
    pool_of: Any,
    slow: Any,
    ids: list[str],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held_open = [True]
    real = service._unlink

    def unlink(path: Path) -> None:
        if path.name == "clip03.mp4" and held_open[0]:
            raise OSError(errno.EBUSY, "in use")
        real(path)

    monkeypatch.setattr(service, "_unlink", unlink)
    disk = slow()
    job_id = await task.start(job_queue, ids, mode="disk", actor=admin)
    pool = await pool_of()
    await until(disk.reached.is_set, "a file of the first page being deleted")
    # Told before the page may end, or the task could go on to the next one.
    await _canceled(pool, job_queue, job_id)
    disk.go.set()
    await until(disk.quiet, "the disk answering")
    await pool.stop()
    assert "clip03.mp4" in _on_disk(managed)

    held_open[0] = False
    assert await job_queue.retry(job_id)
    await pool_of()
    row = await until(lambda: _over(job_queue, job_id), "the second run ending")

    assert (_on_disk(managed), await _listed(temp_db)) == (set(), set())
    assert (row.state, row.note) == (JobState.DONE, f"Deleted {FILES} files from disk.")
    assert await count_of(temp_db, RECORDED) == FILES


async def test_sift_stopping_part_way_through_a_page_hands_on_the_rest(
    pool_of: Any,
    slow: Any,
    ids: list[str],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    disk = slow()
    job_id = await task.start(job_queue, ids, mode="disk", actor=admin)
    pool = await pool_of()
    await until(disk.reached.is_set, "a file of the first page being deleted")
    [running] = pool._running.values()
    running.told_to_stop(STOP_TO_HAND_BACK)
    disk.go.set()
    await pool.stop()

    assert _on_disk(managed) == await _listed(temp_db)
    assert len(_on_disk(managed)) == FILES - PAGE_FILES

    await pool_of()
    row = await until(lambda: _over(job_queue, job_id), "the second run ending")

    assert (_on_disk(managed), await _listed(temp_db)) == (set(), set())
    assert (row.state, row.note) == (JobState.DONE, f"Deleted {FILES} files from disk.")
    assert await count_of(temp_db, RECORDED) == FILES


@pytest.mark.parametrize("write", [1, 3, 19])
async def test_a_delete_cut_short_before_a_write_is_finished_and_counted_whole(
    write: int,
    pool_of: Any,
    ids: list[str],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The files of a page are off the disk and the write that forgets them never lands; a file
    held open is counted once however often the task starts."""
    real_unlink = service._unlink

    def unlink(path: Path) -> None:
        if path.name == "clip03.mp4":
            raise OSError(errno.EBUSY, "in use")
        real_unlink(path)

    monkeypatch.setattr(service, "_unlink", unlink)
    monkeypatch.setattr(service, "PAGE_MOST", 2)
    monkeypatch.setattr(service, "PAGE_FIRST", 2)
    # A slow write would halve the page and change how many writes there are.
    monkeypatch.setattr(service, "WRITE_TARGET_MS", 3_600_000.0)
    monkeypatch.setattr("sift.kernel.jobs.worker_pool.backoff", lambda *_args: 0.0)
    real, writes = content_store.forget_locations, [0]

    async def forget(*args: Any, **options: Any) -> list[str]:
        writes[0] += 1
        if writes[0] == write:
            raise OSError("the process ended")
        return await real(*args, **options)

    monkeypatch.setattr(content_store, "forget_locations", forget)
    job_id = await task.start(job_queue, ids, mode="disk", actor=admin)
    await pool_of()
    row = await until(lambda: _over(job_queue, job_id), "the delete ending")

    assert writes[0] > write
    assert _on_disk(managed) == await _listed(temp_db) == {"clip03.mp4"}
    assert await count_of(temp_db, RECORDED) == FILES - 1
    assert row.note == (
        f"Deleted {FILES - 1} files from disk. Sift didn't delete 1 file because another app is using it."
    )


@pytest.mark.parametrize("pressed", ["every task", "its row", "the benchmark"])
async def test_a_delete_paused_part_way_is_finished_when_it_is_resumed(
    pressed: str,
    pool_of: Any,
    slow: Any,
    ids: list[str],
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    disk = slow()
    job_id = await task.start(job_queue, ids, mode="disk", actor=admin)
    pool = await pool_of()
    await until(disk.reached.is_set, "a file of the first page being deleted")
    if pressed == "every task":
        pool.holding.hold(None)
    else:
        assert await job_queue.pause(job_id, for_benchmark=pressed == "the benchmark")
    await _told(pool, STOP_TO_PAUSE)
    disk.go.set()
    await until(lambda: not job_queue.in_hand, "the delete stopping")
    stopped = await job_queue.get(job_id)
    assert stopped is not None
    assert stopped.state is (JobState.QUEUED if pressed == "every task" else JobState.PAUSED)

    assert _on_disk(managed) == await _listed(temp_db)
    assert len(_on_disk(managed)) == FILES - PAGE_FILES
    assert await count_of(temp_db, RECORDED) == PAGE_FILES
    assert stopped.note == (
        f"Deleted {PAGE_FILES} files from disk. Stopped with 5 files remaining."
    )

    if pressed == "every task":
        pool.holding.release(None)
    elif pressed == "its row":
        assert await job_queue.resume(job_id)
    else:
        assert await job_queue.resume_after_benchmark() == [job_id]
    row = await until(lambda: _over(job_queue, job_id), "the delete ending")

    assert (_on_disk(managed), await _listed(temp_db)) == (set(), set())
    assert (row.state, row.note) == (JobState.DONE, f"Deleted {FILES} files from disk.")
    assert await count_of(temp_db, RECORDED) == FILES
