# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task's Cancel, a pass's Cancel and Cancel all leave the same things behind them."""

from __future__ import annotations

import json

import pytest

import sift.main  # noqa: F401 (every schema, the history's among them, is registered by it)
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, JobState, queue_controls, queue_rows
from sift.kernel.jobs.schedules import register_schedule
from sift.kernel.tests.jobs_helpers import WORKER, noop_handler
from sift.kernel.tests.test_task_timing import (  # noqa: F401 (the fixture)
    DAY,
    _scheduler,
    _tidy,
    task_registry,
)
from sift.testing.fixtures import FakeClock

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("clean_handlers")]

WAYS = pytest.mark.parametrize("way", ["task", "pass", "all"])


async def _cancel(queue: JobQueue, way: str, job_id: str, *kinds: str) -> None:
    if way == "task":
        await queue.cancel(job_id)
    elif way == "pass":
        await queue.stop_types(kinds)
    else:
        await queue.cancel_everything()


async def _lines(database: Database) -> list[dict[str, object]]:
    rows = await database.fetch_all(
        "SELECT payload FROM workbench_decisions WHERE verb = 'ran' ORDER BY id"
    )
    return [json.loads(row["payload"]) for row in rows]


@pytest.mark.parametrize("way", ["pass", "all"])
async def test_a_run_placed_for_later_keeps_its_moment_and_a_retry_put_off_does_not(
    temp_db: Database,
    task_registry: None,  # noqa: F811
    fake_clock: FakeClock,
    way: str,
) -> None:
    noop_handler("tidy_up")
    register_schedule(_tidy())
    queue, clock = await _scheduler(temp_db, fake_clock)
    moment = await clock.ensure("tidy", since=int(fake_clock.now()))
    (placed,) = (await queue.list(job_type="tidy_up")).jobs
    assert moment is not None and moment > int(fake_clock.now())
    pressed = await queue.enqueue("tidy_up", {"n": 1}, requested_by="someone", run_after=moment)
    failing = await queue.enqueue("tidy_up", {"n": 2})
    assert (await queue.claim(WORKER)).id == failing  # type: ignore[union-attr]
    await queue.fail(failing, WORKER, "it broke", retry_in=DAY)

    await _cancel(queue, way, "", "tidy_up")

    (left,) = (await queue.list(job_type="tidy_up", state=JobState.QUEUED)).jobs
    assert (left.id, left.run_after) == (placed.id, moment)
    assert await queue.placed_for_later([]) == 1
    assert await queue.placed_for_later(["tidy_up"]) == 0
    gone = [await queue.get(one) for one in (pressed, failing)]
    assert [one.state for one in gone if one] == [JobState.CANCELED] * 2


@WAYS
@pytest.mark.parametrize("running", [False, True], ids=["due", "running"])
async def test_a_timed_task_has_its_next_run_placed_whichever_cancel_took_this_one(
    temp_db: Database,
    task_registry: None,  # noqa: F811
    fake_clock: FakeClock,
    way: str,
    running: bool,
) -> None:
    noop_handler("tidy_up")
    register_schedule(_tidy())
    queue, clock = await _scheduler(temp_db, fake_clock)
    queue.record_runs_of("tidy_up", task_id="tidy", title="Tidy up")
    await clock.ensure("tidy")
    (placed,) = (await queue.list(job_type="tidy_up")).jobs
    fake_clock.advance(2 * DAY)
    if running:
        assert await queue.claim(WORKER) is not None

    await _cancel(queue, way, placed.id, "tidy_up")

    (coming,) = (await queue.list(job_type="tidy_up", state=JobState.QUEUED)).jobs
    assert coming.id != placed.id
    assert coming.run_after == int(fake_clock.now()) + DAY, "a whole turn on, never straight away"
    lines = await _lines(temp_db)
    assert [line["outcome"] for line in lines] == (["canceled"] if running else [])


@WAYS
async def test_a_listener_for_one_look_is_told_once_a_cancel_and_another_of_every_task(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    monkeypatch.setattr(queue_controls, "_STOP_CHUNK", 2)
    noop_handler("scan")
    noop_handler("thumbnail")
    head = await job_queue.enqueue("scan")
    made = [head] + [
        await job_queue.enqueue(kind, {"n": n}, parent_id=head)
        for n, kind in enumerate(["thumbnail", "scan", "thumbnail", "scan"])
    ]
    each: list[str] = []
    looks: list[JobState] = []

    async def every(job_id: str) -> None:
        each.append(job_id)

    async def look(_job_id: str) -> None:
        looks.extend(one.state for one in [await job_queue.get(job) for job in made] if one)

    for kind in ("scan", "thumbnail"):
        job_queue.listen_for_settled(kind, every)
        job_queue.listen_for_settled(kind, look, once=True)

    await _cancel(job_queue, way, head, "scan", "thumbnail")

    assert sorted(each) == sorted(made)
    assert looks == [JobState.CANCELED] * len(made), "one look, once the whole cancel has landed"


async def test_a_listener_can_ask_whether_the_cancel_named_a_kind_of_work_itself(
    job_queue: JobQueue,
) -> None:
    noop_handler("scan")
    said: list[tuple[bool, bool]] = []

    async def hears(_job_id: str) -> None:
        said.append((job_queue.called_off("scan"), job_queue.called_off("thumbnail")))

    job_queue.listen_for_settled("scan", hears)
    for way in ("task", "pass", "all"):
        await _cancel(job_queue, way, await job_queue.enqueue("scan"), "scan")

    assert said == [(False, False), (True, False), (True, True)]
    assert not job_queue.called_off("scan"), "and nothing is once the cancel is over"


async def test_what_a_cancel_took_is_told_of_when_a_later_part_of_it_fails(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(queue_controls, "_STOP_CHUNK", 1)
    noop_handler("scan")
    for n in range(3):
        await job_queue.enqueue("scan", {"n": n})
    told: list[str] = []

    async def hears(job_id: str) -> None:
        told.append(job_id)

    job_queue.listen_for_settled("scan", hears)
    fetch, asked = queue_rows._fetch, []

    async def fails_the_second(*args: object) -> object:
        asked.append(args)
        if len(asked) == 2:
            raise OSError("the disk went")
        return await fetch(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(queue_controls, "_fetch", fails_the_second)
    with pytest.raises(OSError, match="the disk went"):
        await job_queue.cancel_everything()

    canceled = (await job_queue.list(state=JobState.CANCELED)).jobs
    assert told == [one.id for one in canceled] and len(told) == 1


@WAYS
async def test_a_listener_that_fails_keeps_no_other_from_hearing_of_a_cancel(
    job_queue: JobQueue, way: str
) -> None:
    noop_handler("tidy_up")
    heard: list[str] = []

    async def broken() -> None:
        raise RuntimeError("it broke")

    async def hears() -> None:
        heard.append("canceled")

    job_queue.listen_for_canceled("tidy_up", broken)
    job_queue.listen_for_canceled("tidy_up", hears)
    job_id = await job_queue.enqueue("tidy_up", {})

    await _cancel(job_queue, way, job_id, "tidy_up")

    assert heard == ["canceled"]
