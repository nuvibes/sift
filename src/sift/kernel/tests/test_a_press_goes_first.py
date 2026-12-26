# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a person pressed runs ahead of what Sift started, and holds nobody else's press back."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    DEFAULT_PRIORITY,
    PRESSED_FILE_PRIORITY,
    PRESSED_PRIORITY,
    WAITED_ON_PRIORITY,
    JobContext,
    JobQueue,
    register_handler,
)
from sift.kernel.jobs.quiet_hours import AT_NOW, AT_QUIET
from sift.kernel.jobs.recovery import recover
from sift.kernel.jobs.tuning import JUST_CHANGED_PRIORITY
from sift.kernel.tests.jobs_helpers import WORKER

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]

PRESSER = "acct-1"
OTHER = "acct-2"


async def _nothing(_context: JobContext) -> None:
    return None


@pytest.fixture(autouse=True)
def _kinds(clean_handlers: None) -> None:
    for kind in ("read", "press", "other press"):
        register_handler(kind, _nothing, name=f"Test {kind}")
    register_handler("sweep", _nothing, name="Test sweep", urgency=BACKGROUND_PRIORITY)


async def _urgency(queue: JobQueue, job_id: str) -> int:
    job = await queue.get(job_id)
    assert job is not None
    return job.priority


async def _an_import(queue: JobQueue, count: int = 5) -> list[str]:
    files = [{"asset_id": f"file{n}"} for n in range(count)]
    return await queue.enqueue_many("read", files, priority=WAITED_ON_PRIORITY)


async def _next(queue: JobQueue) -> str:
    job = await queue.claim(WORKER)
    assert job is not None
    return job.id


async def test_a_press_takes_the_next_free_worker_past_an_import(job_queue: JobQueue) -> None:
    reads = await _an_import(job_queue)
    changed = await job_queue.enqueue("read", {}, priority=JUST_CHANGED_PRIORITY)
    file = await job_queue.enqueue_many("read", [{"asset_id": "x"}], requested_by=PRESSER)
    first = await job_queue.enqueue("press", requested_by=PRESSER)
    second = await job_queue.enqueue("other press", requested_by=OTHER)

    took = [await _next(job_queue) for _ in range(5)]
    assert took == [first, second, changed, *file, reads[0]]


@pytest.mark.parametrize(
    ("kind", "asked", "urgency"),
    [
        ("press", {"requested_by": PRESSER}, PRESSED_PRIORITY),
        ("press", {"requested_by": PRESSER, "at": AT_QUIET}, DEFAULT_PRIORITY),
        ("press", {"requested_by": PRESSER, "priority": 60}, 60),
        ("press", {"requested_by": None}, DEFAULT_PRIORITY),
        ("press", {"at": AT_NOW}, DEFAULT_PRIORITY),
        ("sweep", {"requested_by": PRESSER}, BACKGROUND_PRIORITY),
    ],
    ids=["a press", "for quiet hours", "named", "nobody", "handed on", "held to its own"],
)
async def test_the_urgency_of_a_request_that_names_none(
    job_queue: JobQueue, kind: str, asked: dict[str, Any], urgency: int
) -> None:
    assert await _urgency(job_queue, await job_queue.enqueue(kind, **asked)) == urgency


async def test_the_files_a_person_chose_go_ahead_of_a_passs_and_behind_a_pressed_task(
    job_queue: JobQueue,
) -> None:
    (chosen,) = await job_queue.enqueue_many("read", [{"asset_id": "a"}], requested_by=PRESSER)
    (sifts,) = await job_queue.enqueue_many("read", [{"asset_id": "b"}])
    settled = await job_queue.enqueue_when_settled("press", requested_by=PRESSER)

    assert await _urgency(job_queue, chosen) == PRESSED_FILE_PRIORITY
    assert await _urgency(job_queue, sifts) == DEFAULT_PRIORITY
    assert await _urgency(job_queue, settled) == PRESSED_PRIORITY
    assert PRESSED_PRIORITY < JUST_CHANGED_PRIORITY < PRESSED_FILE_PRIORITY < WAITED_ON_PRIORITY


async def test_a_press_that_joins_a_waiting_row_takes_it_to_the_front(job_queue: JobQueue) -> None:
    waiting = await job_queue.enqueue("press", dedupe=True)
    await _an_import(job_queue)
    assert await _urgency(job_queue, waiting) == DEFAULT_PRIORITY

    assert await job_queue.enqueue("press", dedupe=True, requested_by=PRESSER) == waiting
    assert await _next(job_queue) == waiting


@pytest.mark.parametrize("how", ["a crash", "a stop", "a failure", "a pause"])
async def test_a_press_put_back_keeps_its_place(job_queue: JobQueue, how: str) -> None:
    pressed = await job_queue.enqueue("press", requested_by=PRESSER)
    assert await _next(job_queue) == pressed
    await _an_import(job_queue)

    if how == "a crash":
        await recover(job_queue)
    elif how == "a stop":
        await job_queue.carry_forward(pressed, WORKER, {"left": 1})
        await job_queue.release_running()
    elif how == "a failure":
        await job_queue.fail(pressed, WORKER, "the disk was busy")
    else:
        await job_queue.pause(pressed)
        await job_queue.pause_running(pressed, WORKER, "paused")
        await job_queue.resume(pressed)

    assert await _urgency(job_queue, pressed) == PRESSED_PRIORITY
    assert await _next(job_queue) == pressed


async def test_a_pressed_pass_over_many_files_starves_neither_an_import_nor_a_press(
    job_queue: JobQueue,
) -> None:
    """The pass itself starts first; its files take their turn behind the import's."""
    reads = await _an_import(job_queue, 3)
    run = await job_queue.enqueue("press", requested_by=PRESSER)
    job = await job_queue.claim(WORKER)
    assert job is not None and job.id == run
    context = JobContext(job=job, worker_id=WORKER, queue=job_queue)
    handed = await context.enqueue_children(
        "read", [{"asset_id": f"handed{n}"} for n in range(100)], priority=context.hands_out_at
    )
    second = await job_queue.enqueue("other press", requested_by=OTHER)

    took = [await _next(job_queue) for _ in range(5)]
    assert took == [second, *reads, handed[0]]
