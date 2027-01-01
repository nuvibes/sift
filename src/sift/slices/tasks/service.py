# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.access.history_events import LedgerEvent, latest_events_of_entities
from sift.kernel.db import Database
from sift.kernel.jobs import (
    CANCELABLE_STATES,
    JobQueue,
    JobState,
    LaterFor,
    TaskRun,
    family_of,
    task_state,
)
from sift.kernel.jobs.failure_words import in_plain_words
from sift.kernel.jobs.families import (
    HOUSEKEEPING,
    LONG_PASSES,
    PRODUCT_FAMILIES,
    PRODUCT_TYPES,
    Family,
    products_of,
)
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.ledger import Ledger, Run, RunRecord
from sift.kernel.jobs.queue import LiveProducts
from sift.kernel.jobs.quiet_hours import (
    AT_NOW,
    AT_QUIET,
    WHEN_QUIET,
    is_open,
    next_closing,
    next_opening,
)
from sift.kernel.jobs.schedules import (
    ScheduledTask,
    get_schedule,
    registered_schedules,
)
from sift.kernel.jobs.switchboard import QuietHold
from sift.kernel.jobs.task_state import (
    Ends,
    Facts,
    HeldBy,
    HeldWork,
    Later,
    Left,
    NoEnd,
    TaskRecord,
    record_of,
)
from sift.kernel.log import get_logger
from sift.kernel.refused import Answered
from sift.kernel.wiring import Part
from sift.slices.tasks.jobs import TASK_DRY_RUN
from sift.slices.tasks.parts import (
    EVERYTHING,
    DryReport,
    NotAPart,
    Planner,
    Selection,
    TaskPart,
    TaskParts,
    narrowed,
)
from sift.slices.tasks.power import KeepAwake
from sift.slices.tasks.settings import FROM_KEY, KEEP_AWAKE_KEY, UNTIL_KEY

log = get_logger(__name__)

ReadSetting = Callable[[str], Awaitable[Any]]

Starter = Callable[[str, Viewer, Selection], Awaitable[list[str]]]

ReadFolders = Callable[[], Awaitable[list[TaskPart]]]

ViewerFor = Callable[[str], Awaitable[Viewer | None]]

DRY_RUNS_READ = 100

LATER_SAID = "Waiting for its scheduled time."

KEEP_AWAKE_EVERY_SECONDS = 30.0


class TaskRefused(Answered):
    status = 409


class UnknownTask(Answered, LookupError):
    status = 404
    says = "There's no task by that name."


@dataclass(frozen=True, slots=True)
class LastRun:
    ended_at: int
    outcome: str
    seconds: int | None
    said: str | None
    report: DryReport | None = None


@dataclass(frozen=True, slots=True)
class TaskState:
    task: ScheduledTask
    when: str
    on: bool
    cadence: str
    labels: dict[str, str]
    last: LastRun | None
    next_run: int | None
    waiting: int
    held: int
    running: bool
    paused: bool = False
    switched_off: bool = False
    drawn_keys: tuple[str, ...] = ()
    dry_run: LastRun | None = None
    dry_running: bool = False
    rows: tuple[tuple[str, tuple[str, ...]], ...] = ()
    record: TaskRecord | None = None
    types: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class QuietHours:
    starts: str
    ends: str
    open: bool
    opens_at: int
    closes_at: int | None


def _last_job_of(run: TaskRun | None) -> LastRun | None:
    if run is None or run.finished_at is None:
        return None
    outcome = task_state.outcome_of(run.state, run.ending)
    return LastRun(
        ended_at=run.finished_at, outcome=outcome.value, seconds=run.seconds, said=run.note
    )


def _last_line(event: LedgerEvent | None) -> LastRun | None:
    if event is None:
        return None
    try:
        said = json.loads(event.payload or "{}")
    except json.JSONDecodeError:
        said = {}
    seconds = said.get("seconds")
    return LastRun(
        ended_at=event.at,
        outcome=str(said.get("outcome") or "done"),
        seconds=int(seconds) if isinstance(seconds, int) else None,
        said=str(said["said"]) if said.get("said") else None,
    )


def _last_of(
    run: RunRecord | Run | None, products: Sequence[str] = (), ended: int | None = None
) -> LastRun | None:
    last = task_state.last_of_pass(run, products, ended)
    if last is None:
        return None
    return LastRun(
        ended_at=last.ended_at, outcome=last.outcome.value, seconds=last.seconds, said=None
    )


@dataclass(frozen=True, slots=True)
class _PartOfPasses:
    products: tuple[str, ...]
    whole: frozenset[Family]
    passes: frozenset[Family]


_NOTHING_PAUSED = Pause()


class TasksService:
    def __init__(
        self,
        *,
        queue: JobQueue,
        read: ReadSetting,
        database: Database,
        ledger: Ledger | None,
        governs: Mapping[str, tuple[str, ...]],
        starters: Mapping[str, Starter],
        keep_awake: KeepAwake,
        order: Sequence[str],
        products: Mapping[str, Sequence[str]] | None = None,
        carriers: Sequence[str] = (),
        parts: Mapping[str, TaskParts] | None = None,
        planners: Mapping[str, Planner] | None = None,
        folders: ReadFolders | None = None,
        viewer_for: ViewerFor | None = None,
        measured: Callable[[], Awaitable[bool]] | None = None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._queue = queue
        self._parts = dict(parts or {})
        self._planners = dict(planners or {})
        self._folders = folders
        self._viewer_for = viewer_for
        self._measured = measured
        self._products = {task_id: tuple(keys) for task_id, keys in (products or {}).items()}
        self._carriers = frozenset(carriers)
        self._read = read
        self._db = database
        self._ledger = ledger
        self._governs = {task_id: tuple(types) for task_id, types in governs.items()}
        self._starters = dict(starters)
        self._awake = keep_awake
        self._now = now
        unknown = sorted(set(self._governs) - set(registered_schedules()))
        if unknown:
            raise ValueError(f"work is mapped to tasks nobody declared: {', '.join(unknown)}")
        missing = sorted(
            task.id
            for task in registered_schedules().values()
            if task.needs_starter and task.id not in self._starters
        )
        if missing:
            raise ValueError(f"tasks that need a starter have none: {', '.join(missing)}")
        unstartable = sorted(
            task_id
            for task_id, declared in self._parts.items()
            if (declared.subtasks or declared.locations) and task_id not in self._starters
        )
        if unstartable:
            raise ValueError(f"tasks with parts have no starter: {', '.join(unstartable)}")
        if folders is None and any(one.locations for one in self._parts.values()):
            raise ValueError("a task runs over some folders and nothing reads the folders")
        undeclared = sorted((set(self._parts) | set(self._planners)) - set(registered_schedules()))
        if undeclared:
            raise ValueError(f"parts or plans for tasks nobody declared: {', '.join(undeclared)}")
        declared = set(registered_schedules())
        if len(set(order)) != len(order) or set(order) != declared:
            unplaced = sorted(declared - set(order))
            unknown_order = sorted(set(order) - declared)
            raise ValueError(
                "the task order must name every declared task once: "
                f"unplaced {', '.join(unplaced) or 'none'}; "
                f"not declared {', '.join(unknown_order) or 'none'}"
            )
        self._order = tuple(order)
        unread = sorted(
            f"{task.id} reads {one}"
            for task in registered_schedules().values()
            for one in task.reads
            if one not in declared
        )
        if unread:
            raise ValueError(f"a task reads Whens nobody declared: {', '.join(unread)}")

    async def quiet_range(self) -> tuple[str, str]:
        return str(await self._read(FROM_KEY)), str(await self._read(UNTIL_KEY))

    async def quiet_hours(self) -> QuietHours:
        start, end = await self.quiet_range()
        now = int(self._now())
        return QuietHours(
            starts=start,
            ends=end,
            open=is_open(start, end, now),
            opens_at=next_opening(start, end, now),
            closes_at=next_closing(start, end, now),
        )

    def governed(self, task: ScheduledTask) -> tuple[str, ...]:
        own = (task.job_type,) if task.job_type is not None else ()
        return tuple(dict.fromkeys(own + self._governs.get(task.id, ())))

    async def quiet_hold(self) -> QuietHold:
        start, end = await self.quiet_range()
        held: set[str] = set()
        for task in registered_schedules().values():
            if str(await self._read(task.when_key)) == WHEN_QUIET:
                held.update(self.governed(task))
        now = int(self._now())
        return QuietHold(
            open=is_open(start, end, now),
            types=frozenset(held),
            opens_at=next_opening(start, end, now),
        )

    async def keep_awake_once(self) -> bool:
        try:
            allowed = bool(await self._read(KEEP_AWAKE_KEY))
            hold = await self.quiet_hold()
            quiet_work = 0
            if allowed and hold.open:
                start, end = await self.quiet_range()
                now = int(self._now())
                closes = next_closing(start, end, now)
                due_before = closes if closes is not None else now + int(KEEP_AWAKE_EVERY_SECONDS)
                held = await self._queue.held_by_type(hold.types, due_before=due_before)
                quiet_work = sum(held.values())
        except Exception:
            log.exception("tasks.keep_awake_unreadable")
            self._awake.release(why="unreadable")
            return False
        if allowed and hold.open and quiet_work > 0:
            self._awake.hold(why="quiet_hours_work")
        elif not allowed:
            self._awake.release(why="not_allowed")
        elif not hold.open:
            self._awake.release(why="quiet_hours_closed")
        else:
            self._awake.release(why="no_quiet_hours_work")
        return self._awake.held

    async def keep_awake(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                await self.keep_awake_once()
                try:
                    await asyncio.wait_for(stop.wait(), timeout=KEEP_AWAKE_EVERY_SECONDS)
                except TimeoutError:
                    continue
        finally:
            self._awake.release(why="shutting_down")

    async def setting(self, key: str) -> Any:
        return await self._read(key)

    @property
    def awake_now(self) -> bool:
        return self._awake.held

    async def states(self, viewer: Viewer, pause: Pause = _NOTHING_PAUSED) -> list[TaskState]:
        declared = registered_schedules()
        tasks = [declared[task_id] for task_id in self._order]
        live = await self._queue.live_by_type()
        hold = await self.quiet_hold()
        held, held_waiting = await self._queue.held_and_waiting_by_type(hold.types)
        carried = await self._queue.live_products(sorted(self._carriers))
        quiet = await self.quiet_hours()
        rehearsed, rehearsing = await self._last_dry_runs()
        due = await self._queue.next_scheduled_of(
            [task.job_type for task in tasks if task.every is not None and task.job_type]
        )
        lasts = await self._lasts(tasks, viewer)
        held_back = await self._held_for_the_benchmark(live)
        answers: list[TaskState] = []
        for task in tasks:
            values = {key: await self._read(key) for key in task.keys_read()}
            work = _work_of(
                self._types_counted(task),
                self._products.get(task.id, ()),
                live=live,
                held=held,
                held_waiting=held_waiting,
                carried=carried,
            )
            waiting, held_now = work.waiting, work.held
            run = self._open_run(task)
            ended = None if run is None else self._ended(run)
            moment = due.get(task.job_type or "")
            if task.every is not None and moment is not None:
                waiting = max(0, waiting - 1)
                held_now = min(held_now, waiting)
            state = TaskState(
                task=task,
                when=task.when(values),
                on=task.is_on(values),
                cadence=task.cadence(values),
                labels=task.when_labels(values),
                last=None
                if held_back and self._put_aside(task, live, carried)
                else _last_of(run, self._products.get(task.id, ()), ended)
                if run is not None and ended is not None and not work.running
                else lasts.get(task.id),
                next_run=self._next(task, values, quiet, work.holding, moment),
                waiting=waiting,
                held=held_now,
                running=work.running or (run is not None and ended is None),
                paused=not task.switched_off(values) and self._paused(task, pause, live),
                switched_off=task.switched_off(values),
                drawn_keys=task.drawn_keys(values),
                dry_run=rehearsed.get(task.id),
                dry_running=task.id in rehearsing,
            )
            rows = self._rows(task)
            record = None if rows else self._record(state, quiet)
            answers.append(replace(state, rows=rows, record=record, types=self.governed(task)))
        return answers

    def _rows(self, task: ScheduledTask) -> tuple[tuple[str, tuple[str, ...]], ...]:
        chores = tuple((one.job_type, ()) for one in HOUSEKEEPING if one.task == task.id)
        if chores:
            return chores
        mine = self._part_of_passes(task)
        if mine is None:
            return ()
        types = {one: PRODUCT_TYPES[one] for one in mine.products}
        return tuple(
            (
                one.value,
                ()
                if one in mine.whole
                else tuple(types[key] for key in products_of(one) if key in types),
            )
            for one in LONG_PASSES
            if one in mine.passes
        )

    @staticmethod
    def _record(state: TaskState, hours: QuietHours) -> TaskRecord:
        quiet = not hours.open and state.held > 0 and state.held >= state.waiting
        by = HeldBy.PAUSED if state.paused else HeldBy.QUIET_HOURS if quiet else None
        return record_of(
            Facts(
                on=not state.switched_off,
                held=None if by is None else HeldWork(by=by, opens=hours.starts if quiet else None),
                later=None
                if state.next_run is None or state.waiting
                else Later(at=state.next_run, why=LaterFor.SCHEDULE, said=LATER_SAID),
                running=int(state.running),
                waiting=state.waiting,
                left=Left(queued=state.waiting),
                ends=Ends(unknown=NoEnd.NOT_PRICED),
            )
        )

    async def _held_for_the_benchmark(self, live: Mapping[str, Mapping[str, int]]) -> bool:
        if not any(one.get(JobState.PAUSED.value, 0) for one in live.values()):
            return False
        return await self._queue.held_by_exclusive()

    def _put_aside(
        self,
        task: ScheduledTask,
        live: Mapping[str, Mapping[str, int]],
        carried: Sequence[LiveProducts],
    ) -> bool:
        products = set(self._products.get(task.id, ()))
        return any(
            live.get(one, {}).get(JobState.PAUSED.value, 0) for one in self._types_counted(task)
        ) or any(line.state is JobState.PAUSED and products & {*line.products} for line in carried)

    def _paused(
        self, task: ScheduledTask, pause: Pause, live: Mapping[str, Mapping[str, int]]
    ) -> bool:
        types = self.governed(task)
        rows = [(one, ()) for one in types if any(live.get(one, {}).values())]
        going = any(live.get(one, {}).get(JobState.RUNNING.value, 0) for one in types)
        return not going and pause.covers(types, rows)

    def _part_of_passes(self, task: ScheduledTask) -> _PartOfPasses | None:
        products = [one for one in self._products.get(task.id, ()) if one in PRODUCT_FAMILIES]
        if products:
            passes = {PRODUCT_FAMILIES[one] for one in products}
            whole = {one for one in passes if set(products_of(one)) <= set(products)}
        else:
            passes = whole = {family_of(task.job_type or "")} & set(LONG_PASSES)
            if not passes:
                return None
        return _PartOfPasses(
            products=tuple(products),
            whole=frozenset(whole),
            passes=frozenset(passes),
        )

    def _types_counted(self, task: ScheduledTask) -> tuple[str, ...]:
        types = self.governed(task)
        if task.id in self._products:
            making = [PRODUCT_TYPES[one] for one in self._products[task.id] if one in PRODUCT_TYPES]
            return tuple(
                one for one in dict.fromkeys([*types, *making]) if one not in self._carriers
            )
        return types

    async def _last_dry_runs(self) -> tuple[dict[str, LastRun], set[str]]:
        if not self._planners:
            return {}, set()
        found: dict[str, LastRun] = {}
        going: set[str] = set()
        for job in await self._queue.newest_of(TASK_DRY_RUN, limit=DRY_RUNS_READ):
            task_id = str(job.payload.get("task") or "")
            if job.state in CANCELABLE_STATES:
                going.add(task_id)
            if task_id in found or job.state not in _DRY_RUN_ENDED:
                continue
            report = None if job.state is JobState.FAILED else DryReport.of_note(job.note)
            said = (
                (None if job.error is None else in_plain_words(job.error))
                if job.state is JobState.FAILED
                else job.note
            )
            found[task_id] = LastRun(
                ended_at=job.updated_at,
                outcome=_DRY_RUN_ENDED[job.state],
                seconds=None if job.started_at is None else max(0, job.updated_at - job.started_at),
                said=report.said if report is not None else said,
                report=report,
            )
        return found, going

    def parts_of(self, task_id: str) -> TaskParts:
        return self._parts.get(task_id, TaskParts())

    def rehearses(self, task_id: str) -> bool:
        return task_id in self._planners

    async def folders(self) -> list[TaskPart]:
        return [] if self._folders is None else await self._folders()

    async def selection(
        self, task_id: str, parts: Sequence[str] | None, locations: Sequence[str] | None
    ) -> Selection:
        if get_schedule(task_id) is None:
            raise UnknownTask(task_id)
        if parts is None and locations is None:
            return EVERYTHING
        folders = [one.key for one in await self.folders()] if locations is not None else []
        return narrowed(self.parts_of(task_id), parts, locations, folders)

    async def described(self, task_id: str, only: Selection) -> str | None:
        if only.whole:
            return None
        declared = self.parts_of(task_id)
        named = [one.label for one in declared.subtasks if only.parts and one.key in only.parts]
        if only.locations:
            by_key = {one.key: one.label for one in await self.folders()}
            named += [by_key.get(one, one) for one in only.locations]
        return ", ".join(named) or None

    async def rehearse(self, task_id: str, only: Selection, user_id: str | None) -> DryReport:
        task = get_schedule(task_id)
        planner = self._planners.get(task_id)
        if task is None or planner is None:
            raise UnknownTask(task_id)
        viewer = None
        if user_id is not None and self._viewer_for is not None:
            viewer = await self._viewer_for(user_id)
        if viewer is None:
            raise TaskRefused("The person who started this dry run doesn't exist anymore.")
        title = task.title
        if only.locations is not None:
            folders = {one.key: one.label for one in await self.folders()}
            try:
                narrowed(self.parts_of(task_id), None, only.locations, list(folders))
            except NotAPart as refused:
                raise TaskRefused(str(refused)) from refused
            title += " for " + ", ".join(folders[one] for one in only.locations)
        plan = await planner(only, viewer)
        return plan.reported(title)

    def _next(
        self,
        task: ScheduledTask,
        values: Mapping[str, Any],
        quiet: QuietHours,
        holding: int,
        moment: int | None,
    ) -> int | None:
        if not task.is_on(values):
            return None
        if task.every is not None and task.job_type is not None:
            if moment is None:
                return None
            if task.when(values) == WHEN_QUIET and not quiet.open:
                return max(moment, quiet.opens_at)
            return moment
        if task.when(values) == WHEN_QUIET and holding > 0:
            return int(self._now()) if quiet.open else quiet.opens_at
        return None

    async def _lasts(
        self, tasks: Sequence[ScheduledTask], viewer: Viewer
    ) -> dict[str, LastRun | None]:
        by_products: list[tuple[ScheduledTask, Sequence[str], Family]] = []
        one_job: list[ScheduledTask] = []
        lasts: dict[str, LastRun | None] = {}
        lines = await latest_events_of_entities(
            self._db, viewer, "run", [task.id for task in tasks if task.records_runs]
        )
        for task in tasks:
            products = self._products.get(task.id)
            if task.records_runs:
                lasts[task.id] = _last_line(lines.get(task.id))
                continue
            assert task.job_type is not None  # noqa: S101
            family = family_of(task.job_type)
            if products and self._ledger is not None:
                by_products.append((task, products, family))
            elif family not in LONG_PASSES:
                one_job.append(task)
            elif self._ledger is not None:
                lasts[task.id] = _last_of(await self._ledger.last_run(family))
            else:
                lasts[task.id] = None
        if by_products and self._ledger is not None:
            runs = await self._ledger.last_runs_for([(p, f) for _t, p, f in by_products])
            for (task, makes, _family), run in zip(by_products, runs, strict=True):
                lasts[task.id] = _last_of(run, makes)
        finished = await self._queue.last_finished_runs(
            sorted({task.job_type for task in one_job if task.job_type is not None})
        )
        for task in one_job:
            lasts[task.id] = _last_job_of(finished.get(task.job_type or ""))
        return lasts

    def _open_run(self, task: ScheduledTask) -> Run | None:
        ledger = self._ledger
        if ledger is None or task.records_runs or task.job_type is None:
            return None
        if products := set(self._products.get(task.id, ())):
            opened = (ledger.open_run(family) for family in LONG_PASSES)
            return next(
                (run for run in opened if run is not None and products & run.made_for), None
            )
        family = family_of(task.job_type)
        return ledger.open_run(family) if family in LONG_PASSES else None

    def _ended(self, run: Run) -> int | None:
        return None if self._ledger is None else self._ledger.nothing_left_since(run.family)

    async def run(
        self,
        task_id: str,
        *,
        at: str,
        viewer: Viewer,
        only: Selection = EVERYTHING,
        dry: bool = False,
    ) -> tuple[list[str], int | None]:
        task = get_schedule(task_id)
        if task is None:
            raise UnknownTask(task_id)
        if at not in (AT_NOW, AT_QUIET):
            raise ValueError("at is now or quiet")
        if dry:
            return [await self._queue_dry_run(task_id, only, viewer)], None
        starter = self._starters.get(task.id)
        if starter is not None and (task.needs_starter or not only.whole):
            ids = await starter(at, viewer, only)
        else:
            assert task.job_type is not None  # noqa: S101
            ids = [
                await self._queue.enqueue(
                    task.job_type,
                    dict(task.payload),
                    requested_by=viewer.id,
                    at=at,
                    dedupe=task.every is None,
                )
            ]
        starts: int | None = None
        if at == AT_QUIET and await self._any_waits_for_quiet_hours(ids):
            quiet = await self.quiet_hours()
            starts = int(self._now()) if quiet.open else quiet.opens_at
        log.info("tasks.run", task=task.id, at=at, queued=len(ids))
        return ids, starts

    async def _queue_dry_run(self, task_id: str, only: Selection, viewer: Viewer) -> str:
        if task_id not in self._planners:
            raise TaskRefused("This task doesn't have a dry run.")
        payload: dict[str, Any] = {"task": task_id}
        if only.parts is not None:
            payload["parts"] = list(only.parts)
        if only.locations is not None:
            payload["locations"] = list(only.locations)
        return await self._queue.enqueue(
            TASK_DRY_RUN,
            payload,
            requested_by=viewer.id,
            at=AT_NOW,
            dedupe=True,
            max_attempts=1,
        )

    async def benchmark_first(self, ids: Sequence[str]) -> bool:
        if self._measured is None:
            return False
        rows = [await self._queue.get(job_id) for job_id in ids]
        if not any(row is not None and row.type in self._carriers for row in rows):
            return False
        return not await self._measured()

    async def any_paused(self, ids: Sequence[str], pause: Pause) -> bool:
        for job_id in ids:
            row = await self._queue.get(job_id)
            if row is None or row.state is not JobState.QUEUED:
                continue
            products = (row.payload or {}).get("products")
            made = [str(one) for one in products] if isinstance(products, list) else []
            if pause.holds(row.type, made):
                return True
        return False

    async def _any_waits_for_quiet_hours(self, ids: list[str]) -> bool:
        hold = await self.quiet_hold()
        for job_id in ids:
            row = await self._queue.get(job_id)
            if row is None or row.state is not JobState.QUEUED:
                continue
            if row.timing == AT_QUIET or (row.timing is None and row.type in hold.types):
                return True
        return False


@dataclass(frozen=True, slots=True)
class _Work:
    waiting: int
    held: int
    holding: int
    running: bool


_NOT_STARTED = (JobState.QUEUED.value, JobState.BLOCKED.value)


def _work_of(
    types: Sequence[str],
    products: Sequence[str],
    *,
    live: Mapping[str, Mapping[str, int]],
    held: Mapping[str, int],
    held_waiting: Mapping[str, int],
    carried: Sequence[LiveProducts],
) -> _Work:
    waiting = sum(live.get(one, {}).get(state, 0) for one in types for state in _NOT_STARTED)
    running = any(live.get(one, {}).get(JobState.RUNNING.value, 0) for one in types)
    held_now = sum(held_waiting.get(one, 0) for one in types)
    holding = sum(held.get(one, 0) for one in types)
    wanted = set(products)
    for line in carried if wanted else ():
        if not wanted.intersection(line.products):
            continue
        if line.state is JobState.RUNNING:
            running = True
            holding += line.count if line.quiet else 0
        elif line.state.value in _NOT_STARTED:
            waiting += line.count
            if line.quiet and line.state is JobState.QUEUED:
                held_now += line.count
                holding += line.count
    return _Work(waiting=waiting, held=held_now, holding=holding, running=running)


_DRY_RUN_ENDED = {
    JobState.DONE: "done",
    JobState.FAILED: "failed",
    JobState.CANCELED: "canceled",
}

SERVICE: Part[TasksService] = Part("tasks")
