# SPDX-License-Identifier: AGPL-3.0-or-later
"""The benchmark job: every run of the self-test, and what an automatic one sets with an Undo.

Every run pauses the other work (`drain`). A first folder on a device never measured waits for the
full run, so its first import runs on what was measured; Skip lets it go on the defaults."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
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
from sift.kernel.vocabulary import VIA_BENCHMARK
from sift.kernel.wiring import Part
from sift.kernel.workbench import DOER, Preview, Recorded, Worded
from sift.slices.performance.clip import others_busy
from sift.slices.performance.runner import SelfTestRunner
from sift.slices.performance.selftest import StorageToMeasure
from sift.slices.performance.selftest_advice import Recommendation

log = get_logger(__name__)

#: The kind, as the queue knows it.
BENCHMARK: Final = "performance_benchmark"

#: What the queue calls it on Activity: the Performance screen's own heading for a run.
BENCHMARK_NAME: Final = "Benchmarking the computer running Sift"

#: The name its receipts are taken back under (`kernel.workbench.Reverser`).
RECEIPTS: Final = "benchmark"

# --- the words: the job's note on Activity and every admin window's toasts read them from here ----

#: What a whole run does.
WHOLE: Final = "Benchmarking the computer running Sift so Sift can make the best use of it."

#: Until a run here: a full run never past `budget.WHOLE_SECONDS`.
RUNNING: Final = f"{WHOLE} The benchmark takes up to 10 minutes."

#: The payload key of a quick first part an earlier version queued: run as a full run now.
FIRST_PART: Final = "first_part"

#: A first folder's run: the full benchmark, before any of its files is imported.
FIRST: Final = (
    "Benchmarking the computer running Sift and the storage your new folder is on, so Sift imports its files "
    "on the best settings for it."
)
MEASURING_FIRST: Final = f"{FIRST} The benchmark takes up to 10 minutes."

#: Said when a person skips that wait: the folder is imported on the usual settings.
SKIPPED: Final = (
    "Sift skipped the benchmark and is importing your folder with the usual settings. You can "
    "run the benchmark from Settings > Performance."
)

#: The payload key of that full run, which Sift asks for when nothing waits.
QUIET: Final = "quiet"

#: No input and no clip read this long: past a screen's usual sleep.
AWAY_SECONDS: Final = 600.0

#: How often Sift looks for that moment, and for a reason to stop the run it started.
LOOK_SECONDS: Final = 5.0

FOLDER_ADDED: Final = "Sift stopped the full benchmark to import the files in your new folder."
ASKED_FOR: Final = "Sift stopped the full benchmark so the task you asked for can run."
IN_USE: Final = "Sift stopped the full benchmark because the computer running Sift is in use."
PLAYING: Final = "Sift stopped the full benchmark because a video is playing in Sift."
AGAIN: Final = (
    "The benchmark runs again by itself once Sift has nothing else to do and nobody's using the "
    "computer running Sift."
)

#: The payload key of a run of only the storage its folder (`root_id`) is on, and its kind.
STORAGE: Final = "storage"
WHOLE_RUN: Final = "whole"

#: The payload key of a run that suggests and sets nothing.
PRESSED: Final = "pressed"

#: How long a run waits for the work it paused to stop before it measures anyway.
DRAIN_SECONDS: Final = 20.0

#: While it waits or runs, of the folder whose add queued it: none of it is read until it settles.
HELD: Final = "Your folder is added, and its files appear once the computer running Sift has been benchmarked."

#: Finished, and every value it would choose was already chosen.
AGREED: Final = "The benchmark found your settings already suit the computer running Sift."

#: The payload key of a run of one storage named by its `storage_id`, not by a folder
#: (`storage_watch`).
ON: Final = "on"

#: What a run of the storage a new folder is on does, and how long it takes: the drain's wait, the
#: walk, and readings that give up after `selftest.GIVE_UP_SECONDS` of anything else reading it.
ONE_STORAGE: Final = (
    "Measuring the storage your new folder is on to find the fastest way to read it."
)
MEASURING_STORAGE: Final = f"{ONE_STORAGE} Measuring takes about a minute."

#: A run of one storage that found no library folder on it any more.
GONE: Final = "No library folder is on that storage any more, so there was nothing to measure."

#: The short run after a press that downloads models: the passes it measures.
TUNE: Final = "tune"
TUNING_NEW: Final = "Measuring the new models on the GPU."
TUNED_NEW: Final = "Sift measured the new models on the GPU."

#: Finished where the readings could not tell what suits this device: nothing is moved.
UNSURE: Final = (
    "Sift couldn't tell for sure what suits the computer running Sift, so it kept your "
    "settings. Sift measures again by itself when the computer is quiet."
)

#: Finished on a device measured before it was claimed, by a pressed run.
ALREADY: Final = "The computer running Sift was benchmarked already, so there was nothing to run."

#: Said as a run starts while other programs are busy: most of its readings may be thrown away.
MAY_NOT_COUNT: Final = (
    "Other programs are using the computer running Sift, so the benchmark may not get enough "
    "usable readings."
)

#: Why a run found nothing to go on: no level finished in time.
TOO_BUSY: Final = "the computer running Sift was too busy to measure"

#: Why a run that raised did not finish.
WENT_WRONG: Final = "something went wrong while it ran"

#: Why a run taken off the queue before it ended did not finish.
STOPPED: Final = "it was stopped"

#: The end of a pressed run with too few usable readings, on a device with an earlier result.
STOOD: Final = (
    "The benchmark didn't get enough usable readings, so Sift kept the earlier result. "
    "See that result in Settings > Performance."
)

#: The end of a run that suggests.
SUGGESTED: Final = "The benchmark finished. See its suggestions in Settings > Performance."


def length_said(seconds: float) -> str:
    if seconds < 60:
        return "under a minute"
    minutes = round(seconds / 60)
    return "about a minute" if minutes == 1 else f"about {minutes} minutes"


def running_said(*, last: float | None) -> str:
    """The note while a run waits and runs, with how long the last whole run here took."""
    if last is None:
        return RUNNING
    return f"{WHOLE} The last benchmark here took {length_said(last)}."


def _begun_said(said: str) -> str:
    """What a run says as it starts, with a warning where other programs are busy already."""
    return f"{said} {MAY_NOT_COUNT}" if others_busy() else said


def storage_said(*, last: float | None) -> str:
    """The note while a run of one storage waits and runs, with how long the last one took."""
    if last is None:
        return MEASURING_STORAGE
    return f"{ONE_STORAGE} The last measurement here took {length_said(last)}."


def set_sentence(changes: Sequence[Recommendation]) -> str:
    """The end of a run that set something: one setting with its values, or each by name."""
    if len(changes) == 1:
        return f"{receipt_title(changes)}."
    return f"Sift set {_listed([_in_a_sentence(one.label) for one in changes])} from the benchmark."


def _in_a_sentence(label: str) -> str:
    return f"{label[:1].lower()}{label[1:]}"


def _listed(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def failed_sentence(why: str) -> str:
    """The end of a run that could not finish, with why, and where it can be run by hand."""
    return (
        f"Sift couldn't run the benchmark because {why}. You can run the benchmark from Settings "
        "> Performance."
    )


def value_said(value: int) -> str:
    """A number of things at the same time as the Performance screen says it: 0 is automatic."""
    return "automatic" if value == 0 else str(value)


def receipt_title(changes: Sequence[Recommendation]) -> str:
    """The History line: each setting, the value Sift set and the value it had."""
    parts = [
        f"{_in_a_sentence(one.label)} to {value_said(one.suggested)} "
        f"({value_said(one.current)} before)"
        for one in changes
    ]
    return f"Sift set {_listed(parts)} from the benchmark"


RECEIPT_DETAIL: Final = (
    "Sift ran the benchmark because the first library folder was added. Undo puts back "
    "the values each setting had before, unless the setting was changed since."
)

QUIET_RECEIPT_DETAIL: Final = (
    "Sift ran the full benchmark the first time nothing else was running. Undo puts "
    "back the values each setting had before, unless the setting was changed since."
)

STORAGE_RECEIPT_DETAIL: Final = (
    "Sift measured the storage a new library folder is on, with other work paused. Undo "
    "puts back the value the setting had before, unless the setting was changed since."
)


def tasks_said(count: int) -> str:
    return f"{count} {'task' if count == 1 else 'tasks'}"


# --- what the screens read -----------------------------------------------------------------------

State = Literal["waiting", "running", "set", "agreed", "already", "failed", "gave_way"]


@dataclass(frozen=True)
class Changed:
    """One setting the run set: its key, the words the screen calls it, and the two values."""

    key: str
    label: str
    before: int
    after: int


@dataclass(frozen=True)
class AutomaticRun:
    """The run Sift started by itself, as the toasts read it; held in this process only."""

    job_id: str
    state: State
    said: str
    changes: tuple[Changed, ...] = ()
    receipt_id: str | None = None
    holds: bool = True
    """Whether a folder's files wait for it; the full run Sift asks for when nothing waits holds none."""

    @property
    def going(self) -> bool:
        return self.state in ("waiting", "running")


@dataclass
class FirstBenchmark:
    """The one automatic run there may be, for the route the toasts read."""

    run: AutomaticRun | None = None

    def now(self, run: AutomaticRun) -> None:
        self.run = run


#: The automatic run, on the application: the trigger writes it, the job moves it, the route reads it.
FIRST_BENCHMARK: Part[FirstBenchmark] = Part("first_benchmark")

#: What asks for the full run, on the application, for the boot's loop (`WhenQuiet.keep_looking`).
WHEN_QUIET: Part[WhenQuiet] = Part("when_quiet")


# --- the trigger ---------------------------------------------------------------------------------


class FirstFolder:
    """A folder added: the whole run on a device never measured, before its first folder's files;
    on one measured before, a run of only the storage it is on where that has no number yet."""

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
        """Whether the benchmark was queued, so the folder's scan is this reaction's to queue."""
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
            # A device measured before: only a storage with no number yet is measured, by itself.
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
    """Work a person is waiting for now: their press, or the priority given to one."""
    if job.timing == AT_QUIET or (job.run_after is not None and job.run_after > now):
        return False
    waited_on = job.priority <= WAITED_ON_PRIORITY and job.priority != JUST_CHANGED_PRIORITY
    return job.requested_by is not None or waited_on


class WhenQuiet:
    """A full run where the kept result is short of one (`runner.again`: a quick first part an
    earlier version ran), asked for when Sift and the device are idle; it gives way."""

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
        #: The look for a storage with no number yet (`storage_watch.StorageWatch.look`), on the
        #: same clock.
        self._storages = storages
        self._heard: set[str] = {BENCHMARK}
        self._gave_way: set[str] = set()
        self._asking = asyncio.Lock()

    def listen(self) -> None:
        for kind in sorted(set(self._kinds()) - self._heard):
            self._heard.add(kind)
            self._queue.listen_for_settled(kind, self)

    async def __call__(self, _job_id: str) -> None:
        self.listen()
        await self.look()

    async def keep_looking(self, stop: asyncio.Event, *, every: float = LOOK_SECONDS) -> None:
        """On a clock too: after a restart or a quiet start no task ends to say it's quiet."""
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
        # No way to read input (no desktop): the queue alone decides.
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
        # One at a time, so the second look sees the run the first one asked for.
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
        """Stop the full run Sift asked for; it's asked again at the next quiet moment."""
        self._gave_way.add(job_id)
        said = f"{why} {AGAIN}"
        self._first.now(AutomaticRun(job_id=job_id, state="gave_way", said=said, holds=False))
        await self._queue.cancel(job_id, why=said)
        log.info("performance.benchmark.gave_way", job_id=job_id, why=why)

    async def ended(self, job_id: str) -> None:
        """Only a person's Cancel or a failure here keeps Sift from starting it again."""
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
    """Queue the short run that measures newly downloaded models on the GPU. Its id."""
    if not names:
        return None
    job_id = await queue.enqueue(
        BENCHMARK, {TUNE: list(names)}, requested_by=requested_by, max_attempts=1
    )
    log.info("performance.benchmark.tuning_asked", job_id=job_id, names=list(names))
    return job_id


async def ask_for_run(queue: JobQueue, *, requested_by: str | None) -> str | None:
    """Queue a whole run that suggests, unless a whole run is already coming. Its id, or None."""
    for payload in await queue.live_payloads(BENCHMARK):
        if not {STORAGE, FIRST_PART, TUNE} & payload.keys():
            return None
    job_id = await queue.enqueue(
        BENCHMARK, {PRESSED: True}, requested_by=requested_by, max_attempts=1
    )
    log.info("performance.benchmark.asked", job_id=job_id, requested_by=requested_by)
    return job_id


# --- the queue to itself -------------------------------------------------------------------------


@dataclass
class Drain:
    """What a run paused, waiting or running, how long it waited, and what kept running."""

    asked: list[str] = field(default_factory=list)
    paused: int = 0
    kept_running: list[str] = field(default_factory=list)
    waited: float = 0.0

    def holding(self) -> str:
        return f"Sift paused {tasks_said(self.paused)} until the benchmark is done."

    def said(self) -> list[str]:
        """The sentences for the screen and the job's note."""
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
    """Pause the waiting work the queue would hand out and every running job but this one, and wait
    up to `wait` seconds for those to stop; each is marked as the benchmark's pause."""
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
    """Start again what the run paused, or withdraw a pause that has not landed yet."""
    for one in drained.asked:
        await queue.resume(one)
    await queue.resume_after_benchmark()


# --- the run -------------------------------------------------------------------------------------


class _SavesAsSift(Protocol):
    async def apply_as_sift(
        self, updates: dict[str, Any], *, via: str, queue: str, title: str, detail: str
    ) -> str | None: ...


class _MeasuresOne(Protocol):
    async def run_one(
        self,
        context: JobContext,
        storage: str,
        *,
        saves: _SavesAsSift,
        current: Callable[[], Awaitable[dict[str, int]]],
        notify: Callable[[set[str]], Awaitable[None]],
    ) -> None: ...

    def left_out(self) -> str | None: ...


async def run_benchmark(
    context: JobContext,
    *,
    runner: SelfTestRunner,
    first: FirstBenchmark,
    saves: _SavesAsSift,
    current: Callable[[], Awaitable[dict[str, int]]],
    notify: Callable[[set[str]], Awaitable[None]],
    storage_of: Callable[[str], Awaitable[StorageToMeasure | None]],
    storages: _MeasuresOne | None = None,
) -> None:
    """Measure with the queue drained, then, for a run Sift started, set what was found through the
    one door and say so. A pressed run only suggests. A run of one storage is `storages`' to run
    (`storage_watch.StorageWatch.run_one`), which tries again where it could not measure."""
    job_id = context.job.id
    if context.payload.get(TUNE):
        await context.set_note(TUNING_NEW)
        names = [str(one) for one in context.payload.get(TUNE) or ()]
        told = await runner.tune_new(names)
        await context.set_progress(1.0)
        await context.set_note(" ".join([TUNED_NEW, *told]))
        return
    if context.payload.get(PRESSED):
        await _suggest_only(context, runner)
        return
    if context.payload.get(STORAGE):
        storage = await _storage_named(context, runner, storage_of)
        if storage is None or storages is None:
            first.now(AutomaticRun(job_id=job_id, state="already", said=GONE, holds=False))
            await context.set_note(GONE)
            return
        await storages.run_one(context, storage, saves=saves, current=current, notify=notify)
        return
    quiet = bool(context.payload.get(QUIET))
    done = not await runner.whole_to_come() if quiet else await runner.measured()
    if done and not runner.state.running:
        first.now(AutomaticRun(job_id=job_id, state="already", said=ALREADY, holds=not quiet))
        await context.set_note(ALREADY)
        return
    note = await _begin(context, runner, first, quiet)
    left = await runner.first_values() if quiet else {}
    try:
        drained = await _measure(context, runner, note)
    except Exception:
        log.exception("performance.benchmark.raised", job_id=job_id)
        _fail(first, job_id, WENT_WRONG)
    await context.raise_if_canceled()
    found = _found(first, job_id, runner, await current())
    # A full run after a short kept result moves only what that result left as it was; the rest
    # stays a suggestion.
    changes = [
        one
        for one in found
        if one.changes_anything
        and (not quiet or one.current == left.get(one.key, 0))
        and one.key not in runner.unsure
    ]
    # A first folder's storage that cannot be measured is said here, as nothing asks again.
    left_out = storages.left_out() if storages and context.payload.get("root_id") else None
    if not changes:
        measured = runner.state.measurement
        clear = runner.stood is None and (measured is None or measured.sure)
        ended = AGREED if clear else UNSURE
        ended = f"{ended} {left_out}" if left_out else ended
        first.now(AutomaticRun(job_id=job_id, state="agreed", said=ended, holds=not quiet))
        await context.set_note(" ".join([ended, *drained.said()]))
        return
    await _set(
        context, first, saves, notify, changes, quiet=quiet, drained=drained, left_out=left_out
    )


async def _set(
    context: JobContext,
    first: FirstBenchmark,
    saves: _SavesAsSift,
    notify: Callable[[set[str]], Awaitable[None]],
    changes: Sequence[Recommendation],
    *,
    quiet: bool,
    drained: Drain,
    left_out: str | None = None,
) -> None:
    """Set what was found through the one door, and say so on Activity and to the toasts."""
    job_id = context.job.id
    receipt = await saves.apply_as_sift(
        {one.key: one.suggested for one in changes},
        via=VIA_BENCHMARK,
        queue=RECEIPTS,
        title=receipt_title(changes),
        detail=QUIET_RECEIPT_DETAIL if quiet else RECEIPT_DETAIL,
    )
    await notify({one.key for one in changes})
    said = " ".join([set_sentence(changes), *([left_out] if left_out else [])])
    first.now(
        AutomaticRun(
            job_id=job_id,
            state="set",
            said=said,
            changes=tuple(
                Changed(key=one.key, label=one.label, before=one.current, after=one.suggested)
                for one in changes
            ),
            receipt_id=receipt,
            holds=not quiet,
        )
    )
    await context.set_progress(1.0)
    await context.set_note(" ".join([said, *drained.said()]))
    log.info("performance.benchmark.set", job_id=job_id, keys=sorted(one.key for one in changes))


async def _begin(
    context: JobContext, runner: SelfTestRunner, first: FirstBenchmark, quiet: bool
) -> str:
    """Say the run has begun, on Activity and to the toasts; the note it measures under."""
    if not quiet and context.payload.get("root_id"):
        said = MEASURING_FIRST
    else:
        said = running_said(last=await runner.lasted(WHOLE_RUN))
    first.now(AutomaticRun(job_id=context.job.id, state="running", said=said, holds=not quiet))
    note = _begun_said(said if quiet else f"{said} {HELD}")
    await context.set_note(note)
    return note


async def _suggest_only(context: JobContext, runner: SelfTestRunner) -> None:
    said = _begun_said(running_said(last=await runner.lasted(WHOLE_RUN)))
    await context.set_note(said)
    drained = await _measure(context, runner, said)
    measurement = runner.state.measurement
    if measurement is None or measurement.failed is not None:
        why = WENT_WRONG if measurement is None else measurement.failed
        raise JobFailedPermanently(failed_sentence(why or WENT_WRONG))
    await context.set_progress(1.0)
    await context.set_note(
        " ".join([SUGGESTED if runner.stood is None else STOOD, *drained.said()])
    )


def _found(
    first: FirstBenchmark,
    job_id: str,
    runner: SelfTestRunner,
    current: dict[str, int],
) -> list[Recommendation]:
    """What a finished automatic run recommends, failing the run where it found nothing. Nothing
    where the kept result stands: what is on screen isn't this run's to set."""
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
    """The whole run, with everything else paused."""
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
    """End the run as failed, with the sentence the toast and Activity both say. Raises."""
    said = failed_sentence(why)
    first.now(AutomaticRun(job_id=job_id, state="failed", said=said))
    log.info("performance.benchmark.failed", job_id=job_id, why=why)
    raise JobFailedPermanently(said)


def storage_id(storage: str) -> str:
    """A storage named in a payload (`ON`), which carries ids, never a path."""
    return hashlib.sha256(storage.encode()).hexdigest()[:16]


async def _storage_named(
    context: JobContext,
    runner: SelfTestRunner,
    storage_of: Callable[[str], Awaitable[StorageToMeasure | None]],
) -> str | None:
    """The storage a run of one storage measures: named (`storage_id`), or the one its folder is
    on. None where no library folder is on it any more."""
    named = context.payload.get(ON)
    if named:
        on = await runner.storages()
        return next((one.storage for one in on if storage_id(one.storage) == named), None)
    where = await storage_of(str(context.payload.get("root_id")))
    return None if where is None else where.storage


class ThenScan:
    """Once the benchmark has settled, the folder's own first scan: a settled listener, so a run
    canceled before it was claimed, or one that raised, still lets the folder be read."""

    def __init__(
        self,
        *,
        queue: JobQueue,
        first: FirstBenchmark,
        scan: Callable[[str, str | None], Awaitable[None]],
    ) -> None:
        self._queue = queue
        self._first = first
        self._scan = scan

    async def __call__(self, job_id: str) -> None:
        job = await self._queue.get(job_id)
        if job is None:
            return
        run = self._first.run
        root_id = job.payload.get("root_id")
        if run is not None and run.job_id == job_id and run.going:
            if job.state is JobState.CANCELED and root_id:
                # A person's Skip: the folder goes on to its import on the usual settings.
                ended = AutomaticRun(job_id=job_id, state="gave_way", said=SKIPPED, holds=False)
            else:
                ended = AutomaticRun(job_id=job_id, state="failed", said=failed_sentence(STOPPED))
            self._first.now(ended)
        if job.payload.get("scan") and isinstance(root_id, str) and root_id:
            await self._scan(root_id, job.requested_by)
            log.info("performance.benchmark.scan_released", job_id=job_id, root_id=root_id)


# --- Undo ------------------------------------------------------------------------------------------


class _Settings(Protocol):
    async def get_app(self, key: str) -> Any: ...
    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


def _changes(payload: str) -> list[dict[str, str]]:
    """The receipt's `changes`, each with its key and the two encoded values, or none."""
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
    """Undo on History: the person's own save (`SettingsService.apply`) of each value that still
    says what Sift set; one changed since is theirs."""

    name = RECEIPTS
    reversible = True

    def __init__(self, settings: _Settings, notify: Callable[[set[str]], Awaitable[None]]) -> None:
        self._settings = settings
        self._notify = notify

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """Nothing: a setting has no picture."""
        return ()

    def worded(self, recorded: Recorded) -> Worded | None:
        """The line, each setting by the name it has now with both values; None where no change
        recorded can be read, which keeps the stored title."""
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
        """Put back each value that is still what Sift set. True when anything went back."""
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
