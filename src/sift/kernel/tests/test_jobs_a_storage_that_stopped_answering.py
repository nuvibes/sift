# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job whose read was given up is held, not failed: back in the line with its attempt handed
back and its storage named, passed over while the storage is not answering, and run again once the
read still out returns, woken by that and nothing else."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes, storage_memory
from sift.kernel.content.mounts import Storage
from sift.kernel.jobs import JobContext, JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.jobs.failure_words import in_plain_words, kind_of
from sift.kernel.tests.jobs_helpers import wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.usefixtures("clean_handlers")

NAS = Storage(key="\\\\nas\\photos\\", remote=True)
DISK = Storage(key="D:\\", remote=False)


@pytest.fixture
def share(monkeypatch: pytest.MonkeyPatch) -> Iterator[lanes.StorageLanes]:
    async def learn(folder: str) -> None:
        return None

    monkeypatch.setattr(lanes, "storage_for", lambda path: NAS if "nas" in path.parts else DISK)
    monkeypatch.setattr(storage_memory, "learn", learn)
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", 0.3)
    installed = lanes.StorageLanes(network_reads_at_once=2, seek_penalty=lambda _storage: False)
    lanes.install(installed)
    yield installed
    lanes.install(None)


@pytest.mark.integration
async def test_a_job_whose_read_stopped_answering_is_held_and_runs_once_it_answers(
    job_queue: JobQueue, share: lanes.StorageLanes
) -> None:
    released = threading.Event()
    tries: list[int] = []

    def blocks_the_first_time() -> str:
        tries.append(1)
        if len(tries) == 1:
            released.wait(EVENTUALLY_SECONDS)
        return "read"

    async def reads(context: JobContext) -> None:
        await lanes.read(Path("/nas/day/one.png"), blocks_the_first_time)

    register_handler("hung_read", reads, name="Reading from the share")
    job_id = await job_queue.enqueue("hung_read", {})
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=60.0, watchdog=False)
    await pool.start()
    try:
        give_up = time.monotonic() + EVENTUALLY_SECONDS
        while True:
            row = await job_queue.get(job_id)
            assert row is not None
            if row.state is JobState.QUEUED and row.error is not None:
                break
            assert row.state is not JobState.FAILED, row.error
            assert time.monotonic() < give_up
            await asyncio.sleep(0.01)
        assert row.error == lanes.STOPPED_ANSWERING
        assert row.attempts == 0, "the attempt is handed back"
        kind = kind_of(row.error)
        assert kind is not None and kind.name == "read-stopped-answering"
        assert in_plain_words(row.error).startswith("Waiting to reconnect to the library folder.")
        assert NAS.key in lanes.full_storages()
        assert tries == [1]

        released.set()
        done = await wait_for_state(job_queue, job_id, JobState.DONE)
        assert done.state is JobState.DONE
        assert len(tries) == 2
    finally:
        released.set()
        await pool.stop()


@pytest.mark.integration
async def test_stopping_with_a_read_still_out_does_not_wait_for_it(
    job_queue: JobQueue, share: lanes.StorageLanes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A thread blocked on a share cannot be stopped: the pool's stop, past its grace, leaves it
    out holding its place, and the process's own exit is cut short past
    `main.LEFTOVER_THREADS_SECONDS`."""
    released = threading.Event()
    started = threading.Event()

    def never_returns() -> None:
        started.set()
        released.wait(EVENTUALLY_SECONDS)

    async def reads(context: JobContext) -> None:
        await lanes.read(Path("/nas/day/one.png"), never_returns)

    register_handler("hung_read", reads, name="Reading from the share")
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", EVENTUALLY_SECONDS)
    await job_queue.enqueue("hung_read", {})
    pool = WorkerPool(
        job_queue, concurrency=1, poll_interval=60.0, watchdog=False, shutdown_grace=0.1
    )
    await pool.start()
    try:
        give_up = time.monotonic() + EVENTUALLY_SECONDS
        while not started.is_set():
            assert time.monotonic() < give_up
            await asyncio.sleep(0.01)
        await pool.stop()
        lane = share.lane_for(Path("/nas/day/one.png"))
        assert lane.active == 1, "the place stays held for the thread still out"
        assert not lanes.stuck(), (
            "a read left out by a stop is not a storage that stopped answering"
        )
    finally:
        released.set()
