# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import asyncio
import os
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.ids import is_id
from sift.kernel.jobs import (
    HEARTBEAT_SECONDS,
    SHUTDOWN_GRACE_SECONDS,
    STALE_AFTER_SECONDS,
    Beat,
    Job,
    JobBlocked,
    JobContext,
    JobQueue,
    JobState,
    SystemCapabilities,
    SystemSecrets,
    WaitsFor,
    WorkerPool,
    recover,
    register_handler,
    worker_pool,
)
from sift.kernel.tests.jobs_helpers import (
    OTHER_WORKER,
    WORKER,
    Recorder,
    _a_job,
    drain,
    noop_handler,
    wait_for_state,
)
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.usefixtures("clean_handlers")


@pytest.mark.integration
async def test_a_worker_runs_a_job_and_marks_it_done(job_queue: JobQueue) -> None:
    recorder = Recorder()
    register_handler("probe", recorder.handler, name="Test job")
    job_id = await job_queue.enqueue("probe", {"asset_id": "01HQ"})

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert recorder.seen == [job_id]
    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.DONE


@pytest.mark.integration
async def test_a_handler_that_raises_fails_its_job_with_the_reason(job_queue: JobQueue) -> None:
    async def explode(context: JobContext) -> None:
        raise RuntimeError("the codec is not supported")

    register_handler("probe", explode, name="Test job")
    job_id = await job_queue.enqueue("probe", max_attempts=1)

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.FAILED
    assert job.error == "RuntimeError: the codec is not supported"


@pytest.mark.integration
async def test_a_handler_that_raises_is_retried_until_its_attempts_run_out(
    job_queue: JobQueue,
) -> None:
    attempts: list[int] = []

    async def explode(context: JobContext) -> None:
        attempts.append(context.attempt)
        raise RuntimeError("nope")

    register_handler("probe", explode, name="Test job")
    await job_queue.enqueue("probe", max_attempts=3)

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert attempts == [1, 2, 3]


@pytest.mark.integration
async def test_a_retried_failure_written_for_a_person_is_stored_as_its_sentence(
    job_queue: JobQueue,
) -> None:
    from sift.kernel.library_write import LibraryWriteRefused

    said = "Sift isn't allowed to write in that folder."
    attempts: list[int] = []

    async def refuse(context: JobContext) -> None:
        attempts.append(context.attempt)
        raise LibraryWriteRefused(said)

    register_handler("probe", refuse, name="Test job")
    job_id = await job_queue.enqueue("probe", max_attempts=2)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None and job.state is JobState.FAILED
    assert (attempts, job.error) == ([1, 2], said)


@pytest.mark.integration
async def test_a_handler_that_needs_a_login_parks_its_job(job_queue: JobQueue) -> None:
    async def needs_cookies(context: JobContext) -> None:
        raise JobBlocked("this site needs a login", WaitsFor.COOKIES)

    register_handler("download", needs_cookies, name="Test job")
    job_id = await job_queue.enqueue("download", max_attempts=3)

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.BLOCKED
    assert job.attempts == 0
    assert job.error == "this site needs a login"


@pytest.mark.integration
async def test_a_job_whose_type_no_longer_exists_fails_without_retrying(
    job_queue: JobQueue,
) -> None:
    job_id = await job_queue.enqueue("removed-feature", require_handler=False, max_attempts=5)

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.FAILED
    assert job.attempts == 1
    assert job.error is not None
    assert "no longer exists" in job.error


@pytest.mark.integration
async def test_a_handler_can_say_what_it_did(job_queue: JobQueue) -> None:

    async def scan(context: JobContext) -> None:
        await context.set_note("Nothing to do.")

    register_handler("scan", scan, name="Test job")
    job_id = await job_queue.enqueue("scan")

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.note == "Nothing to do."


@pytest.mark.integration
async def test_a_handler_can_report_progress_and_fan_out(job_queue: JobQueue) -> None:
    async def scan(context: JobContext) -> None:
        for index in range(2):
            await context.enqueue_child("probe", {"n": index})
        await context.set_progress(0.5)

    recorder = Recorder()
    register_handler("scan", scan, name="Test job")
    register_handler("probe", recorder.handler, name="Test job")
    parent = await job_queue.enqueue("scan", {"root_id": "01HQ"})

    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert len(recorder.seen) == 2
    parent_job = await job_queue.get(parent)
    assert parent_job is not None
    assert parent_job.state is JobState.DONE
    assert parent_job.progress == 1.0


@pytest.mark.integration
async def test_a_handler_that_checks_for_cancellation_stops(job_queue: JobQueue) -> None:
    running = asyncio.Event()
    carry_on = asyncio.Event()
    stopped = asyncio.Event()

    async def slow(context: JobContext) -> None:
        running.set()
        await carry_on.wait()
        try:
            await context.raise_if_canceled()
        finally:
            stopped.set()

    register_handler("scan", slow, name="Test job")
    job_id = await job_queue.enqueue("scan")

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=60)
    await pool.start()
    try:
        await asyncio.wait_for(running.wait(), timeout=EVENTUALLY_SECONDS)
        await job_queue.cancel(job_id)
        carry_on.set()
        await asyncio.wait_for(stopped.wait(), timeout=EVENTUALLY_SECONDS)
        await drain(job_queue)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.CANCELED


@pytest.mark.integration
@pytest.mark.regression
async def test_a_worker_whose_job_is_taken_away_is_stopped_mid_flight(
    job_queue: JobQueue,
) -> None:
    running = asyncio.Event()
    cancelled = asyncio.Event()

    async def forever(context: JobContext) -> None:
        running.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    register_handler("scan", forever, name="Test job")
    job_id = await job_queue.enqueue("scan")

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=0.02)
    await pool.start()
    try:
        await asyncio.wait_for(running.wait(), timeout=EVENTUALLY_SECONDS)
        await job_queue.cancel(job_id)
        await asyncio.wait_for(cancelled.wait(), timeout=EVENTUALLY_SECONDS)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.CANCELED


@pytest.mark.integration
@pytest.mark.regression
async def test_a_worker_that_loses_a_job_goes_on_to_the_next_one(job_queue: JobQueue) -> None:
    running = asyncio.Event()
    recorder = Recorder()

    async def forever(context: JobContext) -> None:
        running.set()
        await asyncio.sleep(60)

    register_handler("scan", forever, name="Test job")
    register_handler("probe", recorder.handler, name="Test job")

    doomed = await job_queue.enqueue("scan")
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=0.02)
    await pool.start()
    try:
        await asyncio.wait_for(running.wait(), timeout=EVENTUALLY_SECONDS)
        await job_queue.cancel(doomed)

        next_job = await job_queue.enqueue("probe", {"asset_id": "01HQ"})
        await drain(job_queue)
    finally:
        await pool.stop()

    assert recorder.seen == [next_job]


@pytest.mark.unit
def test_a_live_job_beats_several_times_before_the_watchdog_gives_up_on_it() -> None:
    assert HEARTBEAT_SECONDS * 4 <= STALE_AFTER_SECONDS


@pytest.mark.unit
@pytest.mark.regression
def test_the_desktop_app_gives_the_backend_longer_to_stop_than_the_pool_takes_to_drain(
    repo_root: Path,
) -> None:
    shell = (repo_root / "desktop" / "src" / "backend.ts").read_text(encoding="utf-8")

    declared = re.search(r"^const STOP_TIMEOUT_MS = ([\d_]+);", shell, re.MULTILINE)
    assert declared is not None, "desktop/src/backend.ts no longer declares STOP_TIMEOUT_MS"
    assert int(declared.group(1).replace("_", "")) / 1000 > SHUTDOWN_GRACE_SECONDS


@pytest.mark.integration
@pytest.mark.regression
async def test_a_handler_that_finishes_a_job_it_has_lost_does_not_write_over_it(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    monkeypatch.setattr(worker_pool.log, "info", lambda event, **fields: events.append(event))

    finishing = asyncio.Event()
    may_finish = asyncio.Event()

    async def slow(context: JobContext) -> None:
        finishing.set()
        await may_finish.wait()

    register_handler("scan", slow, name="Test job")
    job_id = await job_queue.enqueue("scan")

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=60)
    await pool.start()
    try:
        await asyncio.wait_for(finishing.wait(), timeout=EVENTUALLY_SECONDS)
        await job_queue.cancel(job_id)
        may_finish.set()
        await drain(job_queue)
    finally:
        await pool.stop()

    assert "job.lost" in events

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.CANCELED
    assert job.progress == 0.0


@pytest.mark.integration
async def test_a_pool_cannot_be_started_twice(job_queue: JobQueue) -> None:
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        with pytest.raises(RuntimeError, match="already running"):
            await pool.start()
    finally:
        await pool.stop()


@pytest.mark.integration
async def test_stopping_a_pool_that_never_started_is_fine(job_queue: JobQueue) -> None:
    await WorkerPool(job_queue, concurrency=1).stop()


@pytest.mark.integration
async def test_a_worker_survives_the_database_going_away_under_it(job_queue: JobQueue) -> None:
    failures = 0
    real_claim = job_queue.claim

    async def flaky(*args: object, **kwargs: object) -> Job | None:
        nonlocal failures
        failures += 1
        if failures == 1:
            raise RuntimeError("database is locked")
        return await real_claim(*args, **kwargs)  # type: ignore[arg-type]

    job_queue.claim = flaky  # type: ignore[method-assign]
    recorder = Recorder()
    register_handler("probe", recorder.handler, name="Test job")
    job_id = await job_queue.enqueue("probe")

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert recorder.seen == [job_id]


@pytest.mark.integration
@pytest.mark.regression
async def test_a_worker_survives_a_failure_to_write_down_what_happened(
    job_queue: JobQueue,
) -> None:
    completions = 0
    real_complete = job_queue.complete

    async def flaky(*args: object, **kwargs: object) -> bool:
        nonlocal completions
        completions += 1
        if completions == 1:
            raise RuntimeError("database is locked")
        return await real_complete(*args, **kwargs)  # type: ignore[arg-type]

    job_queue.complete = flaky  # type: ignore[method-assign]
    recorder = Recorder()
    register_handler("probe", recorder.handler, name="Test job")

    first = await job_queue.enqueue("probe", {"n": 1}, max_attempts=1)
    second = await job_queue.enqueue("probe", {"n": 2})

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await wait_for_state(job_queue, second, JobState.DONE)
    finally:
        await pool.stop()

    assert second in recorder.seen
    assert first in recorder.seen


@pytest.mark.integration
@pytest.mark.regression
async def test_a_child_settling_leaves_its_running_parents_progress_alone(
    job_queue: JobQueue,
) -> None:
    noop_handler("probe")
    parent = await job_queue.enqueue(noop_handler("scan"), {"root_id": "01HQ"})
    assert await job_queue.claim(WORKER) is not None
    child = await job_queue.enqueue("probe", {"n": 1}, parent_id=parent)
    await job_queue.set_progress(parent, WORKER, 0.25)

    claimed = await job_queue.claim(OTHER_WORKER)
    assert claimed is not None and claimed.id == child
    assert await job_queue.complete(child, OTHER_WORKER)

    job = await job_queue.get(parent)
    assert job is not None
    assert job.progress == 0.25


@pytest.mark.integration
async def test_a_worker_keeps_going_when_a_heartbeat_fails_to_write(job_queue: JobQueue) -> None:
    beats = 0
    recovered = asyncio.Event()
    real_beat = job_queue.beat

    async def flaky(*args: object, **kwargs: object) -> Beat | None:
        nonlocal beats
        beats += 1
        if beats == 1:
            raise RuntimeError("database is locked")
        answer = await real_beat(*args, **kwargs)  # type: ignore[arg-type]
        if beats >= 3:
            recovered.set()
        return answer

    job_queue.beat = flaky  # type: ignore[method-assign]

    async def slow(context: JobContext) -> None:
        await recovered.wait()

    register_handler("probe", slow, name="Test job")
    job_id = await job_queue.enqueue("probe")

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, heartbeat_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert beats >= 3
    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.DONE


@pytest.mark.integration
async def test_the_watchdog_survives_a_sweep_that_fails(job_queue: JobQueue) -> None:
    sweeps = 0
    recovered = asyncio.Event()
    real_reclaim = job_queue.reclaim

    async def flaky(*args: object, **kwargs: object) -> tuple[list[str], list[str]]:
        nonlocal sweeps
        sweeps += 1
        if sweeps == 1:
            raise RuntimeError("database is locked")
        recovered.set()
        return await real_reclaim(*args, **kwargs)  # type: ignore[arg-type]

    job_queue.reclaim = flaky  # type: ignore[method-assign]

    pool = WorkerPool(
        job_queue, concurrency=1, poll_interval=0.01, watchdog_interval=0.01, stale_after=0
    )
    await pool.start()
    try:
        await asyncio.wait_for(recovered.wait(), timeout=EVENTUALLY_SECONDS)
    finally:
        await pool.stop()

    assert sweeps >= 2


@pytest.mark.integration
async def test_a_job_that_will_not_stop_is_handed_back_rather_than_left_running(
    job_queue: JobQueue,
) -> None:
    running = asyncio.Event()

    async def forever(context: JobContext) -> None:
        running.set()
        await asyncio.sleep(60)

    register_handler("scan", forever, name="Test job")
    job_id = await job_queue.enqueue("scan")

    pool = WorkerPool(
        job_queue,
        concurrency=1,
        poll_interval=0.01,
        heartbeat_interval=60,
        watchdog=False,
        shutdown_grace=0.05,
    )
    await pool.start()
    await asyncio.wait_for(running.wait(), timeout=EVENTUALLY_SECONDS)
    await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.QUEUED
    assert job.attempts == 0

    assert await recover(job_queue) == ([], [])


@pytest.mark.integration
async def test_a_pool_with_a_type_limit_runs_the_capped_type(job_queue: JobQueue) -> None:
    recorder = Recorder()
    register_handler("transcode", recorder.handler, name="Test job")
    register_handler("thumbnail", recorder.handler, name="Test job")
    for index in range(4):
        await job_queue.enqueue("transcode", {"n": index})
        await job_queue.enqueue("thumbnail", {"n": index})

    pool = WorkerPool(job_queue, concurrency=4, poll_interval=0.01, limits={"transcode": 1})
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert len(recorder.seen) == 8


@pytest.mark.integration
async def test_a_handler_sees_its_payload_and_which_attempt_it_is(job_queue: JobQueue) -> None:
    seen: list[tuple[dict[str, object], int]] = []

    async def inspect(context: JobContext) -> None:
        seen.append((context.payload, context.attempt))
        await context.raise_if_canceled()

    register_handler("probe", inspect, name="Test job")
    await job_queue.enqueue("probe", {"asset_id": "01HQ"})

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert seen == [({"asset_id": "01HQ"}, 1)]


@pytest.mark.integration
async def test_the_watchdog_runs_inside_the_pool(job_queue: JobQueue) -> None:
    hung = asyncio.Event()

    async def hang(context: JobContext) -> None:
        hung.set()
        await asyncio.sleep(30)

    register_handler("scan", hang, name="Test job")
    job_id = await job_queue.enqueue("scan", max_attempts=1)

    pool = WorkerPool(
        job_queue,
        concurrency=1,
        poll_interval=0.01,
        heartbeat_interval=60,
        watchdog_interval=0.05,
        stale_after=0,
    )
    await pool.start()
    try:
        await asyncio.wait_for(hung.wait(), timeout=EVENTUALLY_SECONDS)
        job = await wait_for_state(job_queue, job_id, JobState.FAILED)
    finally:
        await pool.stop()

    assert job.error == "This task stopped responding, so Sift canceled it."


@pytest.mark.integration
async def test_a_pool_with_no_watchdog_leaves_stale_jobs_alone(job_queue: JobQueue) -> None:
    job_id = await job_queue.enqueue(noop_handler())
    await job_queue.claim(WORKER)

    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01, watchdog=False)
    await pool.start()
    await asyncio.sleep(0.05)

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.RUNNING

    await pool.stop()


@pytest.mark.integration
async def test_many_workers_racing_for_many_jobs_claim_each_one_exactly_once(
    job_queue: JobQueue,
) -> None:
    job_count = 60
    worker_count = 12
    for index in range(job_count):
        await job_queue.enqueue("probe", {"n": index}, require_handler=False)

    claimed: list[str] = []

    async def worker(worker_id: str) -> None:
        while (job := await job_queue.claim(worker_id)) is not None:
            claimed.append(job.id)
            await job_queue.complete(job.id, worker_id)

    await asyncio.gather(*(worker(f"worker-{index}") for index in range(worker_count)))

    assert len(claimed) == job_count
    assert len(set(claimed)) == job_count
    assert await job_queue.counts() == {"done": job_count}


@pytest.mark.integration
async def test_a_full_pool_runs_every_job_exactly_once(job_queue: JobQueue) -> None:
    recorder = Recorder()
    register_handler("probe", recorder.handler, name="Test job")
    for index in range(40):
        await job_queue.enqueue("probe", {"n": index})

    pool = WorkerPool(job_queue, concurrency=8, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert len(recorder.seen) == 40
    assert len(set(recorder.seen)) == 40


_CLAIM_THEN_HANG = """
import asyncio, sys
from pathlib import Path

import sift.kernel.jobs  # registers the schema
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue


async def main() -> None:
    database = Database(Path(sys.argv[1]))
    await database.connect()
    await database.initialize_schema()
    queue = JobQueue(database)
    queued = await queue.enqueue("probe", {"asset_id": "01HQ"}, require_handler=False)
    job = await queue.claim("doomed-worker")
    assert job is not None and job.id == queued
    sys.stderr.write("claimed " + job.id + chr(10))
    sys.stderr.flush()
    await asyncio.sleep(300)


asyncio.run(main())
"""


async def _restart_and_finish(path: Path, job_id: str) -> tuple[list[str], Job]:
    database = Database(path)
    await database.connect()
    try:
        queue = JobQueue(database)

        orphaned = await queue.get(job_id)
        assert orphaned is not None
        assert orphaned.state is JobState.RUNNING
        assert orphaned.claimed_by == "doomed-worker"

        requeued, _ = await recover(queue)
        assert requeued == [job_id]

        recorder = Recorder()
        register_handler("probe", recorder.handler, name="Test job")
        pool = WorkerPool(queue, concurrency=4, poll_interval=0.01)
        await pool.start()
        try:
            await drain(queue)
        finally:
            await pool.stop()

        job = await queue.get(job_id)
        assert job is not None
        return recorder.seen, job
    finally:
        await database.close()


@pytest.mark.integration
def test_a_job_whose_process_is_killed_runs_again_exactly_once(tmp_path: Path) -> None:
    path = tmp_path / "jobs.sqlite3"
    doomed = subprocess.Popen(
        [sys.executable, "-c", _CLAIM_THEN_HANG, str(path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[3])},
    )
    try:
        assert doomed.stderr is not None
        said: list[str] = []
        for line in doomed.stderr:
            said.append(line)
            if line.startswith("claimed "):
                break
        job_id = said[-1].removeprefix("claimed ").strip() if said else ""
        doomed.kill()
        assert is_id(job_id), "".join(said)
        doomed.wait(timeout=30)
    finally:
        doomed.kill()

    for attempt in range(20):
        try:
            seen, job = asyncio.run(_restart_and_finish(path, job_id))
            break
        except sqlite3.OperationalError as error:
            if "disk I/O error" not in str(error) or attempt == 19:
                raise
            time.sleep(0.5)

    assert seen == [job_id]
    assert job.state is JobState.DONE
    assert job.attempts == 2


class KeyStore:
    def __init__(self, key: bytes | None) -> None:
        self.key = key
        self.asked = 0

    async def master_key(self) -> bytes | None:
        self.asked += 1
        return self.key


@pytest.mark.integration
async def test_a_handler_is_handed_the_content_store_the_pool_was_built_with(
    job_queue: JobQueue, content_store: ContentStore, library_store: LibraryStore
) -> None:
    seen: list[ContentStore] = []

    async def handler(context: JobContext) -> None:
        seen.append(context.content)

    register_handler("probe", handler, name="Test job")
    await job_queue.enqueue("probe")

    pool = WorkerPool(
        job_queue,
        concurrency=1,
        poll_interval=0.01,
        capabilities=SystemCapabilities(content=content_store, library=library_store),
    )
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert seen == [content_store]


@pytest.mark.integration
async def test_a_handler_reaches_the_master_key_through_the_seam(
    job_queue: JobQueue, content_store: ContentStore, library_store: LibraryStore
) -> None:
    keys = KeyStore(b"k" * 32)
    seen: list[bytes | None] = []

    async def handler(context: JobContext) -> None:
        seen.append(await context.master_key())

    register_handler("download", handler, name="Test job")
    await job_queue.enqueue("download")

    pool = WorkerPool(
        job_queue,
        concurrency=1,
        poll_interval=0.01,
        capabilities=SystemCapabilities(content=content_store, library=library_store, secrets=keys),
    )
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    assert seen == [b"k" * 32]
    assert keys.asked == 1


@pytest.mark.integration
async def test_a_job_blocks_rather_than_fails_when_nobody_has_logged_in(
    job_queue: JobQueue, content_store: ContentStore, library_store: LibraryStore
) -> None:

    async def handler(context: JobContext) -> None:
        if await context.master_key() is None:
            raise JobBlocked("this site needs a login", WaitsFor.COOKIES)

    register_handler("download", handler, name="Test job")
    job_id = await job_queue.enqueue("download")

    pool = WorkerPool(
        job_queue,
        concurrency=1,
        poll_interval=0.01,
        capabilities=SystemCapabilities(
            content=content_store, library=library_store, secrets=KeyStore(None)
        ),
    )
    await pool.start()
    try:
        await wait_for_state(job_queue, job_id, JobState.BLOCKED)
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.BLOCKED
    assert job.error == "this site needs a login"
    assert job.attempts == 0


@pytest.mark.integration
async def test_an_unwired_secret_store_reads_as_no_key_rather_than_an_error(
    job_queue: JobQueue, content_store: ContentStore, library_store: LibraryStore
) -> None:
    context = JobContext(
        job=_a_job(),
        worker_id=WORKER,
        queue=job_queue,
        capabilities=SystemCapabilities(content=content_store, library=library_store),
    )

    assert await context.master_key() is None


async def test_a_context_with_no_capabilities_says_so_instead_of_handing_out_none(
    job_queue: JobQueue,
) -> None:
    context = JobContext(job=_a_job(), worker_id=WORKER, queue=job_queue)

    with pytest.raises(RuntimeError, match="without system capabilities"):
        _ = context.content
    with pytest.raises(RuntimeError, match="without system capabilities"):
        _ = context.library
    with pytest.raises(RuntimeError, match="without system capabilities"):
        await context.master_key()


async def test_a_context_hands_a_handler_the_library_store(
    job_queue: JobQueue, content_store: ContentStore, library_store: LibraryStore
) -> None:
    context = JobContext(
        job=_a_job(),
        worker_id=WORKER,
        queue=job_queue,
        capabilities=SystemCapabilities(content=content_store, library=library_store),
    )

    assert context.library is library_store


def test_the_secret_store_shape_is_checkable() -> None:
    assert isinstance(KeyStore(None), SystemSecrets)
    assert not isinstance(object(), SystemSecrets)


def test_require_str_returns_a_present_field_and_refuses_a_missing_one(job_queue: JobQueue) -> None:
    present = JobContext(
        job=replace(_a_job(), payload={"asset_id": "abc"}), worker_id=WORKER, queue=job_queue
    )
    assert present.require_str("asset_id", "needs an asset_id") == "abc"

    for bad in ({}, {"asset_id": ""}, {"asset_id": 5}):
        context = JobContext(job=replace(_a_job(), payload=bad), worker_id=WORKER, queue=job_queue)
        with pytest.raises(ValueError, match="needs an asset_id"):
            context.require_str("asset_id", "needs an asset_id")


def test_a_job_lacking_what_it_needs_fails_once_in_its_own_words(job_queue: JobQueue) -> None:
    from sift.kernel.jobs import JobFailedPermanently, JobLacksWhatItNeeds
    from sift.kernel.jobs.job_line import stored

    context = JobContext(job=replace(_a_job(), payload={}), worker_id=WORKER, queue=job_queue)
    with pytest.raises(JobLacksWhatItNeeds) as raised:
        context.require_str("asset_id", "This task needs to know which file to work on.")
    assert isinstance(raised.value, JobFailedPermanently)
    assert stored(raised.value) == "This task needs to know which file to work on."


_SOURCE = Path(__file__).resolve().parents[2]

_ASKS_A_STEP = (
    ("slices/faces/detect.py", "_look", "_ask"),
    ("slices/faces/detect.py", "_closer", "_ask"),
    ("slices/faces/pipeline.py", "_read", "find"),
    ("slices/faces/pipeline.py", "_pick", "look_closer"),
    ("slices/faces/recognize.py", "embed_many", "step"),
)


@pytest.mark.parametrize(("module", "function", "asks"), _ASKS_A_STEP)
def test_the_face_finders_picture_work_is_asked_of_a_step(
    module: str, function: str, asks: str
) -> None:
    source = _SOURCE / module
    tree = ast.parse(source.read_text(encoding="utf-8"))
    found = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == function
    ]
    assert len(found) == 1, f"{module} no longer has one {function}"
    called = {node.attr for node in ast.walk(found[0]) if isinstance(node, ast.Attribute)}
    assert asks in called, f"{module}:{function} no longer asks a step ({asks}) for its work"


async def test_a_worker_told_only_that_the_next_row_moved_measures_its_wait_again(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=5)
    due, waits = iter([None, 2.0]), []
    woken = iter([False, True])

    async def seconds_until_due() -> float | None:
        return next(due)

    async def idle(_stops: object, within: float) -> bool:
        waits.append(within)
        return next(woken)

    monkeypatch.setattr(job_queue, "seconds_until_due", seconds_until_due)
    monkeypatch.setattr(pool._waking, "idle", idle)

    await pool._idle(asyncio.Event())

    assert waits == [5, 2.0]
