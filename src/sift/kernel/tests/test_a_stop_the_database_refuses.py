# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sift stopping while another program holds the database: the tasks it cuts off are written down in
the data folder, and the next start gives each its try back."""

from __future__ import annotations

import asyncio
import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (the error class only)
from pathlib import Path

import pytest

from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    WorkerPool,
    recovery,
    register_handler,
)
from sift.kernel.jobs.recovery import IN_HAND_FILENAME, recover

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_handlers")]


async def _cut_off(
    queue: JobQueue, monkeypatch: pytest.MonkeyPatch, at: Path, *, refused: tuple[str, ...]
) -> str:
    """A task that may be tried once, cut off by a stop whose own writes are `refused`."""
    going = asyncio.Event()

    async def work(_context: JobContext) -> None:
        going.set()
        await asyncio.Event().wait()

    register_handler("once", work, name="Once")
    job_id = await queue.enqueue("once", {}, max_attempts=1)
    pool = WorkerPool(queue, concurrency=1, shutdown_grace=0.05, watchdog=False, in_hand_at=at)
    await pool.start()
    await asyncio.wait_for(going.wait(), 10)

    async def held() -> list[str]:
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as patch:
        for name in refused:
            patch.setattr(queue, name, held)
        await pool.stop()
    return job_id


async def test_a_task_cut_off_with_the_database_held_keeps_its_try(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    at = tmp_path / IN_HAND_FILENAME
    job_id = await _cut_off(
        job_queue, monkeypatch, at, refused=("mark_stopping", "release_running")
    )
    assert json.loads(at.read_text(encoding="utf-8")) == [job_id]

    assert await recover(job_queue, in_hand_at=at) == ([job_id], [])
    row = await job_queue.get(job_id)
    assert row is not None and (row.state, row.attempts) == (JobState.QUEUED, 0)
    assert not at.exists(), "a later start owes nothing for this stop"


async def test_a_stop_that_could_write_in_the_end_leaves_nothing_behind(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    at = tmp_path / IN_HAND_FILENAME
    job_id = await _cut_off(job_queue, monkeypatch, at, refused=("mark_stopping",))

    assert not at.exists()
    row = await job_queue.get(job_id)
    assert row is not None and (row.state, row.attempts) == (JobState.QUEUED, 0)


@pytest.mark.parametrize("left", ["{cut sho", '{"not": "a list"}', "[]"])
async def test_a_file_that_says_nothing_charges_the_try_and_goes(
    job_queue: JobQueue, tmp_path: Path, left: str
) -> None:
    async def nothing(_context: object) -> None:
        return None

    register_handler("once", nothing, name="Once")
    job_id = await job_queue.enqueue("once", {}, max_attempts=1)
    assert await job_queue.claim("w") is not None
    at = tmp_path / IN_HAND_FILENAME
    at.write_text(left, encoding="utf-8")

    assert await recover(job_queue, in_hand_at=at) == ([], [job_id])
    assert not at.exists()


async def test_a_cancel_tells_who_asked_once_however_many_rows_it_took(
    job_queue: JobQueue,
) -> None:
    """By a kind of work, by the whole queue or by one row; and nothing where it took none."""

    async def nothing(_context: object) -> None:
        return None

    told: list[int] = []

    async def heard() -> None:
        told.append(len(await job_queue.live_payloads("walk")))

    for kind in ("walk", "file", "other"):
        register_handler(kind, nothing, name=kind)
    for kind in ("walk", "file"):
        job_queue.listen_for_canceled(kind, heard)

    async def fill() -> str:
        for n in range(3):
            await job_queue.enqueue("file", {"n": n})
        return await job_queue.enqueue("walk", {})

    await fill()
    await job_queue.stop_types(["walk", "file"])
    assert told == [0], "after the last of them"
    await fill()
    await job_queue.cancel_everything()
    assert told == [0, 0]
    await job_queue.cancel(await fill())
    assert told == [0, 0, 0]
    await job_queue.stop_types(["other"])
    assert told == [0, 0, 0]


async def test_a_list_that_cannot_be_written_does_not_stop_the_stop(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def full(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(recovery, "write_json_whole", full)
    await recovery.write_down_in_hand(tmp_path / IN_HAND_FILENAME, job_queue)
    assert not (tmp_path / IN_HAND_FILENAME).exists()
