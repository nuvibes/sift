# SPDX-License-Identifier: AGPL-3.0-or-later
"""A benchmark pressed while work runs, on the real queue, pool and ledger."""

from __future__ import annotations

import asyncio
import importlib
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import device_load
from sift.kernel import subprocess as tools
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, JobState, ledger_estimates, register_handler
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.work_ahead import Ahead
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.performance import (
    benchmark,
    measure_encoder,
    measure_models,
    measure_together,
    selftest,
)
from sift.slices.performance import budget as budget_module
from sift.slices.performance import runner as runner_module
from sift.slices.performance.benchmark import (
    BENCHMARK,
    AutomaticRun,
    FirstBenchmark,
    FirstFolder,
    ThenScan,
    WhenQuiet,
    ask_for_run,
    run_benchmark,
)
from sift.slices.performance.choosing import OUT_OF_TIME
from sift.slices.performance.runner import current_settings
from sift.slices.performance.selftest import Measurement
from sift.slices.performance.selftest_advice import Recommendation
from sift.slices.performance.tests.test_runner import a_machine, a_measurement, a_runner, a_store
from sift.slices.settings_hub.service import SettingsService
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until

pytestmark = pytest.mark.integration

WORK = "stand_in_picture"

#: A tool that ends by itself, and one only a kill ends while the test looks.
ENDS = "pass"
STAYS = f"import time; time.sleep({HELD_SECONDS})"

activity = importlib.import_module("sift.slices.media_jobs.router")


class Pictures:
    def __init__(self) -> None:
        self.go = asyncio.Event()
        self.running = 0

    async def handler(self, _context: JobContext) -> None:
        self.running += 1
        try:
            await self.go.wait()
        finally:
            self.running -= 1


class Holds:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.measuring = asyncio.Event()
        self.state = selftest.SelfTest()
        self.stood: int | None = None
        self.notes: list[str] = []
        self.lengths: dict[str, float] = {}
        self.unsure: frozenset[str] = frozenset()

    async def run(self, *, first_part: bool = False, since: float | None = None) -> None:
        self.measuring.set()
        await self.release.wait()
        self.state.measurement = a_measurement()

    async def measured(self) -> bool:
        return False

    async def whole_to_come(self) -> bool:
        return True

    async def whole_due(self) -> bool:
        return True

    async def first_values(self) -> dict[str, int]:
        return {}

    async def lasted(self, kind: str) -> float | None:
        return self.lengths.get(kind)

    async def keep_length(self, kind: str, seconds: float) -> None:
        self.lengths[kind] = seconds

    def recommend(
        self, measurement: Measurement, *, current: dict[str, int]
    ) -> list[Recommendation]:
        return selftest.recommend(measurement, current=current)


async def _done(_context: JobContext) -> None:
    return None


async def _until(check: Callable[[], bool], seconds: float = EVENTUALLY_SECONDS) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "the condition never became true"
        await asyncio.sleep(0.02)


async def _states(queue: JobQueue) -> dict[str, int]:
    return (await queue.counts_by_type()).get(WORK, {})


async def test_work_a_benchmark_holds_back_is_paused_says_so_and_its_wait_is_not_its_time(
    temp_db: Database, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1_000_000.0]
    stepped = SimpleNamespace(time=lambda: clock[0], monotonic=time.monotonic)
    for module in (ledger_module, ledger_estimates):
        monkeypatch.setattr(module, "time", stepped)
    # A run here ends the tick its family drains: the gap a batch rides over is not this test's.
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0.0)
    pictures, holds = Pictures(), Holds()
    first = FirstBenchmark()

    async def measure(context: JobContext) -> None:
        async def nothing(*_args: object, **_kwargs: object) -> None:
            return None

        async def none_current() -> dict[str, int]:
            return {}

        await run_benchmark(
            context,
            runner=cast(Any, holds),
            first=first,
            saves=cast(Any, nothing),
            current=none_current,
            notify=nothing,
            storage_of=nothing,
        )

    register_handler(
        WORK, pictures.handler, name="Making a stand-in picture", family=Family.GENERATE
    )
    register_handler(
        BENCHMARK,
        measure,
        name="Benchmarking the computer running Sift",
        alone=True,
        exclusive=True,
    )
    book = Ledger(temp_db, families_of={WORK: Family.GENERATE})
    await book.start()

    async def tick() -> None:
        due = await job_queue.due_by_type()
        await book.settle(due, settings={})

    for index in range(24):
        await job_queue.enqueue(WORK, {"n": index})
    pool = WorkerPool(job_queue, concurrency=12, poll_interval=0.02, watchdog=False, ledger=book)
    await pool.start()
    try:
        await _until(lambda: pictures.running == 12)
        bench = await ask_for_run(job_queue, requested_by="admin-1")
        assert bench is not None
        pictures.go.set()
        await asyncio.wait_for(holds.measuring.wait(), EVENTUALLY_SECONDS)
        pictures.go.clear()

        held = await _states(job_queue)
        assert held.get(JobState.QUEUED.value, 0) == 0, held
        assert held.get(JobState.PAUSED.value) == 12, "what it holds back is paused by it"
        await job_queue.enqueue(WORK, {"n": "arrived while it measured"})
        await tick()
        clock[0] += 720
        await tick()
        summary = await job_queue.work_summary()
        work = {WORK: KindOfWork(done=12, outstanding=summary.run[WORK].outstanding, failed=0)}
        families, _ = await activity._families_and_holds(
            job_queue, work, None, pool, summary.states, Ahead()
        )
        assert families[Family.GENERATE.value].reason == activity.PAUSED_FOR_THE_BENCHMARK

        holds.release.set()
        await _until(lambda: pictures.running == 12)
        clock[0] += 12
        pictures.go.set()
        await _until(lambda: pictures.running == 0)

        async def all_done() -> bool:
            return (await _states(job_queue)).get(JobState.DONE.value) == 25

        deadline = time.monotonic() + EVENTUALLY_SECONDS
        while not await all_done():
            assert time.monotonic() < deadline
            await asyncio.sleep(0.02)
        await tick()
    finally:
        holds.release.set()
        pictures.go.set()
        await pool.stop()

    job = await job_queue.get(bench)
    assert job is not None and job.note is not None
    assert "Sift paused 12 tasks while it measured" in job.note
    runs = await book.recent_runs(Family.GENERATE)
    after = next(one for one in runs if one.files_total == 13 and one.started_at > 1_000_000)
    assert after.seconds == 12, "the 12 minutes it waited are not its running time"
    assert all(one.seconds is not None and one.seconds <= 12 for one in runs)


async def test_a_canceled_run_stops_measuring_ends_its_tools_and_keeps_the_last_result(
    temp_db: Database, job_queue: JobQueue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store)

    async def instant(**_kwargs: object) -> Measurement:
        return a_measurement()

    monkeypatch.setattr(selftest, "measure", instant)
    await runner.run()
    kept = await runner.rates()

    steps: list[int] = []
    ended = 0
    spawned: list[Any] = []
    spawn = tools._spawn

    async def recorded(*args: Any, **kwargs: Any) -> Any:
        process = await spawn(*args, **kwargs)
        spawned.append(process)
        return process

    async def tool(code: str) -> None:
        nonlocal ended
        try:
            await tools.run([sys.executable, "-c", code], time_limit=HELD_SECONDS)
        finally:
            ended += 1

    async def ladder(**kwargs: Any) -> Measurement:
        done: list[selftest.Level] = []
        for at_once in (1, 2, 4, 8):
            steps.append(at_once)
            code = ENDS if at_once == 1 else STAYS
            await asyncio.gather(tool(code), tool(code))
            done.append(selftest.Level(at_once, 1.0, at_once, 0.0, 0.0))
            kwargs["report"](Measurement(cores=8, levels=tuple(done)))
        return Measurement(cores=8, levels=tuple(done))

    monkeypatch.setattr(tools, "_spawn", recorded)
    monkeypatch.setattr(selftest, "measure", ladder)

    async def measure(context: JobContext) -> None:
        async def nothing(*_args: object, **_kwargs: object) -> None:
            return None

        async def none_current() -> dict[str, int]:
            return {}

        await run_benchmark(
            context,
            runner=runner,
            first=FirstBenchmark(),
            saves=cast(Any, nothing),
            current=none_current,
            notify=nothing,
            storage_of=nothing,
        )

    register_handler(
        BENCHMARK,
        measure,
        name="Benchmarking the computer running Sift",
        alone=True,
        exclusive=True,
    )
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.02, watchdog=False)
    await pool.start()
    try:
        bench = await ask_for_run(job_queue, requested_by="admin-1")
        assert bench is not None
        await _until(lambda: steps == [1, 2] and len(spawned) == 4)
        assert runner.state.measurement == a_measurement(), "the last result stays on screen"
        assert runner.progress is not None and len(runner.progress.levels) == 1
        assert ended == 2, "the second step's tools are running"
        await job_queue.cancel(bench)
        await _until(lambda: ended == 4 and not runner.state.running)
    finally:
        await pool.stop()

    left = [one for one in spawned if one.poll() is None]
    for one in left:
        one.kill()
    assert left == [], "every tool the run started has ended"
    assert steps == [1, 2] and len(spawned) == 4, "nothing more was measured"
    assert await runner.rates() == kept, "a canceled run keeps nothing"
    assert runner.state.measurement == a_measurement() and not runner.state.running
    assert runner.progress is None


#: Seconds each step took in a first benchmark on a share on a busy device, played 250 times faster.
SCALE = 1 / 250
TAKES = {1: 4.7, 2: 4.4, 4: 5.5, 8: 6.3, 12: 8.8, 16: 10.7}
CLIP, DECODE, READ, WALK, REST = 3.0, 1.0, 2.2, 4.0, 836.0
SPEEDS = {1: 15.7, 2: 18.6, 3: 20.0, 4: 22.3, 6: 22.5, 8: 22.9}
SHARE = selftest.StorageToMeasure(storage="\\\\nas\\media\\", label="Clips", remote=True, roots=())


class Quiet:
    """Nothing else running: a reading taken while other programs are busy is taken again, which
    is not what these tests are about."""

    def busy(self) -> list[str]:
        return []


def _run(first: FirstBenchmark) -> AutomaticRun:
    assert first.run is not None
    return first.run


async def _played(seconds: float) -> None:
    await asyncio.sleep(seconds * SCALE)


class Played:
    """A clock only the stand-in encodes move: encodes started together end together at the
    slowest one's time, with no real sleep for a timer's step to stretch."""

    def __init__(self) -> None:
        self.base = time.monotonic()
        self.gone = 0.0

    def now(self) -> float:
        return self.base + self.gone

    async def take(self, seconds: float) -> None:
        begun = self.gone
        await asyncio.sleep(0)
        self.gone = max(self.gone, begun + seconds * SCALE)


def _ladders_played(
    monkeypatch: pytest.MonkeyPatch,
    slower: float = 1.0,
    *,
    rest: bool = True,
    played: Played | None = None,
) -> None:
    async def clip(into: Path, _settings: object) -> Path:
        await (_played(CLIP * slower) if played is None else played.take(CLIP * slower))
        return into / "clip.mp4"

    async def encode(_source: Path, _into: Path, index: int, *_rest: object) -> bool:
        took = TAKES[min(at for at in TAKES if at > index)] * slower
        await (_played(took) if played is None else played.take(took))
        return True

    async def decode(*_args: object, repeats: int) -> selftest.Decode:
        await _played(DECODE * 2 * repeats * slower)
        return selftest.Decode(frames_per_second=1400.0, seek_seconds=0.03)

    def walk(_roots: object, **_kwargs: object) -> list[Path]:
        time.sleep(WALK * SCALE * slower)
        return [Path(f"clip-{index}.mp4") for index in range(selftest.SAMPLE_FILES)]

    async def read(_files: object, *, at_once: int, **_kwargs: object) -> selftest.StorageLevel:
        await _played(READ * slower)
        megabytes = int(SPEEDS[at_once] * 1_000_000)
        return selftest.StorageLevel(at_once=at_once, seconds=1.0, bytes_read=megabytes, seeks=600)

    async def the_rest(*_args: object) -> None:
        await _played(REST)

    monkeypatch.setattr(selftest, "build_clip", clip)
    monkeypatch.setattr(selftest, "_encode_once", encode)
    monkeypatch.setattr(selftest, "measure_decode", decode)
    monkeypatch.setattr(selftest, "sample_files", walk)
    monkeypatch.setattr(selftest, "_read_level", read)
    if rest:
        monkeypatch.setattr(runner_module.SelfTestRunner, "_measure_more", the_rest)
    monkeypatch.setattr(device_load.READER, "latest", Quiet())


def _scaled(monkeypatch: pytest.MonkeyPatch) -> list[budget_module.Budget]:
    """The run's fixed time and its grace, played as fast as the stages; the runs' clocks."""
    clocks: list[budget_module.Budget] = []

    def kept(*args: Any, **kwargs: Any) -> budget_module.Budget:
        clocks.append(budget_module.Budget(*args, **kwargs))
        return clocks[-1]

    monkeypatch.setattr(runner_module, "Budget", kept)
    monkeypatch.setattr(runner_module, "WHOLE_SECONDS", budget_module.WHOLE_SECONDS * SCALE)
    for module in (budget_module, runner_module, selftest):
        monkeypatch.setattr(module, "GRACE_SECONDS", budget_module.GRACE_SECONDS * SCALE)
    return clocks


def _every_stage_ends_inside(clock: budget_module.Budget) -> bool:
    """Each stage's own end, its grace included, is inside the run's fixed time."""
    assert clock.seconds == budget_module.WHOLE_SECONDS * SCALE and clock.stages
    return all(one.at + budget_module.GRACE_SECONDS <= clock.end() + 1e-6 for one in clock.stages)


@pytest.mark.usefixtures("first_folder_benchmarks")
async def test_a_first_folder_s_files_wait_for_the_whole_run_and_nothing_runs_after(
    temp_db: Database,
    job_queue: JobQueue,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole run, played faster, holds the folder no longer than its fixed time; the files
    come in right after, and no second run follows at a quiet moment."""
    _ladders_played(monkeypatch, rest=False)
    clocks = _scaled(monkeypatch)
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, machine=a_machine(24), on=(SHARE,))
    first = FirstBenchmark()
    hub = SettingsService(temp_db)
    released: list[JobState] = []

    async def storage(_root_id: str) -> selftest.StorageToMeasure:
        return SHARE

    async def measure(context: JobContext) -> None:
        async def nothing(_changed: set[str]) -> None:
            return None

        await run_benchmark(
            context,
            runner=runner,
            first=first,
            saves=hub,
            current=lambda: current_settings(hub),
            notify=nothing,
            storage_of=storage,
        )

    async def scan(_root_id: str, _by: str | None) -> None:
        (run,) = await job_queue.newest_of(BENCHMARK, limit=1)
        released.append(run.state)
        await job_queue.enqueue(WORK, {"scan": True})

    register_handler(
        BENCHMARK,
        measure,
        name="Benchmarking the computer running Sift",
        alone=True,
        exclusive=True,
    )
    register_handler(WORK, _done, name="Reading a stand-in folder")
    job_queue.listen_for_settled(BENCHMARK, ThenScan(queue=job_queue, first=first, scan=scan))
    quiet = WhenQuiet(
        runner=runner, queue=job_queue, first=first, kinds=lambda: [WORK], since_input=lambda: None
    )
    quiet.listen()

    async def one_folder() -> int:
        return 1

    pool = WorkerPool(job_queue, concurrency=4, poll_interval=0.02, watchdog=False)
    await pool.start()
    try:
        trigger = FirstFolder(
            runner=runner, queue=job_queue, roots=one_folder, first=first, storage=storage
        )
        assert await trigger("root-1", "admin-1", True)
        await _until(lambda: runner.state.running)
        whole = (await job_queue.newest_of(BENCHMARK, limit=1))[0]
        held = whole.note
        await _until(lambda: bool(released))
        assert released == [JobState.DONE], "the run itself was over when the files came in"
        (clock,) = clocks
        assert _every_stage_ends_inside(clock)
        assert held == f"{benchmark.MEASURING_FIRST} {benchmark.HELD}"
        ended = await job_queue.get(whole.id)
        assert ended is not None and ended.state is JobState.DONE
        assert not await runner.whole_to_come(), "nothing is left for later"
        await quiet.look()
        (newest,) = await job_queue.newest_of(BENCHMARK, limit=1)
        assert newest.id == whole.id, "no second run at a quiet moment"
        assert runner.state.measurement is not None and runner.state.measurement.levels
    finally:
        await pool.stop()


async def test_a_press_waits_for_one_look_not_for_the_full_run_sift_started(
    temp_db: Database, job_queue: JobQueue
) -> None:
    holds, first = Holds(), FirstBenchmark()
    pressed: list[bool] = []

    async def measure(context: JobContext) -> None:
        async def nothing(*_args: object, **_kwargs: object) -> None:
            return None

        async def none_current() -> dict[str, int]:
            return {}

        await run_benchmark(
            context,
            runner=cast(Any, holds),
            first=first,
            saves=cast(Any, nothing),
            current=none_current,
            notify=nothing,
            storage_of=nothing,
        )

    async def scan(_context: JobContext) -> None:
        pressed.append(holds.state.measurement is None)

    register_handler(
        BENCHMARK,
        measure,
        name="Benchmarking the computer running Sift",
        alone=True,
        exclusive=True,
    )
    register_handler(WORK, scan, name="Reading a stand-in folder")
    quiet = WhenQuiet(
        runner=cast(Any, holds), queue=job_queue, first=first, kinds=list, since_input=lambda: None
    )
    stop = asyncio.Event()
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.02, watchdog=False)
    await pool.start()
    looking = asyncio.create_task(quiet.keep_looking(stop, every=0.05))
    try:
        await asyncio.wait_for(holds.measuring.wait(), EVENTUALLY_SECONDS)
        await job_queue.enqueue(WORK, requested_by="admin-1")
        # Nothing lets the full run end before the last line, so the press did not wait for it.
        await _until(lambda: bool(pressed))
        assert pressed == [True]
        assert _run(first).said == f"{benchmark.ASKED_FOR} {benchmark.AGAIN}"
    finally:
        stop.set()
        holds.release.set()
        await looking
        await pool.stop()


#: Run A's GPU previews, each model and the combined run, each as one stage at its own length.
GPU, COMBINED = 112.0, 80.0
MODEL_STAGES = {"Faces": 203.0, "Smart Search": 240.0, "Watermarks": 8.0}


@pytest.mark.parametrize("slower", [1.0, 10.0], ids=["run A's times", "ten times as long"])
async def test_a_whole_run_keeps_its_clocked_stages_within_budget_however_long_they_take(
    job_queue: JobQueue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, slower: float
) -> None:
    """Every stage is on the one clock: however slow the device, the run ends inside its fixed
    time, each part with an answer, and what was cut short is said and only suggested. The
    encodes read a played clock: how wide a batch is worth is then the same on every machine."""
    played = Played()
    _ladders_played(monkeypatch, slower, rest=False, played=played)
    whole: list[float] = []
    clocks = _scaled(monkeypatch)

    async def deaf(seconds: float) -> None:
        """A stage that never looks at its deadline: the backstop ends it."""
        await _played(seconds * slower)
        whole.append(seconds * slower)

    measure_on_the_wall = selftest.measure

    async def measure_played(**kwargs: Any) -> Measurement:
        played.base, played.gone = time.monotonic(), 0.0
        return await measure_on_the_wall(**kwargs, clock=played.now)

    monkeypatch.setattr(selftest, "measure", measure_played)

    async def source(into: Path, _settings: object) -> Path:
        await _played(2.3 * slower)
        return into / "source.mp4"

    async def card(**_kwargs: object) -> measure_encoder.CardCurve:
        await deaf(GPU)
        return measure_encoder.CardCurve(encoder="h264_nvenc", decodes_on_card=True)

    async def model(one: Any, **_kwargs: object) -> measure_models.ModelCurve:
        await deaf(MODEL_STAGES[one.name])
        return measure_models.ModelCurve(one.name, one.family, one.device)

    async def together(*_args: object, **_kwargs: object) -> measure_together.Together:
        await deaf(COMBINED)
        return measure_together.Together()

    async def passes() -> list[Any]:
        return [
            SimpleNamespace(name=name, family="identify", device="cpu", share_key=None)
            for name in MODEL_STAGES
        ]

    monkeypatch.setattr(measure_encoder, "build_source", source)
    monkeypatch.setattr(measure_encoder, "measure_card", card)
    monkeypatch.setattr(measure_models, "measure_pass", model)
    store = await a_store(tmp_path)
    runner = a_runner(
        tmp_path,
        store,
        machine=a_machine(24),
        on=(SHARE,),
        preview=cast(Any, object()),
        passes=passes,
        together=together,
    )

    async def measure(context: JobContext) -> None:
        async def nothing(*_args: object, **_kwargs: object) -> None:
            return None

        async def none_current() -> dict[str, int]:
            return {}

        await run_benchmark(
            context,
            runner=runner,
            first=FirstBenchmark(),
            saves=cast(Any, nothing),
            current=none_current,
            notify=nothing,
            storage_of=nothing,
        )

    register_handler(
        BENCHMARK,
        measure,
        name="Benchmarking the computer running Sift",
        alone=True,
        exclusive=True,
    )
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=0.02, watchdog=False)
    await pool.start()
    try:
        bench = await ask_for_run(job_queue, requested_by="admin-1")
        assert bench is not None

        async def ended() -> bool:
            job = await job_queue.get(bench)
            return job is not None and job.state is JobState.DONE

        await until(ended, "the run ending")
    finally:
        await pool.stop()

    (clock,) = clocks
    assert _every_stage_ends_inside(clock)
    assert max(whole, default=0.0) <= budget_module.WHOLE_SECONDS, "a stage outlasted the run"
    measured = runner.state.measurement
    assert measured is not None and measured.chosen is not None, "the encodes end on an answer"
    assert measured.sure == (measured.why != OUT_OF_TIME), "and say how sure"
    assert played.gone > 0, "the encodes were read on the played clock"
    assert runner.card is not None, "the previews too"
    assert [one.name for one in runner.models] == list(MODEL_STAGES), "and every model"
    # Models deaf to their deadline (these never look at it) are ended at their part's end.
    cut = [note for note in runner.notes if note.startswith("To finish in time")]
    assert cut and runner.unsure, "what was cut short is said, and only suggested"
