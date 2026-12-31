# SPDX-License-Identifier: AGPL-3.0-or-later
"""A request's write goes before the jobs' writes already waiting for the writer."""

from __future__ import annotations

import asyncio
import time

import pytest

from sift.kernel import db_writer, foreground
from sift.kernel.db import Database
from sift.kernel.db_writer import WriteTurn

HOLD = 0.03
JOBS = 12


async def _a_jobs_write(database: Database, order: list[str], name: str) -> None:
    async with database.write():
        order.append(name)
        await asyncio.sleep(HOLD)


async def _a_requests_write(database: Database, order: list[str]) -> float:
    foreground.request_began()
    try:
        asked = time.perf_counter()
        async with database.write():
            waited = time.perf_counter() - asked
            order.append("request")
        return waited
    finally:
        foreground.request_ended()


async def test_a_requests_write_waits_out_one_write_not_the_line(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    order: list[str] = []
    jobs = [asyncio.create_task(_a_jobs_write(temp_db, order, f"job{n}")) for n in range(JOBS)]
    await asyncio.sleep(HOLD / 3)
    waited = await asyncio.create_task(_a_requests_write(temp_db, order))
    await asyncio.gather(*jobs)

    # Behind the write running when it asked, ahead of the eleven waiting.
    assert order.index("request") == 1
    assert waited < 3 * HOLD
    assert sorted(order) == sorted(["request", *(f"job{n}" for n in range(JOBS))])


async def test_a_job_passed_over_long_enough_goes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_writer, "JOB_PASSED_OVER_SECONDS", 0.0)
    turn = WriteTurn()
    order: list[str] = []

    async def takes(name: str, request: bool) -> None:
        if request:
            foreground.request_began()
        try:
            async with turn:
                order.append(name)
        finally:
            if request:
                foreground.request_ended()

    async with turn:
        job = asyncio.create_task(takes("job", False))
        await asyncio.sleep(0)
        request = asyncio.create_task(takes("request", True))
        await asyncio.sleep(0)
    await asyncio.gather(job, request)

    assert order == ["job", "request"]


async def test_a_line_of_jobs_that_all_waited_long_lets_a_request_in_after_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(db_writer, "JOB_PASSED_OVER_SECONDS", 0.0)
    turn = WriteTurn()
    order: list[str] = []

    async def takes(name: str) -> None:
        if name.startswith("request"):
            foreground.request_began()
        try:
            async with turn:
                order.append(name)
        finally:
            if name.startswith("request"):
                foreground.request_ended()

    async with turn:
        names = ("job1", "job2", "job3", "request1", "request2")
        waiting = [asyncio.create_task(takes(name)) for name in names]
        await asyncio.sleep(0)
    await asyncio.gather(*waiting)

    assert order == ["job1", "request1", "job2", "request2", "job3"]


async def test_a_waiter_that_gives_up_leaves_the_turn_to_the_next() -> None:
    turn = WriteTurn()
    order: list[str] = []

    async def takes(name: str) -> None:
        async with turn:
            order.append(name)

    async with turn:
        gone = asyncio.create_task(takes("gone"))
        stays = asyncio.create_task(takes("stays"))
        await asyncio.sleep(0)
        gone.cancel()
        await asyncio.sleep(0)
    await stays
    with pytest.raises(asyncio.CancelledError):
        await gone

    assert order == ["stays"]
    assert not turn.locked()


async def test_a_turn_handed_to_a_waiter_cancelled_in_that_moment_is_passed_on() -> None:
    turn = WriteTurn()
    order: list[str] = []

    async def takes(name: str) -> None:
        async with turn:
            order.append(name)

    async with turn:
        first = asyncio.create_task(takes("first"))
        second = asyncio.create_task(takes("second"))
        await asyncio.sleep(0)
    # The turn is `first`'s now, and `first` has not run yet.
    first.cancel()
    await second
    with pytest.raises(asyncio.CancelledError):
        await first

    assert order == ["second"]
    assert not turn.locked()


async def _press_beside_a_job(writes: int) -> list[str]:
    """A press of `writes` writes with a moment between each, beside a job that writes again and
    again and is waiting for the turn at every one of them."""
    turn = WriteTurn()
    order: list[str] = []

    async def job() -> None:
        for _ in range(writes + 2):
            async with turn:
                order.append("job")
                await asyncio.sleep(HOLD / 3)

    async def press() -> None:
        foreground.request_began()
        try:
            for _ in range(writes):
                async with turn:
                    order.append("press")
                await asyncio.sleep(0)
        finally:
            foreground.request_ended()

    going = asyncio.create_task(job())
    await asyncio.sleep(HOLD / 10)
    await asyncio.create_task(press())
    await going
    # From the press's first write on: how many of the job's ran before it depends on the clock.
    return order[order.index("press") :]


async def test_a_presss_writes_run_together_past_a_job_that_waits() -> None:
    order = await _press_beside_a_job(4)
    # All four before the job writes again.
    assert order[:5] == ["press", "press", "press", "press", "job"], order


async def test_without_the_turn_kept_a_job_takes_every_moment_between(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(db_writer, "REQUEST_NEXT_SECONDS", 0.0)
    order = await _press_beside_a_job(4)
    assert order[:4] == ["press", "job", "press", "job"], order


async def test_a_turn_kept_for_a_request_goes_to_the_job_when_none_comes() -> None:
    turn = WriteTurn()
    order: list[str] = []

    async def job() -> None:
        async with turn:
            order.append("job")

    foreground.request_began()
    try:
        async with turn:
            waiting = asyncio.create_task(job())
            await asyncio.sleep(0)
    finally:
        foreground.request_ended()
    assert order == [] and turn.locked()
    await asyncio.wait_for(waiting, 1.0)
    assert order == ["job"] and not turn.locked()


async def test_a_job_passed_over_long_enough_is_not_kept_waiting_for_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(db_writer, "JOB_PASSED_OVER_SECONDS", 0.0)
    monkeypatch.setattr(db_writer, "REQUEST_NEXT_SECONDS", 30.0)
    order = await asyncio.wait_for(_press_beside_a_job(2), 5.0)
    assert order[:3] == ["press", "job", "press"], order


async def test_a_job_that_gives_up_while_the_turn_is_kept_leaves_it_free() -> None:
    turn = WriteTurn()

    async def job() -> None:
        async with turn:
            pass

    foreground.request_began()
    try:
        async with turn:
            waiting = asyncio.create_task(job())
            await asyncio.sleep(0)
    finally:
        foreground.request_ended()
    waiting.cancel()
    await asyncio.sleep(3 * db_writer.REQUEST_NEXT_SECONDS + 0.05)
    assert not turn.locked()


async def test_a_request_gone_from_the_front_of_the_line_is_not_handed_the_turn() -> None:
    turn = WriteTurn()
    order: list[str] = []

    async def takes(name: str) -> None:
        foreground.request_began()
        try:
            async with turn:
                order.append(name)
        finally:
            foreground.request_ended()

    async with turn:
        gone = asyncio.create_task(takes("gone"))
        await asyncio.sleep(0)
        next_one = asyncio.create_task(takes("next"))
        await asyncio.sleep(0)
        gone.cancel()
        await asyncio.wait({gone})
    async with asyncio.timeout(5):
        await next_one

    assert order == ["next"]
