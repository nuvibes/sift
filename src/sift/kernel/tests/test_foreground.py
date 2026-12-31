# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job's statements wait a moment for a request's statement, and never anything else."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import foreground
from sift.kernel.db import Database
from sift.kernel.log import JobCost, costing
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until
from sift.testing.recorded_asyncio import RecordedAsyncio


@pytest.fixture
def one_request() -> Iterator[None]:
    foreground.request_began()
    try:
        yield
    finally:
        foreground.request_ended()


def test_a_task_is_serving_only_while_its_request_is_answered() -> None:
    assert foreground.serving() is False
    foreground.request_began()
    try:
        assert foreground.serving() is True
    finally:
        foreground.request_ended()
    assert foreground.serving() is False


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> RecordedAsyncio:
    """The bound of every wait a statement enters."""
    entered = RecordedAsyncio()
    monkeypatch.setattr(foreground, "asyncio", entered)
    return entered


@pytest.mark.usefixtures("one_request")
async def test_a_jobs_statement_waits_while_a_requests_statement_runs(
    waits: RecordedAsyncio, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Longer than any stall, so only the statement's end ends the wait.
    monkeypatch.setattr(foreground, "YIELD_LONGEST_SECONDS", HELD_SECONDS)
    cost = JobCost()
    with foreground.a_requests_statement(), costing(cost):
        assert foreground.statements_answering() == 1
        waiting = asyncio.create_task(foreground.screens_first(False))
        await until(lambda: waits.bounds, "the job's statement waiting")
        began = time.perf_counter()
        await asyncio.sleep(0.02)
        assert not waiting.done(), "a request's statement is running"
        waited_ms = (time.perf_counter() - began) * 1000
    await asyncio.wait_for(waiting, EVENTUALLY_SECONDS)
    assert foreground.statements_answering() == 0
    assert cost.summary()["screens_waits"] == 1, "the wait is on the job's record"
    assert cost.summary()["screens_wait_ms"] >= int(waited_ms)


@pytest.mark.usefixtures("one_request")
async def test_a_request_with_no_statement_running_holds_nobody(waits: RecordedAsyncio) -> None:
    with costing(JobCost()):
        await foreground.screens_first(False)
    assert waits.bounds == []


@pytest.mark.usefixtures("one_request")
async def test_the_wait_is_bounded_and_never_inside_a_write_or_outside_a_job(
    waits: RecordedAsyncio,
) -> None:
    with foreground.a_requests_statement():
        with costing(JobCost()):
            # The writer asks first, while the job's whole wait is still unspent.
            await foreground.screens_first(True)
            assert waits.bounds == [], "the writer"
            began = time.monotonic()
            await asyncio.wait_for(foreground.screens_first(False), EVENTUALLY_SECONDS)
            assert time.monotonic() - began >= foreground.YIELD_LONGEST_SECONDS
            assert waits.bounds == [foreground.YIELD_LONGEST_SECONDS]
        await foreground.screens_first(False)
        assert len(waits.bounds) == 1, "a request's own"


async def test_answering_counts_the_requests_and_never_goes_below_nought() -> None:
    foreground.request_began()
    foreground.request_began()
    assert foreground.answering() == 2
    for _ in range(3):
        foreground.request_ended()
    assert foreground.answering() == 0
    with foreground.a_requests_statement():
        assert foreground.statements_answering() == 0, "outside a request, nobody's statement"
    # It returns on its first step, waiting for nothing.
    with costing(JobCost()), pytest.raises(StopIteration):
        foreground.screens_first(False).send(None)


@pytest.mark.usefixtures("one_request")
async def test_a_jobs_reads_and_writes_wait_and_a_requests_do_not(
    tmp_path: Path, waits: RecordedAsyncio
) -> None:
    database = Database(tmp_path / "test.sqlite3")
    await database.connect()
    try:
        await database.fetch_all("SELECT 1")
        async with database.write() as connection:
            await connection.execute("SELECT 1")
        assert waits.bounds == [], "a request's own statements"
        cost = JobCost()
        with foreground.a_requests_statement(), costing(cost):
            began = time.monotonic()
            await database.fetch_one("SELECT 1")
            async with database.write():
                await database.fetch_all("SELECT 1")
            waited = time.monotonic() - began
        earned = foreground.YIELD_SHARE * (time.perf_counter() - cost.began)
        assert waited >= foreground.YIELD_LONGEST_SECONDS
        # The first wait is whole; the second is what the job's share has earned since.
        assert waits.bounds[0] == foreground.YIELD_LONGEST_SECONDS
        assert sum(waits.bounds[1:]) <= earned
    finally:
        await database.close()


@pytest.mark.usefixtures("one_request")
async def test_a_job_gives_the_screens_a_share_of_its_time_not_a_wait_per_statement(
    waits: RecordedAsyncio,
) -> None:
    cost = JobCost()
    with foreground.a_requests_statement(), costing(cost):
        for _ in range(20):
            await foreground.screens_first(False)
        took = time.perf_counter() - cost.began
        # The first wait and the share since: twenty statements, not twenty waits.
        assert sum(waits.bounds) <= foreground.YIELD_LONGEST_SECONDS + foreground.YIELD_SHARE * took
        assert cost.summary()["screens_waits"] == len(waits.bounds)

        # Two parts of one job asking together share one balance: the second finds it spent.
        asked = len(waits.bounds)
        with costing(JobCost()):
            await asyncio.gather(foreground.screens_first(False), foreground.screens_first(False))
        assert len(waits.bounds) == asked + 1


def test_background_work_somebody_waits_for_counts_as_a_requests() -> None:
    with foreground.for_a_person():
        assert foreground.serving() is True
    assert foreground.serving() is False
