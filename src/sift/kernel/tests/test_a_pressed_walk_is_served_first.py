# SPDX-License-Identifier: AGPL-3.0-or-later
"""A scan somebody pressed is served before work nobody pressed: beside a walk at its type's cap,
and ahead of the thousands of per-file rows an older press left, one at a time and in the order
pressed."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from sift.kernel.jobs import JobContext, JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue_claim import _CLAIM, claim_parameters
from sift.kernel.jobs.registry import hands_out_walks
from sift.kernel.jobs.tuning import DEFAULT_PRIORITY, JUST_CHANGED_PRIORITY, WAITED_ON_PRIORITY
from sift.kernel.tests.jobs_helpers import OTHER_WORKER, WORKER, drain, wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]

PRESSER = "acct-1"
ONE_PLACE = {"walk": 1}


async def _nothing(_context: JobContext) -> None:
    return None


@pytest.fixture(autouse=True)
def _kinds(clean_handlers: None) -> None:
    for kind in ("walk", "read"):
        register_handler(kind, _nothing, name=f"Test {kind}", family=Family.SCAN)
    register_handler("later", _nothing, name="Test later", family=Family.IDENTIFY)


async def _walk(queue: JobQueue, root: str, *, pressed: bool = True, **options: Any) -> str:
    return await queue.enqueue(
        "walk", {"root_id": root}, requested_by=PRESSER if pressed else None, **options
    )


async def _claimed(queue: JobQueue, worker: str = WORKER, **options: Any) -> str | None:
    job = await queue.claim(worker, **options)
    return None if job is None else job.id


async def test_a_pressed_walk_runs_beside_one_nobody_pressed_at_a_cap_of_one(
    job_queue: JobQueue,
) -> None:
    running = await _walk(job_queue, "harbor", pressed=False)
    assert await _claimed(job_queue, limits=ONE_PLACE) == running
    waiting = await _walk(job_queue, "meadow", pressed=False)
    first = await _walk(job_queue, "lantern")
    second = await _walk(job_queue, "orchard")

    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == first
    assert await _claimed(job_queue, "third", limits=ONE_PLACE) is None, "one place, not two"
    await job_queue.complete(first, OTHER_WORKER)
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == second
    await job_queue.complete(second, OTHER_WORKER)

    # The walk under way kept its place throughout, and the one waiting has it next.
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) is None
    await job_queue.complete(running, WORKER)
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == waiting


async def test_a_pressed_walk_waits_for_a_walk_of_its_own_root_and_lets_the_next_by(
    job_queue: JobQueue,
) -> None:
    running = await _walk(job_queue, "harbor", pressed=False)
    assert await _claimed(job_queue, limits=ONE_PLACE) == running
    same = await _walk(job_queue, "harbor")
    other = await _walk(job_queue, "meadow")

    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == other
    await job_queue.complete(other, OTHER_WORKER)
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) is None
    await job_queue.complete(running, WORKER)
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == same


async def test_a_few_named_files_keep_their_own_place_beside_a_pressed_walk(
    job_queue: JobQueue,
) -> None:
    await _walk(job_queue, "harbor", pressed=False)
    await _claimed(job_queue, limits=ONE_PLACE)
    await _walk(job_queue, "meadow")
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) is not None
    named = await job_queue.enqueue("walk", {"root_id": "harbor", "paths": ["a.png"]})

    assert await _claimed(job_queue, "third", limits=ONE_PLACE) == named


async def test_a_paused_scan_stays_paused_when_it_is_pressed(job_queue: JobQueue) -> None:
    await _walk(job_queue, "harbor")
    assert await _claimed(job_queue, limits={"walk": 0}) is None


async def test_with_two_workers_a_pressed_walk_goes_before_older_pressed_files(
    job_queue: JobQueue,
) -> None:
    """The next claim takes it, not the one after the whole backlog; one walk at a time, so the
    other worker carries on with the older press."""
    files = [
        await job_queue.enqueue(
            kind, {"asset_id": f"{kind}{n}"}, priority=WAITED_ON_PRIORITY, requested_by=PRESSER
        )
        for kind in ("read", "later")
        for n in range(10)
    ]
    # Pressed at the ordinary urgency, as adding a folder is.
    walk = await _walk(job_queue, "meadow", priority=DEFAULT_PRIORITY)
    after = await _walk(job_queue, "orchard", priority=WAITED_ON_PRIORITY)

    took = [await _claimed(job_queue, one) for one in (WORKER, OTHER_WORKER)]
    assert took == [after, files[0]]
    await job_queue.complete(after, WORKER)
    assert await _claimed(job_queue) == walk


async def test_the_pass_over_every_folder_goes_before_older_pressed_files(
    job_queue: JobQueue,
) -> None:
    """A file read again carries `scan_only` too, and is still one file in the order pressed."""
    first = await job_queue.enqueue(
        "read", {"asset_id": "a", "scan_only": True}, requested_by=PRESSER
    )
    await job_queue.enqueue("read", {"asset_id": "b", "scan_only": True}, requested_by=PRESSER)
    hands_out_walks("walk")
    every_folder = await job_queue.enqueue("walk", {"scan_only": True}, requested_by=PRESSER)
    assert [await _claimed(job_queue), await _claimed(job_queue)] == [every_folder, first]


async def test_the_place_in_line_is_the_order_the_claim_takes_them_in(
    job_queue: JobQueue,
) -> None:
    urgent = await job_queue.enqueue("later", {"n": 0}, priority=1, requested_by=PRESSER)
    files = [
        await job_queue.enqueue(
            "read", {"asset_id": str(n)}, priority=WAITED_ON_PRIORITY, requested_by=PRESSER
        )
        for n in range(3)
    ]
    walk = await _walk(job_queue, "meadow", priority=DEFAULT_PRIORITY)
    after = await _walk(job_queue, "orchard", priority=DEFAULT_PRIORITY)
    line = [urgent, walk, *files, after]

    assert await job_queue.positions_of(line) == {one: n for n, one in enumerate(line, 1)}
    assert await job_queue.positions_of([files[0]]) == {files[0]: 3}
    assert [await _claimed(job_queue), await _claimed(job_queue)] == [urgent, walk]
    # One at a time: the next keeps its place by urgency and age while this one runs.
    assert await job_queue.positions_of([files[0], after]) == {files[0]: 1, after: 4}


async def _changed(queue: JobQueue, folder: str, **options: Any) -> str:
    """A scan of a folder that changed on the disk, as the watcher asks for one."""
    shape = {"root_id": "harbor", "folder_id": folder}
    return await queue.enqueue("walk", shape, priority=JUST_CHANGED_PRIORITY, **options)


async def test_a_scan_of_what_changed_goes_before_pressed_files_and_after_a_pressed_walk(
    job_queue: JobQueue,
) -> None:
    files = [
        await job_queue.enqueue(
            "read", {"asset_id": str(n)}, priority=WAITED_ON_PRIORITY, requested_by=PRESSER
        )
        for n in range(3)
    ]
    changed = await _changed(job_queue, "new")
    walk = await _walk(job_queue, "meadow")
    line = [walk, changed, *files]

    assert await job_queue.positions_of(line) == {one: n for n, one in enumerate(line, 1)}
    assert [await _claimed(job_queue) for _ in line] == line


async def test_a_pressed_folder_leaves_a_scan_of_what_changed_its_place(
    job_queue: JobQueue,
) -> None:
    pressed = await job_queue.enqueue(
        "walk", {"root_id": "harbor", "folder_id": "big"}, requested_by=PRESSER
    )
    assert await _claimed(job_queue, limits=ONE_PLACE) == pressed
    left, landed = await _changed(job_queue, "old"), await _changed(job_queue, "new")

    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == left
    assert await _claimed(job_queue, "third", limits=ONE_PLACE) is None, "one place, not two"
    await job_queue.complete(left, OTHER_WORKER)
    assert await _claimed(job_queue, "third", limits=ONE_PLACE) == landed


@pytest.mark.parametrize(
    ("asked", "handed"),
    [
        ({"priority": JUST_CHANGED_PRIORITY}, DEFAULT_PRIORITY),
        ({"priority": JUST_CHANGED_PRIORITY, "requested_by": PRESSER}, WAITED_ON_PRIORITY),
        ({"priority": WAITED_ON_PRIORITY + 1}, WAITED_ON_PRIORITY + 1),
        ({"requested_by": PRESSER}, WAITED_ON_PRIORITY),
    ],
    ids=["a change", "a change pressed", "its own", "a press"],
)
async def test_what_a_scan_of_a_change_asks_for_waits_as_sifts_own(
    job_queue: JobQueue, asked: dict[str, Any], handed: int
) -> None:
    async def settles(context: JobContext) -> None:
        await context.queue.enqueue_when_settled("later")
        await context.enqueue_child("read", {}, priority=context.hands_out_at)

    register_handler("changed_walk", settles, name="Test changed walk", family=Family.SCAN)
    walk = await job_queue.enqueue("changed_walk", {"root_id": "harbor"}, **asked)
    pool = WorkerPool(job_queue, concurrency=1, limits={"read": 0}, poll_interval=600)
    await pool.start()
    try:
        await wait_for_state(job_queue, walk, JobState.DONE)
    finally:
        await pool.stop()

    waiting = (await job_queue.list(state=JobState.QUEUED, limit=10)).jobs
    assert {job.type: job.priority for job in waiting} == {"later": handed, "read": handed}


@pytest.mark.parametrize("urgency", [None, WAITED_ON_PRIORITY])
async def test_a_walk_nobody_pressed_waits_its_turn_behind_pressed_files(
    job_queue: JobQueue, urgency: int | None
) -> None:
    pressed = await job_queue.enqueue(
        "later", {"asset_id": "a"}, priority=urgency, requested_by=PRESSER
    )
    walk = await _walk(job_queue, "harbor", pressed=False, priority=WAITED_ON_PRIORITY + 60)
    assert [await _claimed(job_queue), await _claimed(job_queue)] == [pressed, walk]


async def test_two_workers_serve_a_press_while_the_walk_runs_on(job_queue: JobQueue) -> None:
    """An idle worker hears of the press: a walk at its cap otherwise wakes nobody."""
    going, may_end = asyncio.Event(), asyncio.Event()

    async def held(context: JobContext) -> None:
        if context.payload["root_id"] == "slow":
            going.set()
            await may_end.wait()

    register_handler("slow_walk", held, name="Test slow walk", family=Family.SCAN)
    pool = WorkerPool(job_queue, concurrency=2, limits={"slow_walk": 1}, poll_interval=600)
    walk = await job_queue.enqueue("slow_walk", {"root_id": "slow"})
    await pool.start()
    try:
        await asyncio.wait_for(going.wait(), EVENTUALLY_SECONDS)
        # The other worker has claimed since, found nothing, and sleeps for the long interval.
        await until(lambda: pool._waking.idle_workers, "a worker sleeps")
        press = await job_queue.enqueue("slow_walk", {"root_id": "quick"}, requested_by=PRESSER)
        await wait_for_state(job_queue, press, JobState.DONE)
        still = await job_queue.get(walk)
        assert still is not None and still.state is JobState.RUNNING
        may_end.set()
        await drain(job_queue)
    finally:
        await pool.stop()


async def test_a_press_landing_on_a_waiting_walk_wakes_a_worker(job_queue: JobQueue) -> None:
    await _walk(job_queue, "harbor", pressed=False)
    await _claimed(job_queue, limits=ONE_PLACE)
    waiting = await _walk(job_queue, "meadow", pressed=False)
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) is None
    woken: list[int] = []
    job_queue.listen_for_work(lambda: woken.append(1))

    assert await _walk(job_queue, "meadow", dedupe=True) == waiting

    assert woken == [1]
    assert await _claimed(job_queue, OTHER_WORKER, limits=ONE_PLACE) == waiting


async def test_the_claim_reads_no_table_through_for_a_pressed_walk(job_queue: JobQueue) -> None:
    asked = claim_parameters(WORKER, 0, ["walk"], (True, "[]"), None, ["walk"], [], ["walk"])
    explained = "EXPLAIN QUERY PLAN " + _CLAIM  # nosemgrep: sift-no-string-built-sql
    plan = await job_queue._db.fetch_all(explained, asked)  # nosemgrep: sift-no-string-built-sql
    details = [str(row["detail"]).strip() for row in plan]
    for table in ("walk", "going"):
        assert any(one.startswith(f"SEARCH {table} USING") for one in details), details
    assert not {"SCAN jobs", "SCAN walk", "SCAN going"} & set(details), details
