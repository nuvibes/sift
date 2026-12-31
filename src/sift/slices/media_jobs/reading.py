# SPDX-License-Identifier: AGPL-3.0-or-later
"""One reading of the queue and the library for every pass and chore: what Activity and Tasks both
print."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Collection, Mapping, Sequence
from functools import partial
from typing import NamedTuple, TypeVar

from sift.kernel.content.library import LibraryStore
from sift.kernel.jobs import (
    MAX_PAGE_SIZE,
    Job,
    JobQueue,
    JobState,
    PutOff,
    WorkAhead,
    WorkerPool,
    WorkKind,
    WorkSummary,
    by_itself_job_types,
    family_of,
    registered_families,
    registered_product_carriers,
    unlisted_job_types,
)
from sift.kernel.jobs.failure_words import in_plain_words, kind_of, retry_helps
from sift.kernel.jobs.families import (
    BACKGROUND,
    LONG_PASSES,
    PRODUCT_TYPES,
    Family,
    pass_of,
    products_of,
)
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import FilesToRead, LiveWork
from sift.kernel.jobs.schedules import get_schedule
from sift.kernel.jobs.task_state import Failed, HeldBy, LastRun, TaskRecord, last_of_pass
from sift.kernel.jobs.work_ahead import Ahead
from sift.kernel.log import timing_hook
from sift.slices.media_jobs.activity_chores import _housekeeping
from sift.slices.media_jobs.activity_families import (
    _UNFINISHED_STATES,
    FAMILY_TASKS,
    _families,
    _held_for_quiet_hours,
)
from sift.slices.media_jobs.activity_records import counted_anew
from sift.slices.media_jobs.activity_waits import Away, over_folders
from sift.slices.media_jobs.activity_wire import Chore, KindOfWork, NamedFolder
from sift.slices.media_jobs.frames_left import VideoLengths
from sift.slices.media_jobs.job_types import PROBE, STEPS_IN
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.presses import read_presses, still_going
from sift.slices.media_jobs.share_pace import _paced_by, _pool_bound

#: The payload key naming the library folder a job is about.
_ROOT_KEY = "root_id"


class _Holds(NamedTuple):
    """What quiet hours hold, what waits for the password, and whether the disk has room."""

    held: Mapping[str, int]
    sealed: dict[str, int]
    room: bool
    away: Mapping[str, Sequence[Away]]


async def _folders_of(
    library: LibraryStore | None, away: Mapping[str, Sequence[PutOff]], names: Mapping[str, str]
) -> dict[str, NamedFolder]:
    """Each library folder a row put off is about, by its root, of those Sift still has."""
    if library is None:
        return {}
    roots = {one.root_id for rows in away.values() for one in rows if one.root_id in names}
    found = {}
    for root_id in filter(None, roots):
        row = await library.root_folder(root_id)
        found[root_id] = NamedFolder(id=None if row is None else row.id, name=names[root_id])
    return found


def _ended_since(counted: Ahead, ledger: Ledger | None) -> set[str]:
    """The kinds of work a job of which has ended since the count, by what it made too: one task of
    a pressed run makes several products, and is counted under none of them."""
    made = set() if ledger is None or counted.settled else ledger.made_since(counted.counted_at)
    return {*counted.ended} | {PRODUCT_TYPES[one] for one in made if one in PRODUCT_TYPES}


async def _families_and_holds(
    queue: JobQueue,
    work: dict[str, KindOfWork],
    ledger: Ledger | None,
    pool: WorkerPool | None,
    listed: dict[str, dict[str, int]],
    counted: Ahead,
    library: LibraryStore | None = None,
    unread: FilesToRead | None = None,
) -> tuple[dict[str, FamilyOfWork], _Holds]:
    """The long passes' rows, with what holds their work back."""
    held = await _held_for_quiet_hours(queue.switchboard, queue)
    sealed = await queue.waiting_for_password()
    presses, live = await read_presses(
        queue, {kind for kind, one in work.items() if one.waiting is not None}
    )
    put_off = await queue.put_off()
    names = {} if library is None else {root.id: root.name for root in await library.roots()}
    failed = await _failed_runs(queue, None if library is None else names.keys())
    away = over_folders(put_off, await _folders_of(library, put_off, names))
    families = await _families(
        work,
        ledger,
        queue.switchboard,
        pool,
        queue,
        listed,
        held=held,
        kinds=counted.by_kind,
        videos=VideoLengths(counted.lengths, counted.lengths_arriving),
        standing=counted.standing,
        arriving=counted.arriving,
        presses=presses,
        live=live,
        unread=unread,
        recount=None if counted.settled else counted.recount_in,
        ended=_ended_since(counted, ledger),
        known=counted.known,
        pace=await _paced_by(library),
        pool_bound=_pool_bound(),
        benchmark=await queue.held_by_exclusive(),
        checking=queue.database_being_checked,
        put_off=away,
        coming=counted.coming,
        lasts={} if ledger is None else await _last_runs(ledger, still_going(live)),
        failed=failed,
    )
    families = counted_anew(families, counted.asked_anew)
    return families, _Holds(held, sealed, await queue.switchboard.room(), away)


def _run_types() -> dict[Family, list[str]]:
    """A pass's run types: its own less each file's work and the carriers, and its task's."""
    left_out = by_itself_job_types() | registered_product_carriers()
    runs: dict[Family, list[str]] = {family: [] for family in LONG_PASSES}
    for job_type, family in registered_families().items():
        if family in runs and job_type not in left_out:
            runs[family].append(job_type)
    for family, task_id in FAMILY_TASKS.items():
        task = get_schedule(task_id)
        if task is not None and task.job_type is not None:
            runs[family].append(task.job_type)
    return runs


def _over(job: Job) -> tuple[str, object]:
    return job.type, (job.payload or {}).get(_ROOT_KEY)


async def _failed_runs(queue: JobQueue, roots: Collection[str] | None = None) -> dict[str, Failed]:
    """Each pass's failed runs a person can still act on, with the newest one's reason in plain
    words: none over a folder gone from `roots`, none a later walk of its folder made good, and no
    restart a later scan of any kind made good."""
    of = {job_type: family for family, types in _run_types().items() for job_type in types}
    failed = (await queue.list(state=JobState.FAILED, among=sorted(of), limit=MAX_PAGE_SIZE)).jobs
    if not failed:
        return {}
    done = (await queue.list(state=JobState.DONE, among=sorted({one.type for one in failed}))).jobs
    # A walk whose folder had gone walked nothing, so it makes no earlier one good.
    done = [one for one in done if one.ending is None]
    ran = {_over(one): one.updated_at for one in reversed(done)}
    walked = {_over(one): one.updated_at for one in reversed(done) if "paths" not in one.payload}
    answer: dict[str, Failed] = {}
    for one in failed:
        root = one.payload.get(_ROOT_KEY)
        restarted = getattr(kind_of(one.error or ""), "name", None) == "restarted"
        if (roots is not None and root is not None and root not in roots) or (
            (ran if restarted else walked).get(_over(one), 0) > one.updated_at
        ):
            continue
        family = of[one.type].value
        error = one.error or ""
        found = answer.get(family)
        # The newest is the first met, and the one the words are of.
        answer[family] = Failed(
            runs=1 + (0 if found is None else found.runs),
            why=in_plain_words(error) if found is None else found.why,
            retry_helps=retry_helps(error) or (found is not None and found.retry_helps),
        )
    return answer


async def _last_runs(ledger: Ledger, live: Collection[LiveWork]) -> dict[str, LastRun]:
    """How each pass's last run ended: of a run shared with others, the part that made its own. An
    open one with none of its work `live` has run, and only waits out a gap for more."""
    waits = {pass_of(family_of(one.type), one.products) for one in live}
    passes = [family for family in LONG_PASSES if family is not Family.SCAN]
    runs = await ledger.last_runs_for([(products_of(family), family) for family in passes])
    found = {Family.SCAN.value: last_of_pass(await ledger.last_run(Family.SCAN))} | {
        family.value: last_of_pass(run, products_of(family))
        for family, run in zip(passes, runs, strict=True)
    }
    for family in set(LONG_PASSES) - waits:
        ended = ledger.nothing_left_since(family)
        if ended is not None:
            just = last_of_pass(ledger.open_run(family), products_of(family), ended)
            found[family.value] = just or found[family.value]
    return {key: last for key, last in found.items() if last is not None}


async def _work_of(
    summary: WorkSummary, work_ahead: WorkAhead, upkeep: frozenset[str]
) -> tuple[dict[str, KindOfWork], Ahead]:
    """Each kind of work's run, from the queue's tally and one count of what the library has left."""
    finished = {
        kind: sum(n for state, n in by_state.items() if state not in _UNFINISHED_STATES)
        for kind, by_state in summary.states.items()
    }
    work_ahead.observe((kind for kind, one in summary.run.items() if one.outstanding > 0), finished)
    # Never waits, a process's first read included: that one is said still counting.
    counted = await work_ahead.counted(wait=False)
    ahead = counted.waiting
    # Every kind either half knows about: a counter with no jobs yet, or jobs with no counter.
    work: dict[str, KindOfWork] = {}
    for kind in (set(summary.run) | set(ahead)) - upkeep:
        one = summary.run.get(kind, WorkKind())
        left = ahead.get(kind)
        if left is None:
            # Nothing in the library counts a walk's files: the queue is all there is.
            work[kind] = KindOfWork(
                done=one.done,
                outstanding=one.outstanding + one.later,
                later=one.later,
                failed=one.failed,
            )
            continue
        # Counted from the library; else from what is left (`run_of`), since the queue's window of
        # finished jobs moves.
        done = counted.done.get(kind)
        work[kind] = KindOfWork(
            done=work_ahead.run_of(
                kind, left=left, done_already=one.done, busy=one.outstanding > 0
            ).done
            if done is None
            else done,
            outstanding=one.outstanding + one.later,
            later=one.later,
            failed=one.failed,
            waiting=left,
            total=None if done is None else done + left,
        )
    return work, counted


async def _timed(name: str, read: Awaitable[_T]) -> _T:
    """One part of the Tasks page's read, timed: a slow one is said at Normal detail."""
    with timing_hook(f"jobs.page.{name}", level="debug", slow_ms=PAGE_PART_SLOW_MS):
        return await read


#: A part of the page's read slower than this is said at Normal detail.
PAGE_PART_SLOW_MS = 250.0

_T = TypeVar("_T")


#: What brings a file that is not a walk.
BRING = ("import", "download")
SCAN = "scan"


async def files_importing(queue: JobQueue, pool: WorkerPool | None) -> tuple[int, str | None]:
    """How many files are being imported: those the scans have still to read, and those read whose
    pictures are not created yet; and which it is, of one. A scan that waits and could not start
    imports nothing now."""
    walks = [one for one, family in registered_families().items() if family is Family.SCAN]
    walks = [one for one in walks if one != PROBE]
    paused = pool is not None and all(pool.holding.pause.holds(one) for one in walks)
    held = paused or await queue.held_by_exclusive()
    return await queue.being_imported(STEPS_IN, bring=BRING, walks=walks, starting=not held)


#: The states a run is not over in.
UNFINISHED = (JobState.RUNNING, JobState.PAUSED, JobState.BLOCKED, JobState.QUEUED)


def left_off() -> tuple[list[str], list[str]]:
    """The kinds the list of runs leaves off, and those it lists only where one failed or was
    pressed."""
    upkeep = unlisted_job_types()
    return sorted(upkeep), sorted((by_itself_job_types() | BACKGROUND) - upkeep)


async def runs_to_finish(queue: JobQueue, families: Mapping[str, int]) -> int:
    """The runs still to finish, of the list's runs by state: a timed task's next is none."""
    placed = await queue.placed_for_later({one for kinds in left_off() for one in kinds})
    return max(0, sum(families.get(state.value, 0) for state in UNFINISHED) - placed)


async def unfinished_now(queue: JobQueue) -> tuple[int, Job | None]:
    """The runs still to finish as the page counts them, and the one there is."""
    upkeep, quiet = left_off()
    listed = partial(queue.list, tops_only=True, leaving_out=upkeep, quiet=quiet)
    by_state = (await listed(limit=1)).by_state
    runs = await runs_to_finish(queue, by_state)
    if runs != 1:
        return runs, None
    going = [state for state in UNFINISHED if by_state.get(state.value)]
    tops = [job for state in going for job in (await listed(folded=state)).jobs]
    # A timed task's next run waits beside it, and is no run to finish.
    due = [job for job in tops if (job.run_after or 0) <= time.time()]
    return runs, due[0] if len(due) == 1 else None


def _with_the_hour(record: TaskRecord, hour: str | None) -> TaskRecord:
    """The record of work held for quiet hours, with when they begin."""
    if record.held is None or record.held.by is not HeldBy.QUIET_HOURS:
        return record
    return record.model_copy(update={"held": record.held.model_copy(update={"opens": hour})})


class TasksRead(NamedTuple):
    """Every pass and chore as one reading of the queue and the library has them."""

    summary: WorkSummary
    work: dict[str, KindOfWork]
    listed: dict[str, dict[str, int]]
    families: dict[str, FamilyOfWork]
    chores: list[Chore]
    sealed: Mapping[str, int]
    importing: tuple[int, str | None]


async def read_the_tasks(
    queue: JobQueue,
    work_ahead: WorkAhead,
    ledger: Ledger | None,
    pool: WorkerPool | None,
    library: LibraryStore | None,
) -> TasksRead:
    """The passes and the chores, each with its record: what Activity and Tasks both print."""
    upkeep = unlisted_job_types()
    summary = await _timed("summary", queue.work_summary())
    # What is still to come, so a bar's total does not climb as a pass queues a page at a time.
    work, counted = await _timed("work", _work_of(summary, work_ahead, upkeep))
    listed = {kind: by_state for kind, by_state in summary.states.items() if kind not in upkeep}
    unread = await _timed("unread", work_ahead.unread_now(counted))
    families, holds = await _timed(
        "families", _families_and_holds(queue, work, ledger, pool, listed, counted, library, unread)
    )
    checking = queue.database_being_checked
    chores = await _timed(
        "housekeeping", _housekeeping(queue, summary, ledger, pool, *holds, checking=checking)
    )
    hour = (await queue.switchboard.quiet_hold()).hour
    for one in families.values():
        one.record = _with_the_hour(one.record, hour)
    for chore in chores:
        chore.record = _with_the_hour(chore.record, hour)
    importing = await _timed("importing", files_importing(queue, pool))
    return TasksRead(summary, work, listed, families, chores, holds.sealed, importing)
