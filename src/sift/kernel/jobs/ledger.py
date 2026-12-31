# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each pass over the library cost, written down so it can be read back and passed on.

A run is one family's work from the moment it has something to do until it has nothing left: not a
job (a scan of a library is thousands of them) and not a press, which the queue cannot see. It
keeps how long it took, the files of each kind and their bytes, each stage's worker time, the
machine and the settings: enough to say how long a library this size takes on a machine like this
one, and for the time left to start from this machine's own history.

The pool says how a job ended, the handler what file it was about, and the timing hook how long
each stage took, filed under the family of the job running it. The counts are written through
every minute, when the work runs out and at the end, so a crash costs at most a minute; a run
still open at the next start ended if its work had, and was interrupted if not.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import replace

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import time_left
from sift.kernel.jobs.failure_words import in_plain_words, kind_of
from sift.kernel.jobs.families import (
    FAMILY_LABELS,
    LONG_PASSES,
    PRODUCT_FAMILIES,
    Family,
    pass_of,
)
from sift.kernel.jobs.ledger_counts import FileCount, StageCount, Timed
from sift.kernel.jobs.ledger_estimates import Estimates
from sift.kernel.jobs.ledger_report import report_text as report_text
from sift.kernel.jobs.ledger_run import BESIDE, DUE, STEPPED, Minute
from sift.kernel.jobs.ledger_run import Run as Run
from sift.kernel.jobs.ledger_store import (
    _CLOSE_LEFT_OPEN,
    _FORGET_PRICES,
    _KEEP_PRICE,
    _LEFT_OPEN,
    _SAID,
    _SCORED,
    _UPSERT,
    _USER_STILL_THERE,
    BY_HAND,
    FLUSH_EVERY_SECONDS,
    INTERRUPTED,
    PRESSES_GOING,
    STEPPED_SPANS_KEPT,
    _prices_from_runs,
)
from sift.kernel.jobs.ledger_store import BUILD_STAGE_PREFIX as BUILD_STAGE_PREFIX
from sift.kernel.jobs.ledger_store import PACE_OVER_ITEMS as PACE_OVER_ITEMS
from sift.kernel.jobs.pacing import FEWEST_ITEMS as FEWEST_ITEMS
from sift.kernel.jobs.pacing import STRETCH_ITEMS as STRETCH_ITEMS
from sift.kernel.jobs.pacing import Estimate as Estimate
from sift.kernel.jobs.pacing import KindPrices as KindPrices
from sift.kernel.jobs.pacing import Pace as Pace
from sift.kernel.jobs.pacing import (
    _mean,
    _price_row,
    _quantile,
    _stretches,
)
from sift.kernel.jobs.pacing import priced as priced
from sift.kernel.jobs.queue_rows import Job
from sift.kernel.jobs.registry import registered_alone
from sift.kernel.jobs.rollup import RunOpens
from sift.kernel.jobs.rows_said import RowsSaid
from sift.kernel.jobs.run_records import LAST_RUN_FOR_PRODUCTS as LAST_RUN_FOR_PRODUCTS
from sift.kernel.jobs.run_records import RunReads, run_record
from sift.kernel.jobs.run_records import RunRecord as RunRecord
from sift.kernel.jobs.schedules import get_schedule
from sift.kernel.jobs.time_left import (
    ANY_KIND,
    PRICED_OVER,
    Key,
    Said,
    Throughput,
    score,
)
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import Subject

log = get_logger(__name__)


#: Stages that are not the work: every database statement is timed, and every request.
_NOT_A_STAGE = ("db.", "http.", "job")

#: A long pass's run is its batch: it ends only after this long with nothing due, and a pass after
#: the read not while the read has work due.
RUN_GAP_SECONDS = time_left.BATCH_GAP_SECONDS

#: The family of the job the current task is running, for the timing hook's stages. Set by the
#: worker pool around the handler and read by `Ledger.stage`. None outside a job.
CURRENT_FAMILY: ContextVar[Family | None] = ContextVar("sift_job_family", default=None)


def _handed_on(run: Run) -> bool:
    """Whether a run finished its work and touched no file, as one whose page waits for the
    benchmark: the run that makes the files has the line. A scan that read nothing new has its own."""
    if run.family is Family.SCAN or run.stopped or run.jobs_failed:
        return False
    return run.jobs_done > 0 and run.files_total == 0


class Ledger(RunReads, RowsSaid, Estimates):
    """The runs of every family: the ones going on now, and the record of the ones that finished.

    `machine`, `profile` and `version` describe this process and do not change while it runs;
    `settings` is read from the caller on each tick, because a person can change them mid-run and
    the row should say what was in force at the end.
    """

    def __init__(
        self,
        database: Database,
        *,
        machine: str = "",
        profile: str = "",
        version: str = "",
        families_of: Mapping[str, Family] | None = None,
        accelerator: Callable[[], str] | None = None,
        products_of: Mapping[str, Iterable[str]] | None = None,
    ) -> None:
        self._db = database
        # Which products each job type makes where its payload does not say (`face_scan` makes
        # `faces`); this module knows only their keys. See `started`.
        self._products_of: dict[str, tuple[str, ...]] = {
            job_type: tuple(keys) for job_type, keys in (products_of or {}).items()
        }
        # Which task each product belongs to (`learn_tasks`), naming a run's line in History;
        # until then every run is named by its family.
        self._task_of: dict[str, str] = {}
        # One word when a row is written, so this module knows nothing of encoders; None writes
        # an empty string, which is not the same claim as "off".
        self._accelerator = accelerator
        self._machine = machine
        self._profile = profile
        self._version = version
        self._families: dict[str, Family] = dict(families_of or {})
        self._open: dict[Family, Run] = {}
        #: Runs that are over and not yet written: no task is counted on one, and a write that
        #: fails leaves its run here for the next pass.
        self._ended: list[Run] = []
        #: One pass over the open runs at a time (`settle`), so each is closed once.
        self._settling = asyncio.Lock()
        #: What each row said in its last `ledger.row` line, and when (`time.monotonic`).
        self._rows: dict[Family, tuple[tuple[object, ...], float]] = {}
        #: How often each run opened each file, said in its `ledger.run_finished`.
        self._opens = RunOpens()
        self._settings: dict[str, object] = {}
        # The newest seconds a worker spent on one item, by type and kind and by type over kinds.
        self._priced: dict[Key, deque[Timed]] = {}
        # The same of the items finished with no read going beside them, across runs: what a
        # pass's items cost once the read ends. `_reading` is whether one was, at the last tick.
        self._priced_alone: dict[Key, deque[Timed]] = {}
        #: How the items priced under each key were made (`time_left.made_with`).
        self._made: dict[Key, frozenset[str]] = {}
        self._reading = False
        self._tasks = time_left.TaskPace()
        # When the numbers that decide the pace last moved, so an older pace is not quoted. None
        # (nothing seen to change in this process) leaves the whole kept history eligible.
        self._settings_changed_at: int | None = None
        # Whether the last tick was stepped back, when it was, and this process's stepped stretches
        # as [start, end] in wall seconds, end None while one is open.
        self._stepped = False
        self._ticked: float | None = None
        self._spans: deque[list[int | None]] = deque(maxlen=STEPPED_SPANS_KEPT)
        # Each family's finished items by minute with its seconds of work due, across its runs.
        self._throughput: dict[Family, Throughput] = {}
        # Each idle long pass: when its gap began counting, and when it last had work (wall).
        self._idle_since: dict[Family, tuple[float, int]] = {}
        self.first_prices: Callable[[], Awaitable[Mapping[str, float]]] | None = None

    # --- what the pool tells it ------------------------------------------------------------

    def family_of(self, job_type: str) -> Family:
        return self._families.get(job_type, Family.OTHER)

    def nothing_left_since(self, family: Family) -> int | None:
        """When an open run's work ran out (wall seconds), while it waits out its gap to close;
        None while it has work, or while the read may still hand it more."""
        run = self._open.get(family)
        if run is None or family not in self._idle_since:
            return None
        if family is not Family.SCAN and self._reading and not run.pressed:
            return None
        return self._idle_since[family][1]

    def learn_families(self, families: Mapping[str, Family]) -> None:
        """Take the registry's answer, once every handler has registered."""
        self._families = dict(families)

    def learn_tasks(self, products_of_task: Mapping[str, Iterable[str]]) -> None:
        """Which products each task is (the composition root's one declaration, the same one the
        tasks' Run now builds from), so a run's line can name the task it was for."""
        self._task_of = {
            product: task_id for task_id, keys in products_of_task.items() for product in keys
        }

    def run_name(self, run: Run) -> str:
        """What a run is called in its History line: the task whose products it was made for (a
        press's, where it served several), or that task's one pass it was for, else its family: a
        run of music or of fingerprints alone is not "Generate"."""
        return self._name(run.family, run.made_for, run.pressed_for)

    def _name(self, family: Family, made_for: Iterable[str], pressed_for: Iterable[str]) -> str:
        tasks = {self._task_of[one] for one in made_for if one in self._task_of}
        if len(tasks) > 1:
            tasks = {self._task_of[one] for one in pressed_for if one in self._task_of}
        declared = get_schedule(next(iter(tasks))) if len(tasks) == 1 else None
        if declared is None:
            return FAMILY_LABELS[family]
        # Generate's press makes fingerprints too, which Activity draws as a pass of their own.
        if len(self._passes_of(one for one, its in self._task_of.items() if its in tasks)) > 1:
            passes = self._passes_of(made_for)
            if len(passes) > 1:
                passes = self._passes_of(pressed_for)
            if len(passes) == 1:
                return FAMILY_LABELS[passes.pop()]
        return declared.title

    @staticmethod
    def _passes_of(products: Iterable[str]) -> set[Family]:
        return {PRODUCT_FAMILIES[one] for one in products if one in PRODUCT_FAMILIES}

    def started(
        self,
        job_type: str,
        *,
        requested_by: str | None = None,
        products: Iterable[str] | None = None,
        press: str | None = None,
    ) -> Run:
        """A job of this type has begun. Opens its pass's run if none is going.

        A `press` for named products (its top task's id) is a run of its own: what the pass had done
        for files as they came in ends first, and the press's ends with its last task (`_settle`).

        The run takes the FIRST `requested_by` it sees, not only its opening job's: a press can land
        while the family drains for an arriving file, and the run is then that press's. A job
        outside the five long passes runs under `OTHER`, out of every pass's pace.
        """
        family = pass_of(self.family_of(job_type), products)
        run = self._open.get(family)
        if run is not None and press is not None and not run.pressed and run.jobs_done:
            self._end(family, int(time.time()))
            run = None
        if run is None:
            run = Run(
                id=new_id(),
                family=family,
                started_at=int(time.time()),
                machine=self._machine,
                profile=self._profile,
                version=self._version,
                settings=dict(self._settings),
            )
            self._open[family] = run
            log.info("ledger.run_started", family=family.value, run_id=run.id)
        if run.requested_by is None and requested_by is not None:
            run.requested_by = requested_by
        if press is not None:
            run.presses.add(press)
            run.pressed = True
        # WHAT THE JOB WAS FOR: the products its payload names (a Build task, handed `products` by
        # the pool), else the product this type is the maker of. A Generate run of the music
        # product is Music's run; an Identify run of faces alone is not Watermarks'.
        made = tuple(products) if products is not None else self._products_of.get(job_type, ())
        run.made_for.update(made)
        run.spanned(made)
        if requested_by is not None:
            run.pressed_for.update(made)
        return run

    def began(self, job: Job, products: Iterable[str] | None) -> Run:
        """`started` for a task of the queue. A press names itself on its top, and on the files of
        a press over some files."""
        press = job.parent_id or job.id if products and job.requested_by else None
        return self.started(job.type, requested_by=job.requested_by, products=products, press=press)

    def _end(self, family: Family, now: int) -> None:
        """The pass's open run is over, as of its last work; `_write_ended` writes it."""
        run = self._open.pop(family)
        run.finished_at = self._idle_since.pop(family, (0.0, now))[1]
        self._ended.append(run)

    def opened(self, job: Job, asset_id: str | None, opens: int, path: str | None) -> None:
        """A job opened its file `opens` times, tallied to its pass's open run."""
        run = self._open.get(pass_of(self.family_of(job.type), job.payload.get("products")))
        if run is not None:
            self._opens.add(run.id, asset_id, job.type, opens, path)

    def finished(
        self,
        job_type: str,
        *,
        duration_ms: float,
        ok: bool,
        media_type: str | None = None,
        size_bytes: int | None = None,
        units: int = 1,
        arrived: int = 0,
        failed_with: str | None = None,
        gone: bool = False,
        asset_id: str | None = None,
        noted: str | None = None,
        made: frozenset[str] = frozenset(),
        products: Iterable[str] | None = None,
        frames: float = 1,
    ) -> None:
        """A job ended, about a file of the kind the handler said, or unknown.

        `arrived`: of those files, the ones new to the library (`JobContext.arrived`), never more
        than it finished, so a run's new files are a part of its files. `failed_with`: the error of a
        job not tried again, about `asset_id` where it was about one file; `gone`, that its file is not
        there any more; `noted`, a done job's note naming a failure kind. `units`: files the
        job FINISHED (`JobContext.units_done`), as a walk's files each get a probe of their own.
        `products`: what its payload names, as `started` takes them. `frames`: how many it read
        of each file (`frames_read`), which is what an item is priced by.
        """
        run = self.started(job_type, products=products)
        if ok:
            run.jobs_done += 1
        else:
            run.jobs_failed += 1
            run.gone += gone
        run.worker_ms += duration_ms
        run.arrived += min(max(0, arrived), max(0, units))
        said = in_plain_words(failed_with) if failed_with is not None else None
        if said is not None:
            run.failures.add(asset_id, said)
        if said is None and ok and noted and kind_of(noted) is not None:
            said = noted
        if said is not None:
            run.ended_with[said] = run.ended_with.get(said, 0) + 1
        run.finished_file(asset_id, units, new=arrived > 0)
        kind = media_type or "unknown"
        counted = run.files.setdefault(kind, FileCount())
        counted.n += max(0, units)
        counted.frames += max(0, units) * frames
        counted.bytes += size_bytes or 0
        # A job that finished no file (a walk) is no file's cost: its hours over one file priced a kind.
        counted.ms += duration_ms if units > 0 else 0.0
        run.last_done = time.monotonic()
        left_the_queue = units > 0 and (ok or failed_with is not None)
        priced = not time_left.met_a_load(made, time.monotonic() - duration_ms / 1000)
        seconds = duration_ms / 1000 if left_the_queue else None
        task = time_left.task_of(job_type, products, media_type or "")
        self._time_task(task, seconds, made, priced=priced, frames=frames)
        if ok and units > 0:
            self._minute(run)[1][(job_type, kind)] += round(units * frames)
            run.worked(time.monotonic(), duration_ms / 1000)
            ended, took = time.monotonic(), duration_ms / 1000
            throughput = self.throughput(run.family)
            of = media_type or ANY_KIND
            single = job_type in registered_alone()
            throughput.done(
                ended, units, size_bytes or 0, took, 1.0, of, frames, one_at_a_time=single
            )
            alone = run.family is not Family.SCAN and not self._reading
            timed = Timed(duration_ms / 1000, units * frames, units)
            self._price((job_type, kind), timed, made, alone, priced)

    def _price(
        self,
        item: Key,
        timed: Timed,
        made: frozenset[str],
        alone: bool,
        priced: bool,
    ) -> None:
        """Note what a job's items cost, by their kind and over every kind; not where it is no
        price."""
        for key in (item, (item[0], ANY_KIND)):
            if made:
                was = self._made.get(key, frozenset())
                # Made another way than the items priced so far (another device or group
                # size): those prices no longer say what the next item costs.
                if time_left.made_another_way(was, made):
                    self._priced.pop(key, None)
                    self._priced_alone.pop(key, None)
                self._made[key] = time_left.made_so_far(was, made)
            if not priced:
                continue
            for kept in (self._priced, self._priced_alone) if alone else (self._priced,):
                kept.setdefault(key, deque(maxlen=PRICED_OVER)).append(timed)

    def _time_task(
        self,
        task: time_left.Task,
        seconds: float | None,
        made: frozenset[str],
        *,
        priced: bool = True,
        frames: float = 1,
    ) -> None:
        """Time a task that left the queue, a failed one too: it is a task less either way. One
        that goes back in it (no `seconds`) is not."""
        if seconds is None:
            return
        was = self._made.get((task[0], ANY_KIND), frozenset())
        if time_left.made_another_way(was, made):
            self._tasks.forget(task[0])
        self._tasks.done(task, time.monotonic(), seconds, priced=priced, frames=frames)

    @staticmethod
    def _minute(run: Run) -> Minute:
        """The run's bucket for this minute of its life."""
        index = int((time.monotonic() - run.began) // 60)
        if not run.minutes or run.minutes[-1][0] != index:
            run.minutes.append((index, Counter(), [0.0, 0.0, 0.0, 0.0]))
        return run.minutes[-1]

    def stage(self, stage: str, milliseconds: float) -> None:
        """A stage of some job's work took this long. The timing hook's sink.

        `OTHER` is not skipped here: it has a run of its own, and a stage is named, so two
        unfamilied job types' stages land under two different keys rather than being added together.
        A family with no run open is still skipped, which is the case a stage timed outside any job
        falls into.
        """
        if stage.startswith(_NOT_A_STAGE):
            return
        family = CURRENT_FAMILY.get()
        if family is None:
            return
        run = self._open.get(family)
        if run is None:
            return
        counted = run.stages.setdefault(stage, StageCount())
        counted.n += 1
        counted.ms += milliseconds
        # A Build task times each product it makes as a stage named for it, and that is the
        # record the Build sheet prices the next run from, filed under the product's own name
        # so a reader of the report does not have to know the stage's spelling.
        if stage.startswith(BUILD_STAGE_PREFIX):
            self.built(stage[len(BUILD_STAGE_PREFIX) :], milliseconds)

    def built(self, product: str, milliseconds: float, *, files: int = 1) -> None:
        """A Build task made one product for a file, and it took this long.

        Filed against the run of the family the calling job belongs to, the way a stage is; what
        the Build sheet reads back as the time per file for that product on this machine.
        """
        family = CURRENT_FAMILY.get()
        if family is None:
            return
        run = self._open.get(family)
        if run is None:
            return
        counted = run.products.setdefault(product, StageCount())
        counted.n += max(0, files)
        counted.ms += milliseconds

    def stopped_by_hand(
        self, job_types: Iterable[str] | None = None, products: Iterable[str] = ()
    ) -> None:
        """Somebody stopped work. The open runs it belonged to end as stopped when they next settle.

        With no types every open run with work to stop is: one that has made everything and only
        waits out its gap to close finished, and stays so. With types only their passes', by the
        `products` the stopped work named, so one cancelled pass is not a Generate run beside it,
        and its short run stays out of the next price.
        """
        named = tuple(products)
        families = (
            None
            if job_types is None
            else {pass_of(self.family_of(one), named) for one in job_types}
        )
        for family, run in self._open.items():
            stops = (
                self.nothing_left_since(family) is None if families is None else family in families
            )
            run.stopped = run.stopped or stops

    # --- the timer ------------------------------------------------------------------------

    async def settle(
        self,
        unfinished: Mapping[str, int],
        *,
        settings: Mapping[str, object],
        stepped_back: bool = False,
        passes: Mapping[str, Collection[Family]] | None = None,
    ) -> None:
        """Close the runs whose family has nothing left, and write the rest through.

        Called on the pool's own timer with the queue's per-type unfinished counts, which the pool
        has already read for the machine budget: one read, two readers. `stepped_back` is whether
        the work runs on a share now; `passes`, whose the due tasks of a type that names its
        products are (`JobQueue.passes_due`). A second caller waits: what it finds closed is written.
        """
        async with self._settling:
            await self._settle(self._busy_among(unfinished, passes), settings, stepped_back)

    def _busy_among(
        self,
        unfinished: Mapping[str, int],
        passes: Mapping[str, Collection[Family]] | None,
    ) -> set[Family]:
        """The passes with work due: a type's own, or those its tasks name products of."""
        busy: set[Family] = set()
        for job_type, count in unfinished.items():
            if count > 0:
                busy.update((passes or {}).get(job_type) or (self.family_of(job_type),))
        return busy

    async def _presses_over(self) -> None:
        """Forget the presses with nothing left, so their runs can end (`_press_ended`)."""
        asked = sorted({one for run in self._open.values() for one in run.presses})
        if asked:
            rows = await self._db.fetch_all(PRESSES_GOING, (json.dumps(asked),))
            over = set(asked) - {str(row["root_id"]) for row in rows}
            for run in self._open.values():
                run.presses -= over

    async def _settle(
        self, busy: set[Family], settings: Mapping[str, object], stepped_back: bool
    ) -> None:
        """One pass, under `_settling`."""
        # Taken before the first wait: the counts say nothing of a run opened after them.
        going = list(self._open.items())
        now = int(time.time())
        ticked = self._ticked
        self._count_stepped(now, stepped_back)
        # A settings change invalidates the pace, so the moment is noted here: this is the one
        # place the live settings arrive, on the pool's own timer. Not on the first tick, which is
        # this process learning what the settings are rather than somebody changing them.
        changed = not self._settings or dict(settings) != self._settings
        if self._settings and changed:
            self._settings_changed_at = now
            self._priced.clear()
            self._priced_alone.clear()
            self._made.clear()
            self._tasks.forget()
            for one in self._throughput.values():
                one.clear()
            log.info("ledger.settings_changed", at=now)
        self._settings = dict(settings)
        # This process's first tick and a settings change move every price; a run's close, its own.
        for family in LONG_PASSES if changed else ():
            await self._keep_prices(family)
        self._reading = Family.SCAN in busy
        mono = time.monotonic()
        for family in busy:
            self._idle_since.pop(family, None)
            if ticked is not None:
                beside = any(one is not family for one in busy if one in LONG_PASSES)
                self._busy(family, mono, mono - ticked, beside)
        await self._write_ended(now)
        await self._presses_over()
        for family, run in going:
            run.settings = dict(settings)
            await run.done.ask(self._db.fetch_all)
            if self._open.get(family) is run:  # No press ended it meanwhile.
                await self._settle_run(run, busy, mono, now)

    async def _settle_run(self, run: Run, busy: set[Family], mono: float, now: int) -> None:
        """Write one open run through, or end it where its work is done."""
        family = run.family
        was_idle = family in self._idle_since
        # Of a press that is over the pass may go on with files as they come in: nobody pressed those.
        press_over = run.pressed and not run.presses and bool(busy & {family, Family.SCAN})
        goes_on = family in busy or (
            not run.stopped and self._batch_goes_on(family, busy, mono, now)
        )
        if goes_on and not press_over:
            # Idle, it is written as of its last work, when a stop would have to end it.
            idle = self._idle_since.get(family)
            ran_out = idle is not None and not was_idle
            if ran_out or time.monotonic() - run.last_flushed >= FLUSH_EVERY_SECONDS:
                await self._write(run, now if idle is None else idle[1])
            return
        self._end(family, now)
        await self._write_ended(now)

    async def _write_ended(self, now: int) -> None:
        """Write each run that is over. It left the open runs first, so a task that finishes during
        the write opens the family's next run and is counted there."""
        while self._ended:
            run = self._ended[0]
            await self._finish(run, now)
            del self._ended[0]
            log.info(
                "ledger.run_finished",
                family=run.family.value,
                run_id=run.id,
                seconds=run.seconds,
                jobs_done=run.jobs_done,
                jobs_failed=run.jobs_failed,
                files=run.files_total,
                gone=run.gone,
                stopped=run.stopped,
                # The score of its `ledger.said` lines, to be checked against them.
                **(run.scored or {}),
                **self._opens.said(run.id),
            )
            # A pass over the library just ended, so the planner's counts are furthest from the
            # truth; every pass drains through here, and `OTHER` moves no table's counts.
            if run.family in LONG_PASSES:
                await self._db.refresh_statistics(reason=f"pass:{run.family.value}")
                await self._keep_prices(run.family)

    def _busy(self, family: Family, mono: float, seconds: float, beside: bool) -> None:
        """The family had work due for these seconds: its rate's, and its open run's minute's,
        `beside` another pass's. Its minutes with nothing due (a pass waiting for the read) price
        nothing."""
        self.throughput(family).busy(mono, seconds)
        run = self._open.get(family)
        if run is not None:
            minute = self._minute(run)[2]
            counted = max(0.0, min(seconds, time_left.TICK_AT_MOST))
            minute[DUE] += counted
            minute[BESIDE] += counted if beside else 0.0

    def _batch_goes_on(self, family: Family, busy: set[Family], mono: float, now: int) -> bool:
        """Whether an idle long pass's run is still its batch: within the gap, or fed by the read."""
        if family not in LONG_PASSES:
            return False
        gap_from, last_work = self._idle_since.setdefault(family, (mono, now))
        if family is not Family.SCAN and Family.SCAN in busy:
            # The gap counts from the read's end; the run still ends when it last had work.
            self._idle_since[family] = (mono, last_work)
            return True
        return mono - gap_from < RUN_GAP_SECONDS

    def _count_stepped(self, now: int, stepped: bool) -> None:
        """Add the stretch since the last tick to each open run, if it was stepped back."""
        ticked, self._ticked = self._ticked, time.monotonic()
        if self._stepped and ticked is not None:
            for run in self._open.values():
                gone = self._ticked - max(ticked, run.began)
                run.stepped_seconds += gone
                self._minute(run)[2][STEPPED] += gone
        if stepped and not self._stepped:
            self._spans.append([now, None])
        elif self._stepped and not stepped and self._spans:
            self._spans[-1][1] = now
        self._stepped = stepped

    async def _finish(self, run: Run, now: int) -> None:
        """Write a run's last row and, for a long pass, the `ran` event, in ONE transaction.

        Only the five long passes get an event (`OTHER` would put a line per transcode in the feed).
        The event names the user whose press the run carried out, or Sift; a presser removed since
        is a foreign key that would fail the transaction on every tick, so it is looked up here and
        a gone one reads as Sift, the row keeping the id. Told on the jobs bell.
        """
        if run.family in LONG_PASSES:
            # Before the write opens: of a long run's files these are many.
            await run.done.ended(self._db.fetch_all)
            await run.failures.ended(self._db.fetch_all)
        async with telling(self._db, EVERY_ADMIN, About.JOBS) as connection:
            await connection.execute(_UPSERT, self._row(run, now))
            said = [Said(*one) for one in await connection.execute_fetchall(_SAID, (run.id,))]
            if said:
                # Against when its work ended, not this close a batch's gap later. A run stopped
                # by hand ended before its work did, so what it said is not held to that end.
                if not run.stopped:
                    run.scored = score(said, run.finished_at or now)
                    await connection.execute(_SCORED, (json.dumps(run.scored), run.id))
                await connection.execute("DELETE FROM said_times WHERE run_id = ?", (run.id,))
            if run.family in LONG_PASSES and not _handed_on(run):
                kept = {
                    "failed": await run.failures.kept(connection),
                    **(await run.only.kept(connection) or run.done.kept()),
                    # How many of them were new to the library: a scan's, the one pass
                    # that brings files in. Left off the others, whose line would say
                    # "none new" of work that never brings anything in.
                    **({"new": run.arrived} if run.family is Family.SCAN else {}),
                }
                await self._say_it_ran(connection, run, self.run_name(run), kept)
        run.last_flushed = time.monotonic()

    @staticmethod
    async def _say_it_ran(
        connection: Connection, run: Run | RunRecord, name: str, kept: Mapping[str, object]
    ) -> None:
        """The `ran` event of a long pass that ended, with what only the process that ran it `kept`."""
        actor = Actor.sift()
        if run.requested_by is not None:
            if await connection.execute_fetchall(_USER_STILL_THERE, (run.requested_by,)):
                actor = Actor.user(run.requested_by)
            else:
                log.info("ledger.requester_gone", run_id=run.id, family=str(run.family))
        payload = {
            "family": str(run.family),
            "seconds": run.seconds,
            "stopped": run.stopped,
            "jobs_done": run.jobs_done,
            "jobs_failed": run.jobs_failed,
            "files": run.files_total,
            "bytes": run.bytes_total,
            **kept,
        }
        await record_event(
            connection,
            actor=actor,
            verb="ran",
            subject=Subject("run", run.id, name),
            payload=json.dumps(payload),
        )

    async def _write(self, run: Run, now: int) -> None:
        await self._db.execute(_UPSERT, self._row(run, now))
        run.last_flushed = time.monotonic()

    def _row(self, run: Run, now: int) -> tuple[object, ...]:
        """The run as its row, with the card read now. The one place a row is made, for both the
        write-through and the last write (`_finish`)."""
        # Read HERE rather than when the run started: the card can be given up on partway through a
        # pass, and the answer worth keeping is the one that was true when the row was last written.
        if self._accelerator is not None:
            run.accelerator = self._accelerator()
        return run.as_row(now)

    async def _keep_prices(self, family: Family) -> None:
        """Write this long pass's prices from its runs and its timed items, for `_kept` to read."""
        since = self._settings_changed_at or 0
        rows = await _prices_from_runs(self._db.fetch_all, family.value, self._profile, since)
        types = sorted(one for one, whose in self._families.items() if whose is family)
        for kind, of in (("*", types), *((f"*{one}", [one]) for one in types)):
            sample = await self._item_costs(of) if of else []
            items = sum(weight for _cost, weight in sample)
            if items < FEWEST_ITEMS or _quantile(sample, 0.5) < 1:
                continue
            stretches = _stretches(sample, STRETCH_ITEMS)
            pace = Pace(items, min(stretches), _mean(sample), max(stretches), from_items=True)
            rows.append(_price_row(family.value, self._profile, kind, pace))
        async with self._db.write() as connection:
            await connection.execute(_FORGET_PRICES, (family.value, self._profile))
            await connection.executemany(_KEEP_PRICE, rows)

    @staticmethod
    def _over(family: Family, stopped: bool, busy: Collection[Family]) -> bool:
        """Whether a run has no work left to come: its pass's, or a read's that would feed it."""
        fed = family in LONG_PASSES and Family.SCAN in busy
        return stopped or not (family in busy or fed)

    async def start(
        self,
        unfinished: Mapping[str, int] | None = None,
        passes: Mapping[str, Collection[Family]] | None = None,
    ) -> None:
        """Close whatever the last process left open, given the queue's work still due: a run with
        none of it left had ended, and the others were interrupted."""
        busy = self._busy_among(unfinished or {}, passes)
        for run in [run_record(row) for row in await self._db.fetch_all(_LEFT_OPEN)]:
            await self._close_left_open(run, busy)
        await self._db.execute("DELETE FROM said_times")

    async def _close_left_open(self, run: RunRecord, busy: Collection[Family]) -> None:
        family = Family(run.family)
        over = self._over(family, run.stopped, busy)
        how = BY_HAND if run.stopped else 0 if over else INTERRUPTED
        async with telling(self._db, EVERY_ADMIN, About.JOBS) as connection:
            await connection.execute(_CLOSE_LEFT_OPEN, (how, run.id))
            # Interrupted, it still says what it got through: the run that goes on with the rest
            # counts only the rest.
            if family in LONG_PASSES and (over or run.jobs_done or run.jobs_failed):
                ended = replace(run, finished_at=run.updated_at)
                name = self._name(family, run.made_for or (), ())
                kept = {} if over else {"interrupted": True}
                await self._say_it_ran(connection, ended, name, kept)
        log.info("ledger.run_left_open", family=run.family, run_id=run.id, over=over)

    async def close(
        self,
        unfinished: Mapping[str, int],
        passes: Mapping[str, Collection[Family]] | None = None,
    ) -> None:
        """Sift is stopping: end the runs whose work is done and write the rest through, for the
        next start to close."""
        now = int(time.time())
        busy = self._busy_among(unfinished, passes)
        for over in self._ended:
            await self._finish(over, now)
        for family, run in list(self._open.items()):
            ended = self._idle_since.get(family, (0.0, now))[1]
            if self._over(family, run.stopped, busy):
                run.finished_at = ended
                del self._open[family]
                await self._finish(run, now)
            else:
                await self._write(run, ended)
