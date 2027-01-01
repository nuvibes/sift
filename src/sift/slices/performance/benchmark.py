# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Final, Literal, NoReturn, Protocol

from sift.kernel import attention
from sift.kernel.access import Viewer
from sift.kernel.jobs import (
    MAX_PAGE_SIZE,
    WAITED_ON_PRIORITY,
    Job,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    job_name,
)
from sift.kernel.jobs.quiet_hours import AT_QUIET
from sift.kernel.jobs.tuning import JUST_CHANGED_PRIORITY
from sift.kernel.log import get_logger
from sift.kernel.settings_registry import get_registered
from sift.kernel.wiring import Part
from sift.kernel.workbench import DOER, Preview, Recorded, Worded
from sift.slices.performance.clip import others_busy
from sift.slices.performance.runner import SelfTestRunner
from sift.slices.performance.selftest import StorageToMeasure
from sift.slices.performance.selftest_advice import Recommendation

log = get_logger(__name__)

BENCHMARK: Final = "performance_benchmark"

BENCHMARK_NAME: Final = "Benchmarking the computer running Sift"

RECEIPTS: Final = "benchmark"


WHOLE: Final = "Benchmarking the computer running Sift to find the fastest settings."

RUNNING: Final = f"{WHOLE} The benchmark takes up to 10 minutes."

FIRST_PART: Final = "first_part"

FIRST: Final = (
    "Benchmarking the computer running Sift and your new folder's drive to find the"
    " fastest settings."
)
MEASURING_FIRST: Final = f"{FIRST} The benchmark takes up to 10 minutes."

SKIPPED: Final = (
    "Sift skipped the benchmark and is importing your folder with the default"
    " settings. You can run the benchmark in Settings > Performance."
)

QUIET: Final = "quiet"

AWAY_SECONDS: Final = 600.0

LOOK_SECONDS: Final = 5.0

FOLDER_ADDED: Final = "Sift stopped the benchmark to import your new folder."
ASKED_FOR: Final = "Sift stopped the benchmark to run the task you started."
IN_USE: Final = "Sift stopped the benchmark because someone is using the computer running Sift."
PLAYING: Final = "Sift stopped the benchmark because a video is playing."
AGAIN: Final = (
    "The benchmark runs again automatically when Sift doesn't have other tasks and"
    " nobody is using the computer running Sift."
)

STORAGE: Final = "storage"
WHOLE_RUN: Final = "whole"

PRESSED: Final = "pressed"

DRAIN_SECONDS: Final = 20.0

HELD: Final = "Sift added your folder. Its files appear after the benchmark finishes."

AGREED: Final = "The benchmark is done, and Sift is using the new settings."

KEPT_YOURS: Final = (
    "The benchmark is done. Sift kept the numbers you set yourself. See the results"
    " in Settings > Performance."
)

ON: Final = "on"

ONE_STORAGE: Final = "Measuring the speed of your new folder's drive."
MEASURING_STORAGE: Final = f"{ONE_STORAGE} This takes about a minute."

GONE: Final = (
    "You don't have a library folder on that drive anymore, so there was nothing to measure."
)

TUNE: Final = "tune"
TUNING_NEW: Final = "Measuring the new models on the GPU."
TUNED_NEW: Final = "Sift measured the new models on the GPU."

UNSURE: Final = (
    "The benchmark's results weren't clear, so Sift kept its current settings. It"
    " runs again automatically when the computer isn't busy."
)

ALREADY: Final = "Sift already benchmarked the computer running Sift."

MAY_NOT_COUNT: Final = (
    "Other apps are using the computer running Sift, so the benchmark may not be accurate."
)

TOO_BUSY: Final = "the computer running Sift was too busy to measure"

WENT_WRONG: Final = "something went wrong while it ran"

STOPPED: Final = "it was stopped"

STOOD: Final = (
    "The benchmark's results weren't accurate enough, so Sift kept the previous ones."
    " See them in Settings > Performance."
)


def length_said(seconds: float) -> str:
    if seconds < 60:
        return "under a minute"
    minutes = round(seconds / 60)
    return "about a minute" if minutes == 1 else f"about {minutes} minutes"


def running_said(*, last: float | None) -> str:
    if last is None:
        return RUNNING
    return f"{WHOLE} The last benchmark took {length_said(last)}."


def _begun_said(said: str) -> str:
    return f"{said} {MAY_NOT_COUNT}" if others_busy() else said


def storage_said(*, last: float | None) -> str:
    if last is None:
        return MEASURING_STORAGE
    return f"{ONE_STORAGE} The last measurement took {length_said(last)}."


def moved_sentence(changes: Sequence[Changed]) -> str:
    said = []
    for one in changes:
        setting = get_registered(one.key)
        unit = "%" if setting is not None and setting.unit == "%" else ""
        label = _in_a_sentence(one.label)
        said.append(f"{one.after}{unit} for {label} ({one.before}{unit} before)")
    return f"The benchmark finished. Automatic now uses {_listed(said)}."


def label_of(key: str) -> str:
    setting = get_registered(key)
    return key if setting is None else setting.label


def what_moved(before: Mapping[str, int], after: Mapping[str, int]) -> tuple[Changed, ...]:
    return tuple(
        Changed(key=key, label=label_of(key), before=before[key], after=number)
        for key, number in after.items()
        if key in before and before[key] != number
    )


def _in_a_sentence(label: str) -> str:
    return f"{label[:1].lower()}{label[1:]}"


def _listed(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def failed_sentence(why: str) -> str:
    return (
        f"Sift couldn't run the benchmark because {why}. You can run it in Settings > Performance."
    )


def value_said(value: int) -> str:
    return "automatic" if value == 0 else str(value)


def receipt_title(changes: Sequence[Changed]) -> str:
    parts = [
        f"{_in_a_sentence(one.label)} to {value_said(one.after)} ({value_said(one.before)} before)"
        for one in changes
    ]
    return f"Sift set {_listed(parts)} from the benchmark"


def tasks_said(count: int) -> str:
    return f"{count:,} {'task' if count == 1 else 'tasks'}"


State = Literal["waiting", "running", "set", "agreed", "already", "failed", "gave_way"]


@dataclass(frozen=True)
class Changed:
    key: str
    label: str
    before: int
    after: int


@dataclass(frozen=True)
class AutomaticRun:
    job_id: str
    state: State
    said: str
    changes: tuple[Changed, ...] = ()
    holds: bool = True

    @property
    def going(self) -> bool:
        return self.state in ("waiting", "running")


@dataclass
class FirstBenchmark:
    run: AutomaticRun | None = None

    def now(self, run: AutomaticRun) -> None:
        self.run = run


FIRST_BENCHMARK: Part[FirstBenchmark] = Part("first_benchmark")

WHEN_QUIET: Part[WhenQuiet] = Part("when_quiet")


class FirstFolder:
    def __init__(
        self,
        *,
        runner: SelfTestRunner,
        queue: JobQueue,
        roots: Callable[[], Awaitable[int]],
        first: FirstBenchmark,
        storage: Callable[[str], Awaitable[StorageToMeasure | None]],
        give_way: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._runner = runner
        self._queue = queue
        self._roots = roots
        self._first = first
        self._storage = storage
        self._give_way = give_way

    async def __call__(self, root_id: str, requested_by: str | None, scan: bool) -> bool:
        if requested_by is None:
            return False
        if self._give_way is not None:
            await self._give_way()
        if (await self._queue.unfinished_by_type()).get(BENCHMARK, 0) > 0:
            return False
        payload: dict[str, Any] = {"root_id": root_id, "scan": scan}
        said = MEASURING_FIRST
        rates = await self._runner.rates()
        if rates is None:
            if await self._roots() != 1:
                return False
        else:
            where = await self._storage(root_id)
            if where is None or where.storage in rates.storages:
                return False
            payload[STORAGE] = True
            said = storage_said(last=await self._runner.lasted(STORAGE))
        job_id = await self._queue.enqueue(
            BENCHMARK, payload, requested_by=requested_by, max_attempts=1
        )
        self._first.now(AutomaticRun(job_id=job_id, state="waiting", said=said))
        log.info(
            "performance.benchmark.queued_for_folder",
            job_id=job_id,
            root_id=root_id,
            storage_only=STORAGE in payload,
        )
        return True


def _pressed(job: Job, now: float) -> bool:
    if job.timing == AT_QUIET or (job.run_after is not None and job.run_after > now):
        return False
    waited_on = job.priority <= WAITED_ON_PRIORITY and job.priority != JUST_CHANGED_PRIORITY
    return job.requested_by is not None or waited_on


class WhenQuiet:
    def __init__(
        self,
        *,
        runner: SelfTestRunner,
        queue: JobQueue,
        first: FirstBenchmark,
        kinds: Callable[[], Iterable[str]],
        since_input: Callable[[], float | None] = attention.seconds_since_input,
        since_played: Callable[[], float | None] = lambda: None,
        storages: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._runner = runner
        self._queue = queue
        self._first = first
        self._kinds = kinds
        self._since_input = since_input
        self._since_played = since_played
        self._storages = storages
        self._heard: set[str] = {BENCHMARK}
        self._gave_way: set[str] = set()
        self._asking = asyncio.Lock()

    def listen(self) -> None:
        for kind in sorted(set(self._kinds()) - self._heard):
            self._heard.add(kind)
            self._queue.listen_for_settled(kind, self, once=True)

    async def __call__(self, _job_id: str) -> None:
        self.listen()
        await self.look()

    async def keep_looking(self, stop: asyncio.Event, *, every: float = LOOK_SECONDS) -> None:
        while not stop.is_set():
            try:
                self.listen()
                await self.look()
                if self._storages is not None:
                    await self._storages()
            except Exception:
                log.exception("performance.benchmark.look_failed")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=every)

    def _away(self, seconds: float) -> bool:
        since = self._since_input()
        return since is None or since >= seconds

    def _watched(self, seconds: float = AWAY_SECONDS) -> bool:
        since = self._since_played()
        return since is not None and since < seconds

    async def _live(self) -> Job | None:
        return next(
            (
                job
                for job in await self._queue.newest_of(BENCHMARK, limit=3)
                if job.payload.get(QUIET) and job.state in (JobState.QUEUED, JobState.RUNNING)
            ),
            None,
        )

    async def look(self) -> None:
        if not await self._runner.whole_due():
            return
        async with self._asking:
            live = await self._live()
            if live is not None:
                why = await self._stopped_by(live)
                if why is not None:
                    await self._stop(live.id, why)
                return
            if not self._away(AWAY_SECONDS) or self._watched():
                return
            if (await self._queue.list(state=JobState.RUNNING, limit=1)).total:
                return
            if any((await self._queue.due_by_type()).values()):
                return
            job_id = await self._queue.enqueue(
                BENCHMARK, {QUIET: True}, max_attempts=1, requested_by=None
            )
            said = running_said(last=await self._runner.lasted(WHOLE_RUN))
            self._first.now(AutomaticRun(job_id=job_id, state="waiting", said=said, holds=False))
            log.info("performance.benchmark.asked_when_quiet", job_id=job_id)

    async def _stopped_by(self, live: Job) -> str | None:
        if not self._away(attention.ATTENTION_SECONDS):
            return IN_USE
        if self._watched(attention.ATTENTION_SECONDS):
            return PLAYING
        queued = await self._queue.list(state=JobState.QUEUED, limit=50)
        now = time.time()
        if any(
            one.id > live.id and one.type != BENCHMARK and _pressed(one, now) for one in queued.jobs
        ):
            return ASKED_FOR
        return None

    async def give_way_to_folder(self) -> None:
        async with self._asking:
            live = await self._live()
            if live is not None:
                await self._stop(live.id, FOLDER_ADDED)

    async def _stop(self, job_id: str, why: str) -> None:
        self._gave_way.add(job_id)
        said = f"{why} {AGAIN}"
        self._first.now(AutomaticRun(job_id=job_id, state="gave_way", said=said, holds=False))
        await self._queue.cancel(job_id, why=said)
        log.info("performance.benchmark.gave_way", job_id=job_id, why=why)

    async def ended(self, job_id: str) -> None:
        job = await self._queue.get(job_id)
        if job is None or not job.payload.get(QUIET) or job_id in self._gave_way:
            return
        run = self._first.run
        failed = job.state is JobState.FAILED and run is not None and run.job_id == job_id
        if job.state is JobState.CANCELED or failed:
            await self._runner.hold_whole()


async def ask_for_tuning(
    queue: JobQueue, names: Sequence[str], *, requested_by: str | None
) -> str | None:
    if not names:
        return None
    job_id = await queue.enqueue(
        BENCHMARK, {TUNE: list(names)}, requested_by=requested_by, max_attempts=1
    )
    log.info("performance.benchmark.tuning_asked", job_id=job_id, names=list(names))
    return job_id


async def ask_for_run(queue: JobQueue, *, requested_by: str | None) -> str | None:
    for payload in await queue.live_payloads(BENCHMARK):
        if not {STORAGE, FIRST_PART, TUNE} & payload.keys():
            return None
    job_id = await queue.enqueue(
        BENCHMARK, {PRESSED: True}, requested_by=requested_by, max_attempts=1
    )
    log.info("performance.benchmark.asked", job_id=job_id, requested_by=requested_by)
    return job_id


@dataclass
class Drain:
    asked: list[str] = field(default_factory=list)
    paused: int = 0
    kept_running: list[str] = field(default_factory=list)
    waited: float = 0.0

    def holding(self) -> str:
        return f"Paused {tasks_said(self.paused)} until the benchmark is done."

    def said(self) -> list[str]:
        told: list[str] = []
        if self.paused:
            them = "it" if self.paused == 1 else "them"
            waited = (
                f", waited {round(self.waited)} s for the ones running to stop,"
                if self.asked
                else ""
            )
            told.append(
                f"Sift paused {tasks_said(self.paused)} while it measured{waited} and started "
                f"{them} again after."
            )
        if self.kept_running:
            told.append(
                f"{tasks_said(len(self.kept_running))} couldn't be paused and ran beside the "
                f"benchmark: {', '.join(sorted(set(self.kept_running)))}."
            )
        return told


async def drain(context: JobContext, *, wait: float = DRAIN_SECONDS) -> Drain:
    queue = context.queue
    drained = Drain(paused=await queue.pause_waiting_for_benchmark())
    running = await queue.list(state=JobState.RUNNING, limit=MAX_PAGE_SIZE)
    names: dict[str, str] = {}
    for job in running.jobs:
        if job.id != context.job.id and await queue.pause(job.id, for_benchmark=True):
            drained.asked.append(job.id)
            names[job.id] = job_name(job.type)
    started = time.monotonic()
    left = list(drained.asked)
    while left:
        states = {one: await queue.get(one) for one in left}
        left = [one for one, row in states.items() if row and row.state is JobState.RUNNING]
        if not left or time.monotonic() - started >= wait:
            break
        await asyncio.sleep(0.25)
    drained.waited = time.monotonic() - started
    drained.kept_running = [names[one] for one in left]
    for one in drained.asked:
        landed = await queue.get(one)
        if landed is not None and landed.state is JobState.PAUSED:
            drained.paused += 1
    log.info(
        "performance.benchmark.drained",
        job_id=context.job.id,
        asked=len(drained.asked),
        paused=drained.paused,
        kept_running=drained.kept_running,
        waited_seconds=round(drained.waited, 2),
    )
    return drained


async def undrain(queue: JobQueue, drained: Drain) -> None:
    for one in drained.asked:
        await queue.resume(one)
    await queue.resume_after_benchmark()


InForce = Callable[[], Awaitable[Mapping[str, int]]]


class _MeasuresOne(Protocol):
    async def run_one(
        self,
        context: JobContext,
        storage: str,
        *,
        in_force: InForce,
    ) -> None: ...

    def left_out(self) -> str | None: ...


async def run_benchmark(
    context: JobContext,
    *,
    runner: SelfTestRunner,
    first: FirstBenchmark,
    current: Callable[[], Awaitable[dict[str, int]]],
    in_force: InForce,
    storage_of: Callable[[str], Awaitable[StorageToMeasure | None]],
    storages: _MeasuresOne | None = None,
) -> None:
    job_id = context.job.id
    if context.payload.get(TUNE):
        await context.set_note(TUNING_NEW)
        names = [str(one) for one in context.payload.get(TUNE) or ()]
        told = await runner.tune_new(names)
        await context.set_progress(1.0)
        await context.set_note(" ".join([TUNED_NEW, *told]))
        return
    if context.payload.get(PRESSED):
        await _pressed_run(context, runner, current=current, in_force=in_force)
        return
    if context.payload.get(STORAGE):
        storage = await _storage_named(context, runner, storage_of)
        if storage is None or storages is None:
            first.now(AutomaticRun(job_id=job_id, state="already", said=GONE, holds=False))
            await context.set_note(GONE)
            return
        await storages.run_one(context, storage, in_force=in_force)
        return
    quiet = bool(context.payload.get(QUIET))
    done = not await runner.whole_to_come() if quiet else await runner.measured()
    if done and not runner.state.running:
        first.now(AutomaticRun(job_id=job_id, state="already", said=ALREADY, holds=not quiet))
        await context.set_note(ALREADY)
        return
    note = await _begin(context, runner, first, quiet)
    before = await in_force()
    try:
        drained = await _measure(context, runner, note)
    except Exception:
        log.exception("performance.benchmark.raised", job_id=job_id)
        _fail(first, job_id, WENT_WRONG)
    await context.raise_if_canceled()
    found = _found(first, job_id, runner, await current())
    changes = what_moved(before, await in_force())
    left_out = storages.left_out() if storages and context.payload.get("root_id") else None
    if not changes:
        measured = runner.state.measurement
        clear = runner.stood is None and (measured is None or measured.sure)
        ended = _nothing_moved(found) if clear else UNSURE
        ended = f"{ended} {left_out}" if left_out else ended
        first.now(AutomaticRun(job_id=job_id, state="agreed", said=ended, holds=not quiet))
        await context.set_note(" ".join([ended, *drained.said()]))
        return
    said = " ".join([moved_sentence(changes), *([left_out] if left_out else [])])
    first.now(AutomaticRun(job_id=job_id, state="set", said=said, changes=changes, holds=not quiet))
    await context.set_progress(1.0)
    await context.set_note(" ".join([said, *drained.said()]))
    log.info("performance.benchmark.moved", job_id=job_id, keys=sorted(one.key for one in changes))


def _nothing_moved(found: Sequence[Recommendation]) -> str:
    return KEPT_YOURS if any(one.differs for one in found) else AGREED


async def _begin(
    context: JobContext, runner: SelfTestRunner, first: FirstBenchmark, quiet: bool
) -> str:
    if not quiet and context.payload.get("root_id"):
        said = MEASURING_FIRST
    else:
        said = running_said(last=await runner.lasted(WHOLE_RUN))
    first.now(AutomaticRun(job_id=context.job.id, state="running", said=said, holds=not quiet))
    note = _begun_said(said if quiet else f"{said} {HELD}")
    await context.set_note(note)
    return note


async def _pressed_run(
    context: JobContext,
    runner: SelfTestRunner,
    *,
    current: Callable[[], Awaitable[dict[str, int]]],
    in_force: InForce,
) -> None:
    before = await in_force()
    said = _begun_said(running_said(last=await runner.lasted(WHOLE_RUN)))
    await context.set_note(said)
    drained = await _measure(context, runner, said)
    measurement = runner.state.measurement
    if measurement is None or measurement.failed is not None:
        why = WENT_WRONG if measurement is None else measurement.failed
        raise JobFailedPermanently(failed_sentence(why or WENT_WRONG))
    changes = what_moved(before, await in_force())
    if runner.stood is not None:
        ended = STOOD
    elif changes:
        ended = moved_sentence(changes)
    else:
        ended = _nothing_moved(runner.recommend(measurement, current=await current()))
    await context.set_progress(1.0)
    await context.set_note(" ".join([ended, *drained.said()]))


def _found(
    first: FirstBenchmark,
    job_id: str,
    runner: SelfTestRunner,
    current: dict[str, int],
) -> list[Recommendation]:
    measurement = runner.state.measurement
    if measurement is None:
        _fail(first, job_id, WENT_WRONG)
    if measurement.failed is not None:
        _fail(first, job_id, measurement.failed)
    if runner.stood is not None:
        return []
    found = runner.recommend(measurement, current=current)
    if not found and (measurement.why is None or measurement.sure):
        _fail(first, job_id, TOO_BUSY)
    return found


async def _measure(context: JobContext, runner: SelfTestRunner, note: str) -> Drain:
    began = time.monotonic()
    drained = await drain(context)
    if drained.paused:
        await context.set_note(f"{note} {drained.holding()}")
    try:
        await runner.run(since=began)
    finally:
        await undrain(context.queue, drained)
    runner.notes.extend(drained.said())
    measured = runner.state.measurement
    if measured and not measured.failed:
        await runner.keep_length(WHOLE_RUN, time.monotonic() - began)
    return drained


def _fail(first: FirstBenchmark, job_id: str, why: str) -> NoReturn:
    said = failed_sentence(why)
    first.now(AutomaticRun(job_id=job_id, state="failed", said=said))
    log.info("performance.benchmark.failed", job_id=job_id, why=why)
    raise JobFailedPermanently(said)


def storage_id(storage: str) -> str:
    return hashlib.sha256(storage.encode()).hexdigest()[:16]


async def _storage_named(
    context: JobContext,
    runner: SelfTestRunner,
    storage_of: Callable[[str], Awaitable[StorageToMeasure | None]],
) -> str | None:
    named = context.payload.get(ON)
    if named:
        on = await runner.storages()
        return next((one.storage for one in on if storage_id(one.storage) == named), None)
    where = await storage_of(str(context.payload.get("root_id")))
    return None if where is None else where.storage


class ThenScan:
    def __init__(
        self,
        *,
        queue: JobQueue,
        first: FirstBenchmark,
        scan: Callable[[str, str | None], Awaitable[None]],
        called_off: Callable[[], bool] = lambda: False,
    ) -> None:
        self._queue = queue
        self._first = first
        self._scan = scan
        self._called_off = called_off

    async def __call__(self, job_id: str) -> None:
        job = await self._queue.get(job_id)
        if job is None:
            return
        run = self._first.run
        root_id = job.payload.get("root_id")
        if run is not None and run.job_id == job_id and run.going:
            if job.state is JobState.CANCELED and root_id and not self._called_off():
                ended = AutomaticRun(job_id=job_id, state="gave_way", said=SKIPPED, holds=False)
            else:
                ended = AutomaticRun(job_id=job_id, state="failed", said=failed_sentence(STOPPED))
            self._first.now(ended)
        if self._called_off():
            return
        if job.payload.get("scan") and isinstance(root_id, str) and root_id:
            await self._scan(root_id, job.requested_by)
            log.info("performance.benchmark.scan_released", job_id=job_id, root_id=root_id)


class _Settings(Protocol):
    async def get_app(self, key: str) -> Any: ...
    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


def _changes(payload: str) -> list[dict[str, str]]:
    try:
        read = json.loads(payload)
    except (TypeError, ValueError):
        return []
    found = read.get("changes") if isinstance(read, dict) else None
    if not isinstance(found, list):
        return []
    return [
        one
        for one in found
        if isinstance(one, dict)
        and all(isinstance(one.get(part), str) for part in ("key", "before", "after"))
    ]


class BenchmarkReceipts:
    name = RECEIPTS
    reversible = True

    def __init__(self, settings: _Settings, notify: Callable[[set[str]], Awaitable[None]]) -> None:
        self._settings = settings
        self._notify = notify

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    def worded(self, recorded: Recorded) -> Worded | None:
        parts: list[str] = []
        for one in _changes(recorded.payload):
            setting = get_registered(one["key"])
            try:
                before, after = json.loads(one["before"]), json.loads(one["after"])
            except ValueError:
                return None
            if setting is None or not isinstance(before, int) or not isinstance(after, int):
                return None
            label = setting.label
            parts.append(
                f"{label[:1].lower()}{label[1:]} to {value_said(after)} "
                f"({value_said(before)} before)"
            )
        if not parts:
            return None
        listed = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
        return Worded(
            said=(DOER, f" set {listed} from the benchmark"),
            more=(recorded.detail,) if recorded.detail else (),
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        back: dict[str, Any] = {}
        for one in _changes(payload):
            now = json.dumps(await self._settings.get_app(one["key"]))
            if now == one["after"]:
                back[one["key"]] = json.loads(one["before"])
        if not back:
            return False
        await self._settings.apply(viewer, back)
        await self._notify(set(back))
        log.info("performance.benchmark.undone", receipt_id=receipt_id, keys=sorted(back))
        return True
