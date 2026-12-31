# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job's wait for a model is on its record; the model's work on its own pictures is not."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from sift.kernel import log as log_module
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobContext, JobQueue, WorkerPool, register_handler, worker_pool
from sift.kernel.log import JobCost, costing, note_model_wait
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import gather
from sift.kernel.ml.child import ChildRunner
from sift.kernel.ml.gather import Gatherer
from sift.kernel.ml.runtime import Loaded
from sift.kernel.ml.steps import Step
from sift.kernel.ml.weights import Weight, WeightStore, try_parked_again
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until


class Clock:
    """Seconds that pass only when a test says so."""

    def __init__(self) -> None:
        self.now = 0.0
        self.read = threading.Event()

    def __call__(self) -> float:
        self.read.set()
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    one = Clock()
    stood_in = SimpleNamespace(perf_counter=one, monotonic=one)
    monkeypatch.setattr(gather, "time", stood_in)
    monkeypatch.setattr(ml_child, "time", stood_in)
    return one


class Model:
    """Takes `took` seconds of the clock a run. The first run is held until released."""

    def __init__(self, clock: Clock, *, took: float = 1.0) -> None:
        self.clock = clock
        self.took = took
        self.runs: list[list[Any]] = []
        self.started = threading.Event()
        self.release = threading.Event()

    def run(self, pictures: list[Any]) -> list[Any]:
        self.runs.append(list(pictures))
        self.started.set()
        self.release.wait(HELD_SECONDS)
        self.clock.now += self.took
        if len(pictures) > 1 and "bad" in pictures:
            raise ValueError("a picture for this model has to be in colour")
        return pictures


def _asked(gatherer: Gatherer, *pictures: str) -> tuple[JobCost, asyncio.Task[list[Any]]]:
    """A job of its own asking for these pictures."""
    cost = JobCost(began=0.0)
    with costing(cost):
        return cost, asyncio.create_task(gatherer.ask(pictures))


def _waited(cost: JobCost) -> tuple[int, int]:
    said = cost.summary(ended=100.0)
    return said["model_wait_ms"], said["model_waits"]


async def _held(
    clock: Clock, size: int, **kwargs: Any
) -> tuple[Model, Gatherer, JobCost, asyncio.Task[list[Any]]]:
    """A model held on a first job's run, which began with nobody ahead of it."""
    model = Model(clock, **kwargs)
    gatherer = Gatherer(model.run, lambda: size)
    cost, task = _asked(gatherer, "first")
    assert await asyncio.to_thread(model.started.wait, EVENTUALLY_SECONDS)
    return model, gatherer, cost, task


@pytest.mark.unit
async def test_a_job_that_asks_a_busy_model_waits_for_its_run_and_one_that_finds_it_free_does_not(
    clock: Clock,
) -> None:
    model, gatherer, first, reading = await _held(clock, 8, took=5.0)
    clock.now = 1.0
    second, waiting = _asked(gatherer, "a", "b")
    third, beside = _asked(gatherer, "c")
    await asyncio.sleep(0)
    model.release.set()
    await asyncio.gather(reading, waiting, beside)

    assert model.runs == [["first"], ["a", "b", "c"]]
    # Asked at 1, their run began at 6 and took five more, which is work.
    assert _waited(second) == _waited(third) == (5000, 1)
    assert _waited(first) == (0, 0)


@pytest.mark.unit
async def test_a_file_waits_while_the_files_before_it_are_read_apart_but_not_in_its_own_run(
    clock: Clock,
) -> None:
    model, gatherer, _, reading = await _held(clock, 8, took=2.0)
    one, kept = _asked(gatherer, "a")
    other, bad = _asked(gatherer, "bad")
    await asyncio.sleep(0)
    model.release.set()
    await asyncio.gather(reading, kept, bad)

    assert model.runs == [["first"], ["a", "bad"], ["a"], ["bad"]]
    # Both waited out the first run; the group's was theirs, and then one waited out the other's.
    assert _waited(one) == (2000, 1)
    assert _waited(other) == (4000, 2)


@pytest.mark.unit
async def test_a_job_stopped_while_it_waits_keeps_the_wait_it_had(clock: Clock) -> None:
    model, gatherer, first, reading = await _held(clock, 8)
    stopped, waiting = _asked(gatherer, "a")
    await asyncio.sleep(0)
    clock.now = 3.0
    waiting.cancel()
    reading.cancel()
    await asyncio.gather(waiting, reading, return_exceptions=True)
    model.release.set()

    assert _waited(stopped) == (3000, 1)
    assert _waited(first) == (0, 0), "stopped inside its own run"


@pytest.mark.unit
async def test_a_wait_inside_a_shared_run_is_each_file_s_job_s_and_no_other_s(clock: Clock) -> None:
    """The run asks for the model itself, which something else may be using. The task that reads
    the queue began in the first job, whose files are not in this run; a request has no job."""
    model, gatherer, first, reading = await _held(clock, 8, took=0.0)
    quiet = model.run

    def behind_another_ask(pictures: list[Any]) -> list[Any]:
        note_model_wait(20.0, 21.0)
        return quiet(pictures)

    gatherer._run = behind_another_ask
    second, waiting = _asked(gatherer, "a")
    third, beside = _asked(gatherer, "b")
    request = asyncio.create_task(gatherer.ask(["typed"]))
    await asyncio.sleep(0)
    model.release.set()
    await asyncio.gather(reading, waiting, beside, request)

    assert model.runs[1:] == [["a", "b", "typed"]]
    assert _waited(second) == _waited(third) == (1000, 2)
    assert _waited(first) == (0, 0)


WEIGHT = Weight(
    id="probe",
    role="reader",
    family="probe",
    revision="1",
    url="",
    digest="",
    size_bytes=0,
    archive_member=None,
    licence="MIT",
)
LOADED = Loaded(weight=WEIGHT, session=None, inputs=("X",), outputs=("Y",), device="cpu")
BLOB = np.ones((1, 2), dtype=np.float32)

ASKS: dict[str, Callable[[ChildRunner], object]] = {
    "load": lambda runner: runner.load(WEIGHT),
    "run": lambda runner: runner.run(LOADED, BLOB),
    "run_shared": lambda runner: runner.run_shared(LOADED, BLOB),
    "step": lambda runner: runner.step(Step("sift.kernel.tests.steps_probe", "where"), None, {}),
    "encode": lambda runner: runner.encode(WEIGHT, "words"),
}


@pytest.fixture
def runner(settings: Settings, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> ChildRunner:
    """A runner whose child is stood in: every ask takes it two seconds of the clock."""
    hardware = HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 << 30,
        worker_concurrency=3,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )
    one = ChildRunner(WeightStore(settings, "probe"), hardware, feature="Probe")

    def ask(frame: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        clock.now += 2.0
        return {
            "inputs": ["X"],
            "outputs": ["Y"],
            "device": "cpu",
            "ids": [1],
            "eos": 2,
            "answer": {},
        }

    monkeypatch.setattr(one, "_ask", ask)
    return one


@pytest.mark.unit
@pytest.mark.parametrize("ask", ASKS.values(), ids=ASKS)
def test_every_ask_of_the_model_process_files_its_wait_for_the_one_ahead(
    runner: ChildRunner, clock: Clock, ask: Callable[[ChildRunner], object]
) -> None:
    cost = JobCost(began=0.0)

    def job() -> None:
        with costing(cost):
            ask(runner)

    with runner._free():
        clock.now = 1.0
        clock.read.clear()
        asking = threading.Thread(target=job)
        asking.start()
        assert clock.read.wait(EVENTUALLY_SECONDS)
        clock.now = 4.0
    asking.join(EVENTUALLY_SECONDS)

    assert not asking.is_alive()
    assert _waited(cost) == (3000, 1)


@pytest.mark.unit
@pytest.mark.parametrize("ask", ASKS.values(), ids=ASKS)
def test_an_ask_of_a_free_model_process_waited_for_nothing_however_long_it_worked(
    runner: ChildRunner, clock: Clock, ask: Callable[[ChildRunner], object]
) -> None:
    cost = JobCost(began=0.0)
    with costing(cost):
        ask(runner)

    assert clock.now >= 2.0
    assert _waited(cost) == (0, 0)


@pytest.mark.integration
@pytest.mark.usefixtures("clean_handlers")
async def test_the_wait_reaches_the_job_s_line_and_the_minute(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two jobs at one model that reads one picture at a time."""
    summaries: list[dict[str, Any]] = []
    real = worker_pool.log.info

    def info(event: str, **fields: Any) -> None:
        if event == "job.summary":
            summaries.append(fields)
        real(event, **fields)

    monkeypatch.setattr(worker_pool.log, "info", info)

    def slow(pictures: list[Any]) -> list[Any]:
        time.sleep(0.3)
        return pictures

    gatherer = Gatherer(slow, lambda: 1)
    both = asyncio.Barrier(2)

    async def describes(context: JobContext) -> None:
        await both.wait()
        await gatherer.ask(["a"])

    register_handler("asks_a_model", describes, name="Test job")
    for _ in range(2):
        await job_queue.enqueue("asks_a_model")
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.01)
    await pool.start()
    try:
        await until(lambda: len(summaries) == 2, "both jobs' lines")
        minute = pool.minute.so_far().kinds["asks_a_model"]
    finally:
        await pool.stop()

    waits = sorted(one["model_wait_ms"] for one in summaries)
    assert waits[0] < 150 and waits[1] >= 250
    assert sorted(one["model_waits"] for one in summaries)[1] == 1
    assert minute.model_wait_ms == sum(waits)
    assert log_module.job_cost() is None


@pytest.mark.parametrize("words", [(), ("The models aren't here.", "No models.")])
async def test_models_arriving_start_the_tasks_in_their_words_or_every_file_of_several_products(
    monkeypatch: pytest.MonkeyPatch, words: tuple[str, ...]
) -> None:
    asked: list[dict[str, str]] = []

    class Queue:
        async def unblock(self, **named: str) -> list[str]:
            asked.append(named)
            return [f"job-{len(asked)}"]

    monkeypatch.setattr("sift.kernel.jobs.registered_product_carriers", lambda: {"b", "a"})

    started = await try_parked_again(Queue(), waiting_for=words)  # type: ignore[arg-type]

    if not words:
        assert (asked, started) == ([{"job_type": "a"}, {"job_type": "b"}], ["job-1", "job-2"])
    else:
        assert (asked, started) == ([{"waiting_for": one} for one in words], ["job-1", "job-2"])
