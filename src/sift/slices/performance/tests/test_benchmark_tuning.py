# SPDX-License-Identifier: AGPL-3.0-or-later
"""The short run that sizes newly downloaded models on the GPU, the note of a storage run, and an
automatic run that stopped without a person's Skip."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, JobState, register_handler
from sift.slices.performance import benchmark
from sift.slices.performance.benchmark import (
    BENCHMARK,
    TUNE,
    AutomaticRun,
    FirstBenchmark,
    ThenScan,
    ask_for_tuning,
)
from sift.slices.performance.tests.test_benchmark import Measures, _note, _nothing, a_run

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("first_folder_benchmarks")]


def test_the_storage_note_says_how_long_the_last_one_took_here() -> None:
    assert benchmark.storage_said(last=None) == benchmark.MEASURING_STORAGE
    said = benchmark.storage_said(last=724.0)
    assert said == f"{benchmark.ONE_STORAGE} The last measurement here took about 12 minutes."


async def test_new_models_ask_for_one_short_run_and_none_asks_for_nothing(
    job_queue: JobQueue,
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    assert await ask_for_tuning(job_queue, [], requested_by="admin-1") is None
    job_id = await ask_for_tuning(job_queue, ["Faces", "Smart Search"], requested_by="admin-1")
    assert job_id is not None
    job = await job_queue.get(job_id)
    assert job is not None and job.payload == {TUNE: ["Faces", "Smart Search"]}
    assert (job.requested_by, job.max_attempts) == ("admin-1", 1)


class Tunes(Measures):
    def __init__(self) -> None:
        super().__init__(None)
        self.tuned: list[list[str]] = []

    async def tune_new(self, names: Sequence[str]) -> list[str]:
        self.tuned.append(list(names))
        return ["Faces could not be sized on the GPU."]

    async def run(self, *, since: float | None = None) -> None:
        raise AssertionError("the short run measures nothing else")


async def test_the_short_run_tunes_only_the_new_models_and_says_what_it_could_not(
    temp_db: Database, job_queue: JobQueue
) -> None:
    runner = Tunes()
    first, _hub, told, go = await a_run(
        temp_db, job_queue, None, runner=runner, payload={TUNE: ["Faces"]}
    )
    await go()
    assert runner.tuned == [["Faces"]]
    assert await _note(job_queue) == (f"{benchmark.TUNED_NEW} Faces could not be sized on the GPU.")
    assert first.run is None and told == [], "nothing is set and no toast is the short run's"


@pytest.mark.parametrize(
    ("payload", "cancel"),
    [({"root_id": "root-1"}, False), ({}, True)],
    ids=["ended_otherwise", "pressed_and_canceled"],
)
async def test_an_automatic_run_that_stopped_without_a_skip_says_it_stopped(
    job_queue: JobQueue, payload: dict[str, str], cancel: bool
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    job_id = await job_queue.enqueue(BENCHMARK, payload, requested_by=None)
    if cancel:
        await job_queue.cancel(job_id)
        job = await job_queue.get(job_id)
        assert job is not None and job.state is JobState.CANCELED
    first = FirstBenchmark(AutomaticRun(job_id=job_id, state="running", said=benchmark.RUNNING))

    async def scan(_root_id: str, _by: str | None) -> None:
        raise AssertionError("no scan was asked for")

    await ThenScan(queue=job_queue, first=first, scan=scan)(job_id)
    assert first.run is not None and first.run.state == "failed"
    assert first.run.said == benchmark.failed_sentence(benchmark.STOPPED)
