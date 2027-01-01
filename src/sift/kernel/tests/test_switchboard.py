# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from sift.kernel import settings_registry
from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    JobSwitchedOff,
    Readiness,
    Switch,
    Switchboard,
    WorkerPool,
    register_handler,
    schedules,
)
from sift.kernel.jobs.families import Family, products_of
from sift.kernel.jobs.schedules import ScheduledTask
from sift.kernel.jobs.switchboard import QuietHold, one_reading, one_reading_now

pytestmark = pytest.mark.usefixtures("clean_handlers")


def _switch(
    on: bool, *, key: str = "scanning.enabled", refusal: str = "Scanning is off."
) -> Switch:
    async def answer() -> bool:
        return on

    return Switch(key=key, refusal=refusal, on=answer)


def _noop(job_type: str) -> None:
    async def handler(context: JobContext) -> None:
        return None

    register_handler(job_type, handler, name="Test job")


@pytest.mark.unit
async def test_an_empty_board_allows_everything() -> None:
    board = Switchboard()

    assert await board.refusal("scan") is None
    assert board.switch_of("scan") is None
    assert await board.readiness() == {}


@pytest.mark.unit
async def test_several_job_types_share_one_switch() -> None:
    board = Switchboard()
    board.declare(_switch(False), "scan", "library_scan", "library_reconcile")

    for job_type in ("scan", "library_scan", "library_reconcile"):
        assert await board.refusal(job_type) == "Scanning is off."
    assert await board.refusal("probe") is None, "a type outside the switch was caught by it"


@pytest.mark.unit
async def test_a_switch_that_cannot_be_read_is_treated_as_on() -> None:

    async def explode() -> bool:
        raise RuntimeError("the settings table is not there")

    board = Switchboard()
    board.declare(Switch(key="importing.scan", refusal="off", on=explode), "scan")

    assert await board.refusal("scan") is None


@pytest.mark.unit
async def test_a_readiness_that_cannot_be_read_is_left_out_rather_than_called_not_ready() -> None:

    async def fine() -> Readiness:
        return Readiness(ready=True)

    async def explode() -> Readiness:
        raise RuntimeError("no")

    board = Switchboard()
    board.declare_ready(Family.SEMANTIC, fine)
    board.declare_ready(Family.IDENTIFY, explode)

    answers = await board.readiness()

    assert answers == {Family.SEMANTIC: Readiness(ready=True)}
    assert Family.IDENTIFY not in answers


@pytest.mark.unit
async def test_callers_arriving_together_share_one_ask_and_a_later_caller_asks_again() -> None:
    asked = 0
    gate = asyncio.Event()

    async def slow() -> Readiness:
        nonlocal asked
        asked += 1
        await gate.wait()
        return Readiness(ready=True)

    board = Switchboard()
    board.declare_ready(Family.SEMANTIC, slow)
    callers = [asyncio.ensure_future(board.readiness()) for _ in range(8)]
    await asyncio.sleep(0)
    gate.set()
    answers = await asyncio.gather(*callers)

    assert asked == 1
    assert all(one == {Family.SEMANTIC: Readiness(ready=True)} for one in answers)
    answers[0].clear()
    assert await board.readiness() == {Family.SEMANTIC: Readiness(ready=True)}
    assert asked == 2


async def test_enqueue_refuses_work_that_is_switched_off(job_queue: JobQueue) -> None:
    _noop("scan")
    job_queue.switchboard.declare(_switch(False), "scan")

    with pytest.raises(JobSwitchedOff, match="Scanning is off"):
        await job_queue.enqueue("scan", {"root_id": "r1"})

    assert (await job_queue.list(job_type="scan")).total == 0, "the job was written down anyway"


async def test_enqueue_allows_the_same_work_once_the_switch_is_on(job_queue: JobQueue) -> None:
    _noop("scan")
    job_queue.switchboard.declare(_switch(True), "scan")

    job_id = await job_queue.enqueue("scan", {"root_id": "r1"})

    assert job_id
    assert (await job_queue.list(job_type="scan")).total == 1


async def test_a_queued_job_is_cancelled_rather_than_run_when_the_switch_moves(
    job_queue: JobQueue,
) -> None:
    ran: list[str] = []

    async def handler(context: JobContext) -> None:
        ran.append(context.job.id)

    register_handler("scan", handler, name="Test job")
    job_id = await job_queue.enqueue("scan", {"root_id": "r1"})

    job_queue.switchboard.declare(_switch(False), "scan")
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        for _ in range(200):
            job = await job_queue.get(job_id)
            if job is not None and job.state is JobState.CANCELED:
                break
            await _tick()
    finally:
        await pool.stop()

    job = await job_queue.get(job_id)
    assert job is not None
    assert job.state is JobState.CANCELED, f"a switched-off job ended {job.state}"
    assert ran == [], "the handler ran for work that was switched off"


async def _tick() -> None:
    await asyncio.sleep(0.01)


@pytest.mark.unit
async def test_the_switches_are_listed_by_type_and_the_list_is_a_copy() -> None:
    board = Switchboard()
    scan = _switch(True)
    board.declare(scan, "scan_walk", "scan_pass")

    listed = board.switches()
    listed.pop("scan_walk")

    assert board.switches() == {"scan_walk": scan, "scan_pass": scan}


@pytest.mark.unit
async def test_a_window_says_the_hour_it_opens_and_nothing_it_cannot_read() -> None:
    board = Switchboard()
    assert await board.window_opens(Family.IDENTIFY) is None

    async def at_ten() -> str:
        return " 22:00 "

    board.declare_window(Family.IDENTIFY, at_ten)
    assert await board.window_opens(Family.IDENTIFY) == "22:00"

    async def blank() -> str:
        return "  "

    board.declare_window(Family.IDENTIFY, blank)
    assert await board.window_opens(Family.IDENTIFY) is None

    async def unreadable() -> str:
        raise OSError("the settings database is locked")

    board.declare_window(Family.IDENTIFY, unreadable)
    assert await board.window_opens(Family.IDENTIFY) is None


@pytest.mark.unit
async def test_quiet_hours_that_cannot_be_read_hold_nothing_back() -> None:
    from sift.kernel.jobs.switchboard import NOTHING_HELD

    board = Switchboard()

    async def unreadable() -> object:
        raise OSError("the settings database is locked")

    board.declare_quiet_hours(unreadable)  # type: ignore[arg-type]

    assert await board.quiet_hold() == NOTHING_HELD


async def test_each_question_reads_its_settings_once_and_a_nested_one_shares_it() -> None:
    seen: list[object] = []

    async def remember() -> bool:
        seen.append(one_reading_now())
        return True

    async def ready() -> Readiness:
        seen.append(one_reading_now())
        return Readiness(ready=True)

    async def quiet() -> QuietHold:
        seen.append(one_reading_now())
        return QuietHold()

    board = Switchboard()
    board.declare(Switch(key="k", refusal="off", on=remember), "a", "b")
    board.declare_ready(Family.SCAN, ready)
    board.declare_ready(Family.SEMANTIC, ready)
    board.declare_quiet_hours(quiet)

    await board.readiness()
    await board.quiet_hold()
    async with one_reading():
        outer = one_reading_now()
        await board.refusal("a")
        await board.refusal("b")

    assert None not in seen
    assert seen[0] is seen[1], "one question, one reading"
    assert seen[2] is not seen[0], "the next question reads again"
    assert seen[3] is seen[4] is outer, "a question inside another shares its reading"
    assert one_reading_now() is None


@pytest.mark.unit
async def test_an_answer_to_an_earlier_ask_does_not_clear_the_one_out_now() -> None:
    board = Switchboard()
    assert await board.readiness() == {}
    stale: asyncio.Future[dict[Family, Readiness]] = asyncio.get_running_loop().create_future()
    stale.set_result({})
    current = asyncio.ensure_future(board._ask_every_family())
    board._asking = current
    board._asked(stale)
    assert board._asking is current, "the answer out now is still shared"
    await current


async def test_what_activity_reads_as_off_never_refuses_work() -> None:
    board = Switchboard()
    told: list[bool] = [True]

    async def starts_on_its_own() -> bool:
        return told[0]

    board.declare_shown(starts_on_its_own, "audio_fingerprint")
    assert await board.refusal("audio_fingerprint") is None
    assert await board.shown_off("audio_fingerprint") is False
    told[0] = False
    assert await board.shown_off("audio_fingerprint") is True
    assert await board.refusal("audio_fingerprint") is None, "shown off, never refused"
    assert await board.shown_off("undeclared") is False


async def test_a_declaration_that_cannot_be_read_reads_as_on_and_a_refusing_switch_as_off() -> None:
    board = Switchboard()

    async def explode() -> bool:
        raise RuntimeError("no database")

    board.declare_shown(explode, "audio_fingerprint")
    assert await board.shown_off("audio_fingerprint") is False
    board.declare(_switch(False), "scan")
    assert await board.shown_off("scan") is True


def test_a_passes_products_and_a_sub_tasks_one() -> None:
    assert products_of(Family.GENERATE) == ["previews", "sprites", "thumbnails"]
    assert products_of(job_type="face_scan") == ["faces"]
    assert products_of(job_type="no_such_type") == []


async def test_a_when_refuses_unpressed_work_and_is_never_switched_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = ScheduledTask(id="sweep", title="Sweep", explain="Sweeps.", job_type="sweep")
    monkeypatch.setitem(schedules._REGISTRY, task.id, task)

    def retired(key: str, read: Any) -> None:
        monkeypatch.setitem(
            settings_registry._RETIRED,
            key,
            settings_registry.Retired(
                key=key, into=(task.when_key,), read=read, write=lambda v, _o: (v,), why="test"
            ),
        )

    retired("sweep.enabled", schedules._still_starts)
    retired("sweep.renamed", lambda values: values[0])
    board = Switchboard()
    for job_type, key in (
        ("when", task.when_key),
        ("retired_when", "sweep.enabled"),
        ("renamed", "sweep.renamed"),
        ("switch", "feature.enabled"),
    ):
        board.declare(_switch(False, key=key), job_type)

    for job_type in ("when", "retired_when", "renamed", "switch"):
        assert await board.refusal(job_type) is not None, "unpressed work is refused"
    assert [await board.shown_off(one) for one in ("when", "retired_when")] == [False, False]
    assert [await board.switched_off(one) for one in ("renamed", "switch")] == [True, True]
    assert await board.switched_off("undeclared") is False
