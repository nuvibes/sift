# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass paused beside another whose files the same tasks carry: a task is held by what it makes, not
by the pass it was queued under."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from sift.kernel.jobs import JobContext, JobQueue, JobState, WorkerPool, register_handler
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.registry import made_by
from sift.kernel.tests.test_jobs_pool import wait_until

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_handlers")]

#: Generate paused, as its press names it: its types, the task that carries files, and its products.
GENERATE = Pause(
    types=frozenset({"generate_file", "thumbnail"}), products=frozenset({"thumbnails", "previews"})
)


async def _nothing(_context: object) -> None:
    return None


def _carrier(*unnamed: str) -> None:
    async def makes() -> Sequence[str]:
        return unnamed

    register_handler(
        "generate_file",
        _nothing,
        name="Making a file's",
        carries_products=True,
        unnamed_make=makes if unnamed else None,
    )


async def _add(queue: JobQueue, *products: str, priority: int = 100) -> str:
    payload: dict[str, object] = {"products": list(products)} if products else {}
    return await queue.enqueue("generate_file", payload, priority=priority)


async def _taken(queue: JobQueue, pause: Pause) -> list[str]:
    limits = {kind: 0 for kind in pause.types - pause.by_products()}
    found: list[str] = []
    while job := await queue.claim("w", limits=limits, pause=pause):
        found.append(job.id)
    return found


async def test_another_pass_s_files_run_while_this_one_is_paused(job_queue: JobQueue) -> None:
    """Through the workers and the pause itself, as a press on Generate asks for it."""
    made: list[object] = []

    async def make(context: JobContext) -> None:
        made.append(context.payload["products"])

    register_handler("generate_file", make, name="Making a file's", carries_products=True)
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.01)
    await _add(job_queue, "thumbnails")
    await _add(job_queue, "fingerprints")
    await _add(job_queue, "thumbnails", "fingerprints")
    pool.holding.hold(GENERATE.types, GENERATE.products)
    await pool.start()
    try:
        await wait_until(lambda: len(made) == 2)
        await asyncio.sleep(0.05)
        assert sorted(map(str, made)) == ["['fingerprints']", "['thumbnails', 'fingerprints']"]
        pool.holding.release(GENERATE.types, GENERATE.products)
        await wait_until(lambda: len(made) == 3)
    finally:
        await pool.stop()


async def test_a_free_task_is_found_behind_a_library_of_held_ones(job_queue: JobQueue) -> None:
    _carrier()
    await job_queue.enqueue_many(
        "generate_file", [{"products": ["thumbnails"], "n": n} for n in range(900)]
    )
    last = await _add(job_queue, "fingerprints")
    urgent = await _add(job_queue, "fingerprints", priority=40)

    demand, _ = await job_queue.demand_by_type(["generate_file"], most=8, pause=GENERATE)
    assert demand == {"generate_file": 2}
    assert await _taken(job_queue, GENERATE) == [urgent, last]
    # One queued once none was left is found by the next claim.
    later = await _add(job_queue, "fingerprints")
    assert await _taken(job_queue, GENERATE) == [later]


@pytest.mark.parametrize(
    ("unnamed", "taken"),
    [((), False), (("thumbnails",), False), (("thumbnails", "fingerprints"), True)],
)
async def test_a_task_naming_no_product_is_held_by_what_it_would_make(
    job_queue: JobQueue, unnamed: tuple[str, ...], taken: bool
) -> None:
    _carrier(*unnamed)
    job_id = await _add(job_queue)

    assert await _taken(job_queue, GENERATE) == ([job_id] if taken else [])


async def test_parts_paused_one_by_one_hold_a_task_naming_none(job_queue: JobQueue) -> None:
    """The task's own type is not paused: every product it would make is, so it waits and is not
    handed out only to be put back."""
    _carrier("thumbnails")
    await _add(job_queue)
    parts = Pause(types=frozenset({"thumbnail"}), products=frozenset({"thumbnails"}))

    assert await _taken(job_queue, parts) == []
    assert await job_queue.demand_by_type(["generate_file"], most=8, pause=parts) == ({}, {})


def test_a_paused_type_that_carries_products_is_judged_by_them() -> None:
    _carrier()
    assert GENERATE.holds("thumbnail")
    assert GENERATE.holds("generate_file", ["thumbnails"])
    assert not GENERATE.holds("generate_file", ["thumbnails", "fingerprints"])
    assert GENERATE.holds("generate_file"), "read as a pass, it is paused"
    alone = Pause(types=frozenset({"generate_file"}))
    assert alone.holds("generate_file", ["fingerprints"]), "paused by its own name, and no pass's"


async def test_a_waiting_task_reads_paused_where_the_pause_holds_it(job_queue: JobQueue) -> None:
    _carrier("thumbnails")

    async def kept(_pause: Pause) -> None:
        return None

    holding = Holding(lambda: None, kept)
    holding.restore(GENERATE)
    said = {}
    for name, products in {"its": ["thumbnails"], "another's": ["faces"], "unnamed": []}.items():
        job = await job_queue.get(await _add(job_queue, *products))
        assert job is not None
        said[name] = await holding.state_of(job)
    assert said == {
        "its": JobState.PAUSED,
        "another's": JobState.QUEUED,
        "unnamed": JobState.PAUSED,
    }
    running = await job_queue.claim("w", limits={}, pause=Pause())
    assert running is not None
    assert await holding.state_of(running) is JobState.RUNNING


async def test_the_runs_a_pause_holds_are_counted(job_queue: JobQueue) -> None:
    _carrier()
    register_handler("thumbnail", _nothing, name="Test job")
    await _add(job_queue, "thumbnails")
    await _add(job_queue, "faces")
    await job_queue.enqueue("thumbnail", {})

    assert await job_queue.held_runs(Pause(everything=True), []) == 0, "no type is held by itself"
    assert await job_queue.held_runs(GENERATE, []) == 2
    assert await job_queue.held_runs(GENERATE, ["thumbnail"]) == 1


async def test_a_free_task_of_a_kind_not_asked_about_is_no_demand(job_queue: JobQueue) -> None:
    _carrier()
    register_handler("thumbnail", _nothing, name="Test job")
    await _add(job_queue, "faces")

    asked = await job_queue.demand_by_type(["thumbnail"], most=5, pause=GENERATE)
    assert [one.get("generate_file", 0) for one in asked] == [0, 0]


async def test_products_that_cannot_be_read_are_none_and_stop_nothing() -> None:
    async def broken() -> Sequence[str]:
        raise RuntimeError("the settings could not be read")

    register_handler("generate_file", _nothing, name="Test job", unnamed_make=broken)
    assert await made_by("generate_file", ()) == ()
    assert await made_by("generate_file", ["faces"]) == ("faces",)
