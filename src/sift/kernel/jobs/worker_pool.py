# SPDX-License-Identifier: AGPL-3.0-or-later
"""The workers, and the handlers they run: claim a row, call the handler, write what happened.

The heartbeat is fenced on the claim, so a job taken away cancels its handler mid-flight.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from sift.kernel.ids import new_id
from sift.kernel.jobs.file_gone import ended_with_its_file, held_if_moved
from sift.kernel.jobs.giving_way import keep_storages
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.job_context import (
    JobContext,
    SystemCapabilities,
    SystemSecrets,
)
from sift.kernel.jobs.job_line import stored, summary
from sift.kernel.jobs.kept_workers import (
    HELD_WALK_AGAIN_SECONDS,
    SMALL_WALKS,
    WATCHED_WORK,
    take_kept,
)
from sift.kernel.jobs.ledger import CURRENT_FAMILY, Ledger
from sift.kernel.jobs.queue import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    TERMINAL_STATES,
    WAITING_FOR_LOGIN,
    Ended,
    Ending,
    Job,
    JobBlocked,
    JobCanceled,
    JobFailedPermanently,
    JobHeld,
    JobPaused,
    JobQueue,
    JobState,
    NoLongerApplies,
)
from sift.kernel.jobs.queue_core import ASKED_AT, StoragesOf
from sift.kernel.jobs.recovery import forget_in_hand, unless_refused, write_down_in_hand
from sift.kernel.jobs.registry import (
    _ALONE,
    _BY_ITSELF,
    _CARRIERS,
    _COUNTS,
    _EXCLUSIVE,
    _FAMILIES,
    _FOLLOWS,
    _HANDLERS,
    _HANDS_OUT_WALKS,
    _HOLDS,
    _KEEPS_URGENCY,
    _KEPT_FOR,
    _NAMES,
    _NOT_GATED,
    _OUTLIVES_ITS_FILE,
    _TRAILS,
    _UNLISTED,
    _URGENCY,
    _WATCHED,
    TRAILING_RANK,
    UNDECLARED_RANK,
    by_itself_job_types,
    claim_rank,
    counted_as,
    exclusive_job_types,
    family_of,
    gated_by_readiness,
    held_for,
    hold_on,
    in_claim_order,
    job_name,
    keeps_its_urgency,
    products_of_job,
    register_handler,
    registered_alone,
    registered_families,
    registered_follows,
    registered_handlers,
    registered_job_names,
    registered_product_carriers,
    registered_urgency,
    unlisted_job_types,
    watched_job_types,
)
from sift.kernel.jobs.retrying import (
    FIRST_WAIT,
    backoff,
    cannot_change,
    is_database_busy,
    is_disk_full,
    through_a_busy_database,
)
from sift.kernel.jobs.rollup import FAILED, NOTHING, PAUSED, Minute
from sift.kernel.jobs.rollup import Pace as _Pace
from sift.kernel.jobs.rollup import settled_as as _settled_as
from sift.kernel.jobs.time_left import MADE_WITH
from sift.kernel.jobs.tuning import (
    HEARTBEAT_SECONDS,
    RECONFIGURE_SECONDS,
    SHUTDOWN_GRACE_SECONDS,
    STALE_AFTER_SECONDS,
    SWEEP_INTERVAL_SECONDS,
)
from sift.kernel.jobs.waking import LONGEST_IDLE_SECONDS, Listen, Waking, first_of
from sift.kernel.jobs.watchdog import run_watchdog
from sift.kernel.jobs.workspaces import Workspaces
from sift.kernel.lanes import GaveWay, StoppedAnswering, may_give_way, on_room
from sift.kernel.log import JobCost, costing, get_logger, timing_hook
from sift.kernel.presses import Pressed, pressed_job
from sift.kernel.threads import for_a_press

log = get_logger(__name__)

# The registry's own objects are read here by name, so they are exported from here too.
__all__ = [
    "TRAILING_RANK",
    "UNDECLARED_RANK",
    "_ALONE",
    "_BY_ITSELF",
    "_CARRIERS",
    "_COUNTS",
    "_EXCLUSIVE",
    "_FAMILIES",
    "_FOLLOWS",
    "_HANDLERS",
    "_HANDS_OUT_WALKS",
    "_HOLDS",
    "_KEEPS_URGENCY",
    "_KEPT_FOR",
    "_NAMES",
    "_NOT_GATED",
    "_NO_HANDLER",
    "_OUTLIVES_ITS_FILE",
    "_TRAILS",
    "_UNLISTED",
    "_URGENCY",
    "_WATCHED",
    "Handler",
    "JobContext",
    "SystemCapabilities",
    "SystemSecrets",
    "WorkerPool",
    "by_itself_job_types",
    "claim_rank",
    "counted_as",
    "exclusive_job_types",
    "family_of",
    "gated_by_readiness",
    "held_for",
    "hold_on",
    "in_claim_order",
    "job_name",
    "keeps_its_urgency",
    "products_of_job",
    "register_handler",
    "registered_alone",
    "registered_families",
    "registered_follows",
    "registered_handlers",
    "registered_job_names",
    "registered_product_carriers",
    "registered_urgency",
    "unlisted_job_types",
    "watched_job_types",
]

_NO_HANDLER = "this task's type no longer exists in this version of Sift"


_PAUSED_MID_JOB = "Paused partway through"


def _check_concurrency(concurrency: int) -> None:
    if concurrency < 1:
        raise ValueError("a worker pool needs at least one worker")


def _check_limits(limits: Mapping[str, int] | None) -> None:
    """Refuse a negative cap; zero means paused, as an overnight-only setting resolves by day."""
    for job_type, limit in (limits or {}).items():
        if limit < 0:
            raise ValueError(
                f"the limit for job type {job_type!r} is {limit}, and a negative cap is not a "
                "smaller one. Use 0 to pause the type, or leave it out to leave it uncapped."
            )


Handler = Callable[[JobContext], Awaitable[Ended | None]]


@dataclass(slots=True)
class _Worker:
    """One running worker task and the switch that retires it, without touching the others."""

    task: asyncio.Task[None]
    stop: asyncio.Event


def _somebody_waits(job: Job) -> bool:
    """Whether a person pressed for this very job, or is watching it."""
    return job.requested_by is not None or job.type in watched_job_types()


class WorkerPool:
    """Runs jobs until told to stop; the worker count and per-type caps change live."""

    def __init__(
        self,
        queue: JobQueue,
        *,
        concurrency: int,
        capabilities: SystemCapabilities | None = None,
        limits: Mapping[str, int] | None = None,
        poll_interval: float = LONGEST_IDLE_SECONDS,
        heartbeat_interval: float = HEARTBEAT_SECONDS,
        shutdown_grace: float = SHUTDOWN_GRACE_SECONDS,
        watchdog: bool = True,
        watchdog_interval: float = SWEEP_INTERVAL_SECONDS,
        stale_after: int = STALE_AFTER_SECONDS,
        read_config: Callable[[], Awaitable[tuple[int, Mapping[str, int]]]] | None = None,
        reconcile_interval: float = RECONFIGURE_SECONDS,
        ledger: Ledger | None = None,
        woken_by: Sequence[Listen] = (),
        storages_of: StoragesOf | None = None,
        in_hand_at: Path | None = None,
    ) -> None:
        _check_concurrency(concurrency)
        _check_limits(limits)

        self._queue = queue
        self._concurrency = concurrency
        self._capabilities = capabilities
        self._limits = dict(limits or {})
        self._poll_interval = poll_interval
        self._heartbeat_interval = heartbeat_interval
        self._shutdown_grace = shutdown_grace
        #: Rows queued before this are filled in by `keep_storages`.
        if storages_of is not None:
            queue.storages_of = storages_of
        self._watchdog = watchdog
        self._watchdog_interval = watchdog_interval
        self._stale_after = stale_after
        self._read_config = read_config
        self._reconcile_interval = reconcile_interval
        self._ledger = ledger
        #: Where a stop that cannot write to the database leaves the tasks it cuts off.
        self._in_hand_at = in_hand_at
        self._stop = asyncio.Event()
        self._waking = Waking(woken_by)
        #: Changed only by synchronous code, so never under an await and never locked.
        self._workers: list[_Worker] = []
        #: The workers beyond the count: one for work a person is watching, and one for a walk of
        #: named files or the count of a folder, which long work would else keep waiting.
        self._kept: list[_Worker] = []
        #: Workers draining a last job, held so shutdown can wait for them.
        self._retiring: list[_Worker] = []
        self._watchdog_task: asyncio.Task[None] | None = None
        self._storages_task: asyncio.Task[None] | None = None
        self._supervisor_task: asyncio.Task[None] | None = None
        #: The switch that makes a running job's heartbeat beat now, so a stop lands in one beat.
        self._wake: dict[str, asyncio.Event] = {}
        #: The jobs running now, so a stop tells each immediately (`STOP_TO_HAND_BACK`).
        self._running: dict[str, JobContext] = {}
        self._unlisten: Callable[[], None] | None = None
        self._unroom: Callable[[], None] | None = None
        #: What somebody paused, written through to the queue and read back at the start.
        self.holding = Holding(self._waking.wake_all, keep=self._keep_holds)
        #: What the workers did, said once a minute (`jobs.minute`).
        self.minute = Minute()
        #: When a worker last asked for work and was given none (`time.monotonic`).
        self._found_nothing_at: float | None = None

    async def _keep_holds(self, pause: Pause) -> None:
        await self._queue.keep_holds(pause)
        await self._queue.follow_the_pause(pause)

    async def read_pause(self) -> None:
        """Hold what was paused when the library last stopped. A press since this process began
        is written first, so what is read back includes it. Read again by `start`."""
        await self.holding.kept()
        self.holding.restore(await self._queue.holds())
        if self.holding.held_all or self.holding.held or self.holding.products:
            log.info(
                "jobs.pool.paused_as_left",
                everything=self.holding.held_all,
                types=sorted(self.holding.held),
                products=sorted(self.holding.products),
            )

    def found_nothing_within(self, seconds: float) -> bool:
        """Whether a worker asked for work in the last `seconds` and there was none it could take:
        what waits meanwhile is held by something other than the workers being busy."""
        at = self._found_nothing_at
        return at is not None and time.monotonic() - at < seconds

    @property
    def concurrency(self) -> int:
        """How many workers are meant to be running right now."""
        return self._concurrency

    @property
    def limits(self) -> dict[str, int]:
        """The per-type caps in force right now, copied."""
        return dict(self._limits)

    @property
    def workspaces(self) -> Workspaces | None:
        """Where each job keeps what it has half-written: the instance the handlers are handed."""
        return None if self._capabilities is None else self._capabilities.workspaces

    async def start(self) -> None:
        if self._workers or self._watchdog_task or self._supervisor_task:
            raise RuntimeError("the worker pool is already running")

        self._stop.clear()
        # Before the first worker: a library left paused starts paused.
        await self.read_pause()
        await self._sweep_stale_workspaces()
        self._unlisten = self._queue.listen_for_stops(self._stop_asked)
        self._waking.listen(
            self._queue.listen_for_work,
            self._queue.listen_for_anything,
            self._queue.listen_for_retime,
        )
        # A lane with a place for the work waiting on it: one idle worker per place, never a poll.
        self._unroom = on_room(lambda _storage: self._waking.work_arrived())
        for _ in range(self._concurrency):
            self._spawn_worker()
        self._kept = [self._a_worker(kept_for=one) for one in (WATCHED_WORK, SMALL_WALKS)]
        if self._watchdog:
            self._watchdog_task = asyncio.create_task(
                run_watchdog(
                    self._queue,
                    self._stop,
                    stale_after=self._stale_after,
                    interval=self._watchdog_interval,
                ),
                name="jobs.watchdog",
            )
        if self._queue.storages_of is not None:
            self._storages_task = asyncio.create_task(
                keep_storages(self._queue, self._queue.storages_of, self._stop),
                name="jobs.storages",
            )
        if self._read_config is not None:
            self._supervisor_task = asyncio.create_task(
                self._supervise(self._read_config), name="jobs.pool.super"
            )
        log.info("jobs.pool.start", worker_count=self._concurrency, limits=self._limits)

    async def _sweep_stale_workspaces(self) -> None:
        """At boot, while nothing is claimed, remove the directories of jobs not coming back."""
        workspaces = None if self._capabilities is None else self._capabilities.workspaces
        if workspaces is None:
            return
        try:
            named = await asyncio.to_thread(_directories_under, workspaces.root)
            if named:
                workspaces.sweep_all_but(await self._queue.unfinished_among(named))
        except FileNotFoundError:
            return  # nothing has ever asked for a workspace on this machine
        except Exception:
            log.exception("jobs.workspaces.sweep_failed")

    async def stop(self) -> None:
        """Stop taking work, let what is in flight finish, then go.

        A job cut off by the shutdown gets its attempt back: the interruption was our own.
        """
        self._stop.set()
        # Told before the grace, so a job that checks between its pages ends inside it.
        for context in list(self._running.values()):
            context.told_to_stop(STOP_TO_HAND_BACK)
        # A pause pressed a moment before the stop is kept for the next start.
        await self.holding.kept()
        # Before the wait: a stop cut short by its grace or a watchdog still charges nothing.
        if not await unless_refused(self._queue.mark_stopping):
            await write_down_in_hand(self._in_hand_at, self._queue)
        tasks = [worker.task for worker in (*self._workers, *self._retiring)]
        tasks += [worker.task for worker in self._kept]
        self._kept = []
        if self._watchdog_task is not None:
            tasks.append(self._watchdog_task)
        if self._storages_task is not None:
            tasks.append(self._storages_task)
        if self._supervisor_task is not None:
            tasks.append(self._supervisor_task)
        self._workers = []
        self._retiring = []
        self._watchdog_task = None
        self._storages_task = None
        self._supervisor_task = None
        if not tasks:
            self._stop_listening()
            return

        _, unfinished = await asyncio.wait(tasks, timeout=self._shutdown_grace)
        for task in unfinished:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._stop_listening()
        # After the gather, so only what the shutdown interrupted is still running.
        if await unless_refused(self._queue.release_running):
            await forget_in_hand(self._in_hand_at)
        await self.minute.say(self._concurrency, self._queue)
        log.info("jobs.pool.stop")

    def _stop_listening(self) -> None:
        if self._unlisten is not None:
            self._unlisten()
            self._unlisten = None
        if self._unroom is not None:
            self._unroom()
            self._unroom = None
        self._waking.stop_listening()

    def _stop_asked(self, job_ids: Sequence[str]) -> None:
        """Somebody asked these jobs to stop: beat now for any this pool is running."""
        for job_id in job_ids:
            wake = self._wake.get(job_id)
            if wake is not None:
                wake.set()

    # --- live reconfigure ------------------------------------------------------------------

    def reconcile(
        self, *, concurrency: int | None = None, limits: Mapping[str, int] | None = None
    ) -> None:
        """Bring the pool in line with a new worker count or caps; synchronous and idempotent."""
        if self._stop.is_set():
            return
        if limits is not None:
            self._set_limits(limits)
        if concurrency is not None:
            self._set_concurrency(concurrency)

    def _set_limits(self, limits: Mapping[str, int]) -> None:
        _check_limits(limits)
        before = self._limits
        raised = any(
            job_type not in limits or limits[job_type] > limit for job_type, limit in before.items()
        )
        # Rebound, never mutated: a claim reads the old dict across awaits.
        self._limits = dict(limits)
        if raised:
            # A cap raised or lifted frees work no arrival will name.
            self._waking.wake_all()

    def _set_concurrency(self, target: int) -> None:
        _check_concurrency(target)
        self._reap_retired()
        current = len(self._workers)
        if target > current:
            for _ in range(target - current):
                self._spawn_worker()
        elif target < current:
            retiring = self._workers[target:]
            self._workers = self._workers[:target]
            for worker in retiring:
                # Not cancelled, which would abandon its job to be redone at the next boot.
                worker.stop.set()
            self._retiring.extend(retiring)
        self._concurrency = target

    def _spawn_worker(self) -> None:
        self._workers.append(self._a_worker())

    def _a_worker(self, *, kept_for: str | None = None) -> _Worker:
        stop = asyncio.Event()
        worker_id = new_id()
        task = asyncio.create_task(
            self._work(worker_id, stop)
            if kept_for is None
            else self._work_kept(worker_id, stop, kept_for),
            name=f"jobs.worker.{worker_id}",
        )
        return _Worker(task=task, stop=stop)

    def _reap_retired(self) -> None:
        """Drop the retiring workers that have finished draining."""
        self._retiring = [worker for worker in self._retiring if not worker.task.done()]

    def work_arrived(self) -> None:
        self._waking.work_arrived()

    async def _supervise(
        self, read_config: Callable[[], Awaitable[tuple[int, Mapping[str, int]]]]
    ) -> None:
        """Poll the config reader and converge the pool on it; a bad settings row is only logged."""
        while not self._stop.is_set():
            await first_of((self._stop, self._waking.reconfigure), self._reconcile_interval)
            if self._stop.is_set():
                continue  # shutdown began during the wait; the loop condition ends it
            # Cleared before the read, so a press landing during it is not lost.
            self._waking.reconfigure.clear()
            try:
                concurrency, limits = await read_config()
                self.reconcile(concurrency=concurrency, limits=limits)
            except Exception:
                log.exception("jobs.pool.reconcile_failed")

    # --- The loop --------------------------------------------------------------------------

    async def _work_kept(self, worker_id: str, own_stop: asyncio.Event, kept_for: str) -> None:
        """A kept worker's loop: the same, taking nothing but what it is kept for."""
        stops = (self._stop, own_stop)
        while not self._stop.is_set() and not own_stop.is_set():
            try:
                waits, job = await take_kept(
                    self._queue, self.holding, self._limits, worker_id, kept_for
                )
                if job is not None:
                    await self._run_in_hand(job, worker_id)
                    continue
                if waits and kept_for == SMALL_WALKS:
                    # It waits for a place: files arrive meanwhile by the hundred.
                    await first_of(stops, HELD_WALK_AGAIN_SECONDS)
                await self._waking.idle_kept(kept_for, stops, self._poll_interval)
            except Exception:
                log.exception("jobs.worker_failed", worker_id=worker_id)
                await self._idle(own_stop, FAILED)

    async def _run_in_hand(self, job: Job, worker_id: str) -> None:
        self._queue.in_hand[job.id, worker_id] = self._queue.now()
        try:
            await self._run(job, worker_id)
        finally:
            del self._queue.in_hand[job.id, worker_id]

    async def _work(self, worker_id: str, own_stop: asyncio.Event) -> None:
        """Claim, run, settle, repeat: an error escaping here would lose the worker for good."""
        while not self._stop.is_set() and not own_stop.is_set():
            try:
                # Paused as a whole, only the work a person started and is watching is taken.
                paused = self.holding.held_all
                job = await self._queue.claim(
                    worker_id,
                    limits=self.holding.caps(self._limits),
                    pause=self.holding.pause,
                    only=watched_job_types() if paused else None,
                )
                if job is None:
                    self._found_nothing_at = time.monotonic()
                    await self._idle(own_stop, PAUSED if paused else NOTHING)
                    continue
                await self._run_in_hand(job, worker_id)
            except Exception:
                log.exception("jobs.worker_failed", worker_id=worker_id)
                await self._idle(own_stop, FAILED)

    async def _idle(self, own_stop: asyncio.Event, reason: str = NOTHING) -> None:
        """Wait for work a worker could take, a stop, or the next row put off to a moment, whichever
        is first; `poll_interval` at the longest, so a missed wake costs that, never a stall."""
        began, due = time.monotonic(), None
        try:
            while True:
                due = await self._queue.seconds_until_due()
                within = self._poll_interval if due is None else min(self._poll_interval, due)
                if await self._waking.idle((self._stop, own_stop), within):
                    return
        finally:
            why = self.minute.why(reason, self._queue, due)
            self.minute.idled(why, time.monotonic() - began)
            await self.minute.say_if_due(self._concurrency, self._queue)

    async def _run(self, job: Job, worker_id: str) -> None:
        # What the claim was handed, for the job's record: the logged caps are only the start's.
        pace = _Pace(workers=self._concurrency, cap=self.holding.caps(self._limits).get(job.type))
        begins = await self._begins_with(job, worker_id)
        if begins is None:
            return
        handler, pressed_by, products = begins

        context = JobContext(
            job=job,
            worker_id=worker_id,
            queue=self._queue,
            capabilities=self._capabilities,
            pressed_by=pressed_by,
        )
        if self._ledger is not None:
            self._ledger.started(job.type, requested_by=job.requested_by, products=products)
        began = time.monotonic()
        self.minute.began(job.type)
        wake = self._wake[job.id] = asyncio.Event()
        self._running[job.id] = context
        # The runner's tasks and threads file their time to this job; the heartbeat's do not.
        cost = JobCost()
        with costing(cost), for_a_press(_somebody_waits(job)):
            runner = asyncio.create_task(self._invoke(handler, context), name=f"job.{job.type}")
        beat = asyncio.create_task(self._beat(context, wake), name=f"job.beat.{job.id}")

        try:
            await asyncio.wait({runner, beat}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            # A reclaim by another worker of this pool owns the event now.
            if self._wake.get(job.id) is wake:  # pragma: no branch
                del self._wake[job.id], self._running[job.id]
            beat.cancel()
            if not runner.done():
                runner.cancel()
            await asyncio.gather(runner, beat, return_exceptions=True)

        if runner.cancelled():
            # The job was cancelled or taken back: write nothing.
            await self._say_lost(job, worker_id, "taken")
            await self._said(job, cost, _summarized(job, cost, "lost", worker_id, pace=pace))
            await self._sweep_workspace(context)
            return

        with costing(cost):
            error = runner.exception()
            outcome = await self._record(
                job,
                worker_id,
                error,
                ended=await self._ended(job, runner.result() if error is None else error),
                took_ms=(time.monotonic() - began) * 1000,
                units=context.units_done,
                arrived=context.files_arrived,
                pressed=pressed_job(job.type, job.payload, context.pressed_by, job.started_at),
                noted=context.noted,
                made=frozenset(context.made),
                handed_back=context.stopping() == STOP_TO_HAND_BACK,
            )
        await self._said(job, cost, _summarized(job, cost, outcome, worker_id, error, pace=pace))
        await self._sweep_workspace(context)

    async def _begins_with(
        self, job: Job, worker_id: str
    ) -> tuple[Handler, str | None, tuple[str, ...] | None] | None:
        """A claimed job's handler, who pressed it and what it makes; None where it does not begin,
        its row settled."""
        # Asked again: a switch turned off must stop rows already queued. Cancelled, not failed.
        try:
            refused = await self._queue.switchboard.refusal(
                job.type, pressed=job.timing is not None
            )
            pressed_by = await self._pressed_by(job)
            products = await products_of_job(job.type, job.payload)
        except Exception as unasked:
            await self._never_began(job, worker_id, unasked)
            return None
        if refused is not None:
            log.info("job.switched_off", job_id=job.id, job_type=job.type, worker_id=worker_id)
            await self._queue.cancel(job.id)
            return None

        handler = _HANDLERS.get(job.type)
        if handler is None:
            await self._queue.fail(job.id, worker_id, _NO_HANDLER, permanent=True)
            return None

        # Paused since the claim was asked for. Nothing waits from here until the job is among
        # those a pause asks (`follow_the_pause`), so none starts unasked.
        if self.holding.pause.holds(job.type, products or ()):
            await self._queue.put_back(job.id, worker_id)
            return None
        return handler, pressed_by, products

    async def _ended(self, job: Job, answer: Ended | BaseException | None) -> Ended | None:
        """How the job ended where it did not fail (`_ended_as`), or with its file. Where the
        library cannot be asked about the file, the failure stands."""
        ended = _ended_as(answer)
        if ended is not None or not isinstance(answer, BaseException) or not self._capabilities:
            return ended
        try:
            return await ended_with_its_file(self._capabilities.content, job, answer)
        except Exception:
            log.exception("job.file_unasked", job_id=job.id)
            return None

    async def _never_began(self, job: Job, worker_id: str, error: Exception) -> None:
        """Settle a claimed job whose handler never ran, rather than leave the watchdog to say it
        stopped responding. A busy database or a full disk is not the job's: nothing is charged."""
        log.warning("job.never_began", job_id=job.id, job_type=job.type, error=stored(error))

        async def settle() -> None:
            if is_database_busy(error) or is_disk_full(error):
                await self._queue.hold(job.id, worker_id, stored(error), retry_in=FIRST_WAIT)
            else:
                await self._queue.fail(job.id, worker_id, stored(error), retry_in=FIRST_WAIT)

        await through_a_busy_database(job, settle, stopping=self._stop.is_set)

    async def _say_lost(self, job: Job, worker_id: str, why: str) -> None:
        """The claim went while the job ran: somebody canceled it, or `why`."""
        row = await self._queue.get(job.id)
        if row is not None and row.state is JobState.CANCELED:
            why = "canceled"
        log.info("job.lost", job_id=job.id, job_type=job.type, worker_id=worker_id, why=why)

    async def _said(self, job: Job, cost: JobCost, summary: dict[str, Any]) -> None:
        """A job's summary, into the minute and its run's tally of files opened."""
        self.minute.ended(job.type, str(summary["outcome"]), summary)
        if self._ledger is not None:
            self._ledger.opened(job.type, summary["asset_id"], cost.opens, cost.last_opened)
        await self.minute.say_if_due(self._concurrency, self._queue)

    async def _pressed_by(self, job: Job) -> str | None:
        """Who pressed the work this job carries out, or the press at the top of its family."""
        if job.requested_by is not None:
            return job.requested_by
        if job.timing is None:
            return None
        top = await self._queue.top_of(job.id)
        if top is None:
            return None
        top_type, presser = top
        return presser if family_of(top_type) is family_of(job.type) else None

    async def _sweep_workspace(self, context: JobContext) -> None:
        """Remove this job's working directory, unless the row says the job is coming back to it."""
        workspaces = None if self._capabilities is None else self._capabilities.workspaces
        if workspaces is None or not context.used_a_workspace:
            return
        job = await self._queue.get(context.job.id)
        if job is None or job.state in TERMINAL_STATES:
            workspaces.sweep(context.job.id)

    async def _record(
        self,
        job: Job,
        worker_id: str,
        error: BaseException | None,
        *,
        ended: Ended | None = None,
        took_ms: float = 0.0,
        units: int = 1,
        arrived: int = 0,
        pressed: Pressed | None = None,
        noted: str | None = None,
        made: frozenset[str] = frozenset(),
        handed_back: bool = False,
    ) -> str:
        """Settle the job's row; what became of it, in the summary line's word."""
        if isinstance(error, JobCanceled):
            # At a stop the row goes back in the line with its attempt: nothing was lost.
            if handed_back:
                log.info("job.handed_back", job_id=job.id, job_type=job.type, worker_id=worker_id)
                return "handed_back"
            await self._say_lost(job, worker_id, "called_off")
            return "lost"

        self._queue.settling.add(job.id)
        try:
            landed, paused, held, state, outcome = await through_a_busy_database(
                job,
                lambda: self._settle_row(job, worker_id, error, pressed, ended),
                stopping=self._stop.is_set,
            )
        finally:
            self._queue.settling.discard(job.id)
        outcome = _settled_as(outcome, paused=paused, state=state)

        if not landed:
            # The fence refused it: the job stopped being this worker's while it finished.
            await self._say_lost(job, worker_id, "fenced")
            return "lost"
        # Paused, blocked and held attempts would drag every estimate of what work costs, and so
        # would a job with nothing left to be about.
        if (
            self._ledger is not None
            and not isinstance(error, JobBlocked)
            and not paused
            and not held
            and not (ended is not None and ended.ending is Ending.NO_LONGER_APPLIES)
        ):
            await self._account(
                self._ledger,
                job,
                took_ms=took_ms,
                ok=error is None,
                units=units,
                arrived=arrived,
                failed_with=stored(error) if state is JobState.FAILED and error else None,
                gone=isinstance(error, JobFailedPermanently) and error.expected,
                noted=noted if ended is None else ended.said or noted,
                made=made,
            )
        return outcome

    async def _settle_row(
        self,
        job: Job,
        worker_id: str,
        error: BaseException | None,
        pressed: Pressed | None,
        ended: Ended | None = None,
    ) -> tuple[bool, bool, bool, JobState | None, str]:
        """The one write that settles a finished job's row: (landed, paused, held, state, word)."""
        paused = False
        held = False
        state: JobState | None = None
        outcome = "done"
        if isinstance(error, GaveWay):
            held = await self._queue.give_way(job.id, worker_id, error.storage)
            landed = held
            outcome = "gave_way"
        elif isinstance(error, StoppedAnswering):
            # Not the file's fault: back in the line until its storage answers again.
            held = await self._queue.give_way(job.id, worker_id, error.storage, said=str(error))
            landed = held
            outcome = "held"
        elif isinstance(error, JobPaused):
            landed = await self._queue.pause_running(
                job.id, worker_id, str(error) or _PAUSED_MID_JOB
            )
            paused = landed
        elif error is None or ended is not None:
            # Finished work is done, whatever pause was asked meanwhile.
            how = ended or Ended(None)
            landed = await self._queue.complete(
                job.id, worker_id, pressed=pressed, ending=how.ending, said=how.said
            )
            outcome = how.ending or outcome
        elif isinstance(error, JobBlocked):
            landed = await self._queue.block(job.id, worker_id, str(error) or WAITING_FOR_LOGIN)
            outcome = "blocked"
        elif (hold := held_for(error)) is not None:
            held = await self._queue.hold(
                job.id,
                worker_id,
                str(error),
                retry_in=hold,
                one_waits=isinstance(error, JobHeld) and error.one_waits,
            )
            landed = held
            outcome = "held"
        elif isinstance(error, JobFailedPermanently) or cannot_change(error):
            expected = isinstance(error, JobFailedPermanently) and error.expected
            state = await self._queue.fail(
                job.id, worker_id, stored(error), permanent=True, expected=expected
            )
            landed = state is not None
        else:
            # A pause asked since the last heartbeat makes `fail` answer `paused`.
            wait = backoff(job.type, job.attempts, error)
            state = await self._queue.fail(job.id, worker_id, stored(error), retry_in=wait)
            landed = state is not None
            paused = state is JobState.PAUSED
        return landed, paused, held, state, outcome

    async def _account(
        self,
        ledger: Ledger,
        job: Job,
        *,
        took_ms: float,
        ok: bool,
        units: int = 1,
        arrived: int = 0,
        failed_with: str | None = None,
        gone: bool = False,
        noted: str | None = None,
        made: frozenset[str] = frozenset(),
    ) -> None:
        """Tell the ledger what this job was about; never the reason a job fails."""
        media_type: str | None = None
        size_bytes: int | None = None
        asset_id = job.payload.get("asset_id")
        if isinstance(asset_id, str) and self._capabilities is not None:
            try:
                asset = await self._capabilities.content.get(asset_id)
            except Exception:
                log.exception("ledger.subject_unread", job_id=job.id)
            else:
                if asset is not None:
                    media_type = str(asset.media_type)
                    size_bytes = asset.size_bytes
        ledger.finished(
            job.type,
            duration_ms=took_ms,
            ok=ok,
            media_type=media_type,
            size_bytes=size_bytes,
            units=units,
            arrived=arrived,
            failed_with=failed_with,
            gone=gone,
            asset_id=asset_id if isinstance(asset_id, str) else None,
            noted=noted,
            made=made,
            products=await products_of_job(job.type, job.payload),
        )

    async def _invoke(self, handler: Handler, context: JobContext) -> Ended | None:
        # So the timing hook files each stage against its run, unknown to the handler.
        token = CURRENT_FAMILY.set(family_of(context.job.type))
        asked_at = ASKED_AT.set(context.hands_out_at)
        made = MADE_WITH.set(context.made)
        try:
            # Every record the handler writes names its job, so a stage joins to it.
            with (
                structlog.contextvars.bound_contextvars(
                    job_id=context.job.id, job_type=context.job.type
                ),
                # Its time is the summary's `ran_ms`; the line itself only at Detailed (`log._fold`).
                timing_hook("job", job_type=context.job.type, job_id=context.job.id),
            ):
                try:
                    content = None if self._capabilities is None else self._capabilities.content
                    async with held_if_moved(content, context.job):
                        if context.job.type in exclusive_job_types():
                            return await handler(context)
                        with may_give_way(context.job.id, context.job.priority):
                            return await handler(context)
                except JobFailedPermanently as error:
                    if error.gone:
                        await self._mark_gone(context, error)
                    raise
        finally:
            CURRENT_FAMILY.reset(token)
            ASKED_AT.reset(asked_at)
            MADE_WITH.reset(made)

    async def _mark_gone(self, context: JobContext, error: JobFailedPermanently) -> None:
        """Write down the copies a task found gone, so no later run is owed work for them. Before
        the task's row settles, as the run's next page is claimed once it has."""
        try:
            await context.content.mark_gone(error.gone)
        except Exception:
            log.exception("job.gone_copies_unmarked", job_id=context.job.id)

    async def _beat(self, context: JobContext, wake: asyncio.Event | None = None) -> None:
        """Keep saying the job is alive, and return the moment it is no longer ours.

        A beat that fails to write is not that: the watchdog reclaims a job whose beats never land.
        """
        job_id, worker_id = context.job.id, context.worker_id
        wake = wake or asyncio.Event()
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(wake.wait(), timeout=self._heartbeat_interval)
            wake.clear()
            try:
                beat = await self._queue.beat(job_id, worker_id)
            except Exception:
                log.exception("job.heartbeat_failed", job_id=job_id, worker_id=worker_id)
                continue
            if beat is None:
                context.told_to_stop(STOP_TO_CANCEL)
                return
            context.told_to_stop(beat.stop)


def _ended_as(answer: Ended | BaseException | None) -> Ended | None:
    """How a handler ended where it did not fail: what it returned, or that it no longer applies."""
    if isinstance(answer, NoLongerApplies):
        return Ended(Ending.NO_LONGER_APPLIES, str(answer))
    return answer if isinstance(answer, Ended) else None


def _summarized(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """The job's one line (`job_line.summary`), said here, under the pool's own name."""
    said = summary(*args, **kwargs)
    log.info("job.summary", **said)
    return said


def _directories_under(root: Path) -> list[str]:
    """The names of the directories directly under `root`."""
    return [entry.name for entry in root.iterdir() if entry.is_dir()]
