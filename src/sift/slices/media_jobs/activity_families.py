# SPDX-License-Identifier: AGPL-3.0-or-later
"""The long passes' rows on Activity: each family's work, time left and why it waits."""

from __future__ import annotations

import math
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial

from sift.kernel.jobs import (
    CANCELABLE_STATES,
    JobQueue,
    JobState,
    WorkerPool,
    registered_families,
    registered_product_carriers,
)
from sift.kernel.jobs.families import (
    CHECKS,
    FAMILY_LABELS,
    LONG_PASSES,
    PRODUCT_FAMILIES,
    PRODUCT_TYPES,
    Family,
)
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.ledger import Estimate, Ledger
from sift.kernel.jobs.queue import LiveProducts, LiveWork
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.schedules import LaterFor
from sift.kernel.jobs.switchboard import Readiness, Switch, Switchboard
from sift.kernel.jobs.task_state import (
    Failed,
    HeldBy,
    HeldWork,
    LastRun,
    NoEnd,
)
from sift.slices.media_jobs.activity_records import made_elsewhere, recorded
from sift.slices.media_jobs.activity_waits import LATER_WORDS as LATER_WORDS
from sift.slices.media_jobs.activity_waits import NO_ROOM as NO_ROOM
from sift.slices.media_jobs.activity_waits import NOTHING_WAITING as NOTHING_WAITING
from sift.slices.media_jobs.activity_waits import (
    PAUSED_FOR_THE_BENCHMARK as PAUSED_FOR_THE_BENCHMARK,
)
from sift.slices.media_jobs.activity_waits import PAUSED_FOR_THE_CHECK as PAUSED_FOR_THE_CHECK
from sift.slices.media_jobs.activity_waits import WAITING_FOR_FOLDER as WAITING_FOR_FOLDER
from sift.slices.media_jobs.activity_waits import WAITING_FOR_FOLDERS as WAITING_FOR_FOLDERS
from sift.slices.media_jobs.activity_waits import WAITING_FOR_NAMED as WAITING_FOR_NAMED
from sift.slices.media_jobs.activity_waits import WAITING_FOR_PASSES as WAITING_FOR_PASSES
from sift.slices.media_jobs.activity_waits import WAITING_FOR_QUIET_HOURS as WAITING_FOR_QUIET_HOURS
from sift.slices.media_jobs.activity_waits import WAITING_FOR_WINDOW as WAITING_FOR_WINDOW
from sift.slices.media_jobs.activity_waits import WAITING_FOR_WINDOW_AT as WAITING_FOR_WINDOW_AT
from sift.slices.media_jobs.activity_waits import Away as Away
from sift.slices.media_jobs.activity_waits import _held_by as _held_by
from sift.slices.media_jobs.activity_waits import held_words as held_words
from sift.slices.media_jobs.activity_waits import later_of as later_of
from sift.slices.media_jobs.activity_waits import over_folders as over_folders
from sift.slices.media_jobs.activity_wire import KindOfWork, Later, NamedFolder, PartOfWork
from sift.slices.media_jobs.parked_work import less_the_parked, with_a_turn, with_the_parked
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.pooled import FIRST_FILES, RAN_WITHIN, Priced, priced_together, say
from sift.slices.media_jobs.pooled import LAST_RAN as _RAN
from sift.slices.media_jobs.presses import Presses
from sift.slices.media_jobs.router_controls import (
    part_line,
    parts_off,
    paused_parts,
    runs,
    switched_off,
)
from sift.slices.media_jobs.work_coming import less_standing, with_unread

AFTER_THE_BENCHMARK = "Waits until the benchmark's done."
_HOLD: dict[str, object] = {
    "time_unknown": AFTER_THE_BENCHMARK,
    "no_end": None,
    "pace": None,
}
#: What the Scan row and every pass after it say in place of a time before the first count of
#: what each has left lands, and while a folder is uncounted.
CALCULATING_THE_COUNT = "Calculating: counting the files in your library"
_CALCULATING: dict[str, object] = {
    "quick_seconds": None,
    "slow_seconds": None,
    "time_unknown": CALCULATING_THE_COUNT,
    "no_end": NoEnd.COUNTING,
}


async def _held_for_quiet_hours(board: Switchboard, queue: JobQueue | None) -> Mapping[str, int]:
    """What quiet hours hold back now, by job type, read once for the page; nothing while they are on."""
    hold = await board.quiet_hold()
    if queue is None or hold.open:
        return {}
    return await queue.held_by_type(hold.types)


def _running_together(
    pool: WorkerPool | None,
    job_types: Sequence[str],
    work: Mapping[str, KindOfWork] | None = None,
) -> int:
    """How many workers this family can occupy: the caps of its types with work added (all of them
    with none), held under the pool's count; one with no pool."""
    if pool is None:
        return 1
    workers = pool.concurrency
    limits = pool.limits
    with_work = [
        one
        for one in job_types
        if work is not None
        and (found := work.get(one)) is not None
        and (found.outstanding > 0 or (found.waiting or 0) > 0)
    ]
    using = with_work or job_types
    return max(1, min(workers, sum(limits.get(job_type, workers) for job_type in using)))


def _held(pool: WorkerPool | None, job_types: Sequence[str]) -> bool:
    """Whether every one of these types is capped at nothing now: held for the night, not idle."""
    if pool is None or not job_types:
        return False
    limits = pool.limits
    return all(limits.get(job_type, 1) == 0 for job_type in job_types)


def _counted(
    types: Sequence[str],
    work: Mapping[str, KindOfWork],
    carriers: Collection[str],
    *,
    left: float,
    outstanding: int,
) -> tuple[float, float, int, int, list[PartOfWork], int]:
    """A family's own kinds added to what its carriers brought: `(left, counted_left, done, total,
    parts, outstanding)`, where `counted_left` is the library's share of `left`."""
    counted_left = 0.0
    done = 0
    total = 0
    parts: list[PartOfWork] = []
    for job_type in types:
        kind = work.get(job_type)
        if kind is None or job_type in carriers:
            # A carrier's work went above, to the families of the products its tasks name.
            continue
        if job_type in CHECKS:
            outstanding += kind.outstanding
            continue
        here = kind.waiting if kind.waiting is not None else kind.left_units
        left += here
        counted_left += here
        outstanding += kind.outstanding
        # From the library: a kind with no total adds nothing, so a queued run cannot swell it.
        if kind.total is not None:
            done += kind.done
            total += kind.total
            parts.append(part_line(job_type, min(kind.done, kind.total), kind.total))
    return left, counted_left, done, total, parts, outstanding


async def _switched_on(
    board: Switchboard, types: Sequence[str], switches: Mapping[str, Switch]
) -> bool:
    """One switch for the family, reported only where every switched type agrees; on otherwise.
    A When is not a switch: a task only a press runs is on."""
    switched = [job_type for job_type in sorted(types) if job_type in switches]
    distinct = {switches[job_type].key for job_type in switched}
    return True if len(distinct) != 1 else not await board.switched_off(switched[0])


def _held_for_quiet(
    own: Sequence[str],
    *,
    outstanding: int,
    carried: int,
    states: Mapping[str, Mapping[str, int]] | None,
    held_rows: Mapping[str, int],
) -> bool:
    """Held for quiet hours: work outstanding, none of it running, and every job of it held,
    `carried` those of a coordinator's tasks (`_carried_and_held`)."""
    return (
        outstanding > 0
        and not any((states or {}).get(one, {}).get(JobState.RUNNING.value, 0) for one in own)
        and carried + sum(int(held_rows.get(one, 0)) for one in own) >= outstanding
    )


def _carried_and_held(reads: _Reads, family: Family) -> int:
    """This family's tasks of the carriers whose every live task quiet hours hold."""
    live: dict[str, int] = {}
    for line in reads.lines:
        live[line.type] = live.get(line.type, 0) + line.count
    return sum(
        line.count
        for line in reads.lines
        if reads.held_rows.get(line.type, 0) >= live[line.type]
        and any(PRODUCT_FAMILIES.get(key) is family for key in line.products)
    )


async def _families(
    work: Mapping[str, KindOfWork],
    ledger: Ledger | None,
    board: Switchboard,
    pool: WorkerPool | None = None,
    queue: JobQueue | None = None,
    states: Mapping[str, Mapping[str, int]] | None = None,
    held: Mapping[str, int] | None = None,
    kinds: Mapping[str, Mapping[str, float]] | None = None,
    standing: Mapping[str, int] | None = None,
    arriving: Mapping[str, Mapping[str, float]] | None = None,
    presses: Mapping[Family, Presses] | None = None,
    live: Sequence[LiveWork] | None = None,
    unread: FilesToRead | None = None,
    recount: float | None = None,
    ended: Collection[str] | None = None,
    pace: str | None = None,
    benchmark: bool = False,
    checking: bool = False,
    pool_bound: bool = True,
    known: bool = True,
    put_off: Mapping[str, Sequence[Away]] | None = None,
    coming: Mapping[str, int] | None = None,
    lasts: Mapping[str, LastRun] | None = None,
    failed: Mapping[str, Failed] | None = None,
) -> dict[str, FamilyOfWork]:
    """The long passes, each with its estimate, its reason and what it may do. `presses` alone
    describe a family whose live work is theirs; `unread` is what the walks have still to read;
    `put_off` each type's rows put off to later; `ended` the types a task of which has ended since
    the count, all where not said. Until `known`, no count has landed: every row is calculating."""
    lines = with_a_turn(every := await _carrier_lines(queue, live))
    work, kinds, arriving = _with_the_unread(less_the_parked(work, states), kinds, arriving, unread)
    reads = _Reads(
        work=work,
        ledger=ledger,
        board=board,
        pool=pool,
        states=states,
        kinds=kinds,
        presses=presses,
        switches=board.switches(),
        readiness=await board.readiness(),
        carried=await _carried(work, queue, lines),
        lines=lines,
        carriers=registered_product_carriers(),
        held_rows=held if held is not None else await _held_for_quiet_hours(board, queue),
        benchmark=benchmark,
        checking=checking,
        room=await board.room(),
        standing=standing or {},
        arriving=arriving or {},
        lasts=lasts or {},
        failed=failed or {},
        settling=ended or () if recount is not None else (),
    )
    answer, alone, standing_by_type = await _rows(_job_types_by_family(), reads)
    answer = with_the_parked(answer, every, states, reads.readiness)
    own = {key: one.outstanding for key, one in answer.items()}
    since = _ended_since(answer, recount, ended)
    answer = ending(pictured_in_the_read(answer, alone), since, ledger, alone)
    figures: dict[str, Priced] = {}
    answer = not_running(answer if known else _uncounted(answer), pool, put_off or {}, ledger)
    if known and ledger is not None and pool is not None:
        work, kinds = less_standing(work, kinds, standing_by_type, reads.arriving)
        answer = await priced_together(
            answer,
            work,
            kinds,
            ledger,
            pool.concurrency,
            pool_bound,
            alone,
            counting=_counting(unread),
            figures=figures,
            unread=unread,
            recount=recount,
            carried=await made_elsewhere(reads, work, unread),
        )
    answer = await _told(answer, alone, unread, pace, ledger, figures)
    return recorded(_held_by_the_benchmark(answer), reads, own, coming or {}, unread, since)


def _uncounted(answer: Mapping[str, FamilyOfWork]) -> dict[str, FamilyOfWork]:
    return {key: one.model_copy(update=_CALCULATING) for key, one in answer.items()}


def _ended_since(
    answer: Mapping[str, FamilyOfWork], recount: float | None, ended: Collection[str] | None
) -> set[str]:
    """The rows a task of which has ended since what they have left was counted."""
    if recount is None:
        return set()
    return {key for key, one in answer.items() if ended is None or {*ended} & {*one.types}}


def _with_the_unread(
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]] | None,
    arriving: Mapping[str, Mapping[str, float]] | None,
    unread: FilesToRead | None,
) -> tuple[
    Mapping[str, KindOfWork], Mapping[str, Mapping[str, float]], Mapping[str, Mapping[str, float]]
]:
    """The work, its mix and what is on its way, with the walks' files not taken in yet."""
    kinds, arriving = kinds or {}, arriving or {}
    if unread is None:
        return work, kinds, arriving
    return *with_unread(work, kinds, unread), with_unread(work, arriving, unread)[1]


async def _told(
    answer: dict[str, FamilyOfWork],
    alone: Collection[str],
    unread: FilesToRead | None,
    pace: str | None,
    ledger: Ledger | None,
    figures: Mapping[str, Priced],
) -> dict[str, FamilyOfWork]:
    """The rows as the screen says them, after every rule that moves a time, and said in the log:
    the time the watcher reads is the one scored."""
    answer = not_before_the_read(answer, alone, listing=_listing_again(unread))
    answer = _no_time_while_paused(not_known_yet(answer, counting=_counting(unread), pace=pace))
    if ledger is not None:
        await say(answer, ledger, figures)
    return answer


def _held_by_the_benchmark(answer: Mapping[str, FamilyOfWork]) -> dict[str, FamilyOfWork]:
    return {
        key: one.model_copy(update=_HOLD) if one.reason == PAUSED_FOR_THE_BENCHMARK else one
        for key, one in answer.items()
    }


def _no_time_while_paused(answer: Mapping[str, FamilyOfWork]) -> dict[str, FamilyOfWork]:
    """A paused pass says no time: nothing counts down to one until its Resume, nor while the
    database is checked."""
    return {
        key: one.model_copy(update=_NOT_RUNNING)
        if one.paused or one.reason == PAUSED_FOR_THE_CHECK
        else one
        for key, one in answer.items()
    }


async def _rows(
    grouped: Mapping[Family, list[str]], reads: _Reads
) -> tuple[dict[str, FamilyOfWork], set[str], dict[str, int]]:
    """Each long pass's row unpriced, the passes the presses alone describe, and by type the files
    waiting for their task's own run in the passes only arriving files run."""
    answer: dict[str, FamilyOfWork] = {}
    alone: set[str] = set()
    standing_by_type: dict[str, int] = {}
    for family, types in grouped.items():
        answer[family.value], by_presses_alone, standing = await _family(family, types, reads)
        if standing > 0:
            standing_by_type |= {one: reads.standing.get(one, 0) for one in types}
        if by_presses_alone:
            alone.add(family.value)
    return answer, alone, standing_by_type


def _job_types_by_family() -> dict[Family, list[str]]:
    """Each long pass's registered job types and its `CHECKS`, every long pass named even with
    none."""
    grouped: dict[Family, list[str]] = {family: [] for family in LONG_PASSES}
    for job_type, registered in registered_families().items():
        family = CHECKS.get(job_type, registered)
        if family in grouped:
            grouped[family].append(job_type)
    return grouped


@dataclass(frozen=True, slots=True)
class _Reads:
    """What every family's row is built from, read once for the page."""

    work: Mapping[str, KindOfWork]
    ledger: Ledger | None
    board: Switchboard
    pool: WorkerPool | None
    states: Mapping[str, Mapping[str, int]] | None
    kinds: Mapping[str, Mapping[str, float]] | None
    presses: Mapping[Family, Presses] | None
    switches: Mapping[str, Switch]
    readiness: Mapping[Family, Readiness]
    carried: tuple[dict[Family, float], dict[Family, int], dict[str, Family]]
    carriers: frozenset[str]
    held_rows: Mapping[str, int]
    lines: Sequence[LiveProducts | LiveWork] = ()
    benchmark: bool = False
    checking: bool = False
    room: bool = True
    standing: Mapping[str, int] = field(default_factory=dict)
    arriving: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    lasts: Mapping[str, LastRun] = field(default_factory=dict)
    failed: Mapping[str, Failed] = field(default_factory=dict)
    #: The types a task of which has ended since what they have left was counted.
    settling: Collection[str] = ()


async def _own_work(
    family: Family, types: list[str], reads: _Reads
) -> tuple[list[str], list[str], tuple[float, float, int, int, list[PartOfWork], int]]:
    """The family's sub-tasks switched off, the kinds it is priced by, and its work counted
    without the ones off, whose lines are drawn and counted in nothing."""
    carried_left, carried_outstanding, carried_by = reads.carried
    # A press runs a sub-task that is off as a carrier's tasks: it is under way, not off, and stays
    # so until what the press left is counted.
    pressed = {
        PRODUCT_TYPES[key] for one in reads.lines for key in one.products if key in PRODUCT_TYPES
    } | {*reads.settling}
    off = await switched_off(reads.board, [one for one in types if one not in pressed], reads.work)
    counted_types = [one for one in types if one not in off]
    counted = _counted(
        counted_types,
        reads.work,
        reads.carriers,
        left=carried_left.get(family, 0.0),
        outstanding=carried_outstanding.get(family, 0),
    )
    counted[4].extend(parts_off(off, reads.work))
    # Its own kinds' items, plus a carrier's whose every live task is this family's.
    priced = [one for one in counted_types if one not in {*reads.carriers, *CHECKS}] + [
        one for one, whose in carried_by.items() if whose is family
    ]
    return off, priced, counted


async def _family(
    family: Family, types: list[str], reads: _Reads
) -> tuple[FamilyOfWork, bool, int]:
    """One long pass's row, whether presses alone describe it, and its files waiting for a run."""
    off, priced, (left, counted_left, done, total, parts, outstanding) = await _own_work(
        family, types, reads
    )
    at_once = _running_together(reads.pool, types, reads.work)
    press = None if reads.presses is None else reads.presses.get(family)
    if press is not None:
        press.held = sum(int(reads.held_rows.get(one, 0)) for one in types)
        # A coordinator's live tasks are among the files the library's counts already hold.
        library_left = counted_left if parts else left
        left, done, total, parts = _with_presses(press, library_left, done, total, parts)
    walked = _walked(reads.lines, family)
    alone = outstanding > 0 and not walked and not (press and press.going)
    if press is not None and press.alone:
        estimate, standing = await _of_presses(reads, family, priced, press, at_once), 0
    else:
        estimate, standing = await _estimate(reads, family, priced, left, at_once, alone)
    on = await _switched_on(reads.board, types, reads.switches)
    state = reads.readiness.get(family, Readiness(ready=True))
    # A coordinator's cap is its press's, not the family's window: "held" asks of its own types.
    own = [one for one in types if one not in reads.carriers]
    running = _running(reads, family, types)
    held_by = partial(
        _held_for_quiet,
        own,
        outstanding=outstanding,
        carried=_carried_and_held(reads, family),
        states=reads.states,
    )
    pause = Pause() if reads.pool is None else reads.pool.holding.pause
    paused = pause.covers(types, _live(reads, family, types))
    parts = paused_parts(pause, parts)
    at_rest = outstanding > 0 and not running
    held = _held_by(
        paused=paused,
        allowed=on and state.ready,
        # Asked only of a held family: the hour is the answer to "held until when".
        window=HeldWork(by=HeldBy.WINDOW, opens=await reads.board.window_opens(family))
        if _held(reads.pool, own)
        else None,
        quiet=held_by(held_rows=reads.held_rows),
        by_check=reads.checking and at_rest,
        by_benchmark=reads.benchmark and at_rest,
        no_room=not reads.room and at_rest,
    )
    done, total, waiting, for_task = _in_files(family, parts, (done, total), left, priced, reads)
    row = FamilyOfWork(
        label=FAMILY_LABELS[family],
        types=sorted(types),
        on=on,
        ready=state.ready,
        part_ready=state.part,
        problem=state.problem,
        # The benchmark's floor before any run of this pass is the least it takes, not a range.
        quick_seconds=None if estimate is None or estimate.floor else estimate.quick_seconds,
        slow_seconds=None if estimate is None or estimate.floor else estimate.slow_seconds,
        sample=0 if estimate is None else estimate.items,
        at_once=at_once,
        outstanding=outstanding,
        waiting=round(left),
        waiting_files=waiting,
        done=min(done, total),
        total=total,
        parts=parts,
        # A run going over the library hands out the files no task is about yet.
        waiting_for_task=0 if walked else for_task,
        handed_out_later=for_task if walked else 0,
        paused=paused,
        held=held,
        reason=_reason(held, up_to_date=on and state.ready and left <= 0 and outstanding == 0),
        task=FAMILY_TASKS.get(family),
        runs=runs(family, [one for one in off if not _wanted(reads.work.get(one))]),
        running=running,
    )
    if press is None or not press.alone:
        return row, False, standing
    return _why_no_time(row, press, left), True, standing


def _wanted(kind: KindOfWork | None) -> bool:
    """Whether files want this work: of one that only waits for a press they do, and it has one."""
    return kind is not None and bool(kind.total)


def _reason(held: HeldWork | None, *, up_to_date: bool) -> str | None:
    """Why the pass is not running, in one sentence, or None while it is or could be."""
    if held is not None:
        return held_words(held)
    return NOTHING_WAITING if up_to_date else None


def _walked(lines: Sequence[LiveProducts | LiveWork], family: Family) -> bool:
    """Whether a run of this pass is going over the library: its page and the tasks it hands out
    name their products. A file's own task on its way in names none, and reaches no other file."""
    return any(
        line.named
        and not getattr(line, "pressed", False)
        and any(PRODUCT_FAMILIES.get(key) is family for key in line.products)
        for line in lines
    )


def _why_no_time(row: FamilyOfWork, press: Presses, left: float) -> FamilyOfWork:
    """The row of presses alone, saying what a time not known yet waits for."""
    if row.reason is not None:
        return row
    if press.weighing:
        # Pressed before its count was kept, and not weighed by its first page: no time yet.
        return row.model_copy(update=_CALCULATING)
    if row.quick_seconds is None and left > 0:
        return row.model_copy(update={"time_unknown": FIRST_FILES, "no_end": NoEnd.FIRST_FILES})
    return row


#: The job type each product's work is counted under: the parts that are made for the same files.
_PRODUCT_PARTS = frozenset(PRODUCT_TYPES.values())


def _left_in(parts: Sequence[PartOfWork]) -> int:
    return sum(part.total - min(part.done, part.total) for part in parts)


def _switch_over(family: Family, counted: Sequence[PartOfWork]) -> list[PartOfWork]:
    """The parts of a Smart Search switch-over, where the row is it: until its last file is
    described, or with no new file waiting for a first description."""
    if family is not Family.SEMANTIC:
        return []
    again = [part for part in counted if part.type not in _PRODUCT_PARTS]
    first = [part for part in counted if part.type in _PRODUCT_PARTS]
    return again if _left_in(again) or not _left_in(first) else []


def files_once(
    family: Family, parts: Sequence[PartOfWork], done: int, total: int
) -> tuple[int, int]:
    """The row's done and total in FILES, each counted once: the parts of a pass are made for the
    same files, so the files are the most any part wants, and a file is done when every part of it
    is (the files left are the most any one part has left). A Smart Search switch-over is a second
    pass over every file already described, so while one is under way the row counts that pass
    alone; its new files still waiting for a first description are their own part's line."""
    counted = [part for part in parts if part.on and part.total > 0]
    if again := _switch_over(family, counted):
        return sum(part.done for part in again), sum(part.total for part in again)
    made = [part for part in counted if part.type in _PRODUCT_PARTS]
    if family is Family.SEMANTIC and made and len(made) != len(counted):
        # The switch-over's own files are all described: what is left is the first descriptions.
        return sum(part.done for part in made), sum(part.total for part in made)
    if len(made) < 2 or len(made) != len(counted):
        return done, total
    files = max(part.total for part in made)
    left = max(part.total - min(part.done, part.total) for part in made)
    return files - left, files


def _in_files(
    family: Family,
    parts: Sequence[PartOfWork],
    counted: tuple[int, int],
    left: float,
    priced: Sequence[str],
    reads: _Reads,
) -> tuple[int, int, int, int]:
    """The row's done, total, files waiting and waiting for their task, each file counted once."""
    return (
        *files_once(family, parts, *counted),
        *files_waiting(family, parts, left, priced, reads.standing),
    )


def files_waiting(
    family: Family,
    parts: Sequence[PartOfWork],
    left: float,
    priced: Sequence[str],
    standing: Mapping[str, int],
) -> tuple[int, int]:
    """What is left, and how much of it waits for its task's own run, in FILES as `files_once`
    counts them: where the parts are made for the same files and are all that is left, the most
    any one part has left and has standing, never the parts added together. Of a switch-over, its
    own files alone, as its total is."""
    counted = [part for part in parts if part.on and part.total > 0]
    if again := _switch_over(family, counted):
        whole = _left_in(again)
        return whole, min(whole, sum(standing.get(part.type, 0) for part in again))
    whole = round(left)
    for_task = round(min(left, sum(standing.get(one, 0) for one in priced)))
    made = [part for part in counted if part.type in _PRODUCT_PARTS]
    lefts = [part.total - min(part.done, part.total) for part in made]
    # Only where the parts are the whole of what is left: a press or a carried task counts its own.
    if (
        family is Family.SEMANTIC
        or len(made) < 2
        or len(made) != len(counted)
        or sum(lefts) != whole
    ):
        return whole, for_task
    files = max(lefts)
    return files, min(files, max(standing.get(part.type, 0) for part in made))


def _running(reads: _Reads, family: Family, types: Sequence[str]) -> int:
    """The pass's tasks running now, a carrier's task with each family its products are of, as its
    waiting tasks are counted."""
    brought = {line.type for line in reads.lines}
    running = sum(
        (reads.states or {}).get(one, {}).get(JobState.RUNNING.value, 0)
        for one in types
        if one not in brought
    )
    for line in reads.lines:
        known = {PRODUCT_FAMILIES[key] for key in line.products if key in PRODUCT_FAMILIES}
        if family in known:
            running += line.running
    return running


def _live(reads: _Reads, family: Family, types: Sequence[str]) -> list[tuple[str, tuple[str, ...]]]:
    """The pass's tasks queued or running, by type and products: its own types' and, of the
    carriers', those that make a product of it."""
    own = [
        (one, ())
        for one in types
        if one not in reads.carriers
        and (kind := reads.work.get(one)) is not None
        and kind.outstanding > 0
    ]
    brought = [
        (line.type, line.products if line.named else ())
        for line in reads.lines
        if any(PRODUCT_FAMILIES.get(key) is family for key in line.products)
    ]
    return [*own, *brought]


async def _estimate(
    reads: _Reads,
    family: Family,
    priced: list[str],
    left: float,
    at_once: int,
    alone: bool,
) -> tuple[Estimate | None, int]:
    """The ledger's estimate of a family's time left, priced kind by kind where a counter can say,
    and the files waiting for their task: while only arriving files run, those are not coming."""
    standing = round(min(left, sum(reads.standing.get(one, 0) for one in priced))) if alone else 0
    kinds = reads.arriving if standing else (reads.kinds or {})
    mix: dict[str, float] = {}
    for job_type in priced:
        for media_kind, n in kinds.get(job_type, {}).items():
            mix[media_kind] = mix.get(media_kind, 0.0) + n
    if reads.ledger is None:
        return None, standing
    found = await reads.ledger.estimate(
        family, priced, left=left - standing, at_once=at_once, kinds=mix or None
    )
    return found, standing


async def _of_presses(
    reads: _Reads, family: Family, priced: list[str], press: Presses, at_once: int
) -> Estimate | None:
    """The time left on presses alone: the files they have left, at what their own tasks cost. A
    product a file lacks is not a file, and a thumbnail alone costs no such task."""
    if reads.ledger is None or press.weighing:
        return None
    return await reads.ledger.estimate(
        family,
        priced,
        left=press.files_left,
        at_once=at_once,
        tasks=press.tasks,
        since=press.since,
    )


def _with_presses(
    press: Presses, library_left: float, done: int, total: int, parts: list[PartOfWork]
) -> tuple[float, int, int, list[PartOfWork]]:
    """A family's left, done, total and lines with the runs over some files: alone, those runs are
    the row; beside the library's work they are among the files it counts, all but those of work
    that is turned off, which it counts none of."""
    if not press.alone:
        lines = []
        for part in parts:
            got, of = press.parts.get(part.type, (0, 0)) if part.total == 0 else (0, 0)
            lines.append(
                part.model_copy(update={"done": part.done + got, "total": part.total + of})
            )
            library_left, done, total = library_left + of - got, done + got, total + of
        return library_left, done, total, lines
    tallies = {job_type: list(counted) for job_type, counted in press.parts.items()}
    for job_type in {*press.folders_done, *press.folders_total}:
        made = press.folders_done.get(job_type, 0)
        tally = tallies.setdefault(job_type, [0, 0])
        tally[0] += made
        tally[1] += max(made, press.folders_total.get(job_type, 0))
    order = {part.type: index for index, part in enumerate(parts)}
    lines = [
        part_line(job_type, min(got, of), of)
        for job_type, (got, of) in sorted(
            tallies.items(), key=lambda one: (order.get(one[0], len(order)), one[0])
        )
        if of > 0
    ]
    return (
        float(press.live + press.folders_left),
        sum(line.done for line in lines),
        sum(line.total for line in lines),
        lines,
    )


def pictured_in_the_read(
    answer: dict[str, FamilyOfWork], alone: Collection[str] = ()
) -> dict[str, FamilyOfWork]:
    """Generate's work arriving from the read counted as Generate running, so the tail of a first
    import does not read "Not started" between one file's pictures and the next file's read."""
    generate = answer.get(Family.GENERATE.value)
    read = answer.get(Family.SCAN.value)
    if generate is None or read is None or read.outstanding <= 0 or generate.waiting <= 0:
        return answer
    # A check of the folders has no file to hand on until it queues a scan of them.
    if read.waiting <= 0:
        return answer
    # A read somebody pressed for files already in the library hands Generate nothing, and a
    # Generate row that is a press over some files is not waiting for the library's read.
    if {Family.SCAN.value, Family.GENERATE.value} & set(alone):
        return answer
    answer[Family.GENERATE.value] = generate.model_copy(
        update={"outstanding": generate.outstanding + read.outstanding}
    )
    return answer


def ending(
    answer: dict[str, FamilyOfWork],
    since: Collection[str],
    ledger: Ledger | None,
    alone: Collection[str] = (),
) -> dict[str, FamilyOfWork]:
    """A pass whose last task has just ended, while the count of what waits is from before it (the
    rows of `since`): still under way, so its time stays until the count lands and says whether any file is left."""
    if ledger is None:
        return answer
    for key in since:
        row = answer[key]
        run = ledger.run_making(Family(key))
        if run is None or run.stopped or row.outstanding > 0 or row.waiting <= 0 or key in alone:
            continue
        answer[key] = row.model_copy(update={"outstanding": 1})
    return answer


#: What a pass that is not running says in place of a time, and which of its words go with it.
_NOT_RUNNING: dict[str, object] = {
    "quick_seconds": None,
    "slow_seconds": None,
    "time_unknown": None,
    "no_end": None,
    "pace": None,
}


def _bringing(answer: Mapping[str, FamilyOfWork], put_off: Mapping[str, Sequence[Away]]) -> bool:
    """Whether the read or its pictures have tasks that are not put off: a file on its way through
    them gets what the later passes make for it on the same trip."""
    return any(
        row.outstanding > sum(len(put_off.get(one, ())) for one in row.types)
        for key in (Family.SCAN.value, Family.GENERATE.value)
        if (row := answer.get(key)) is not None
    )


def not_running(
    answer: dict[str, FamilyOfWork],
    pool: WorkerPool | None,
    put_off: Mapping[str, Sequence[Away]],
    ledger: Ledger | None = None,
) -> dict[str, FamilyOfWork]:
    """A pass with work waiting and none of it running says why in place of a time: every task
    of it put off (a library folder that does not answer), or, with no run of its own begun, the
    passes it is behind in the queue, by name; a worker free for a moment between their tasks does
    not turn the words on and off. A worker that asked for work within the minute and was given
    none says the pass is not behind them, and no pass is named. Neither is In progress, and neither is a time anything counts
    down. A pass whose run has begun keeps its own words between one task and the next."""
    now = time.monotonic()
    _RAN.update((key, now) for key, row in answer.items() if row.running > 0)
    # A holder between two of its tasks still holds, and so does a pass whose run goes on.
    holders = [
        row.label
        for key, row in answer.items()
        if now - _RAN.get(key, -math.inf) < RAN_WITHIN
        or (row.outstanding > 0 and ledger is not None and ledger.open_run(Family(key)) is not None)
    ]
    bringing = _bringing(answer, put_off)
    prints = answer.get(Family.FINGERPRINT.value)
    if prints is not None and bringing:
        answer[Family.FINGERPRINT.value] = prints.model_copy(update={"on_the_way": True})
    for key, row in answer.items():
        if row.outstanding <= 0 or row.running > 0 or row.reason is not None:
            continue
        if not row.on or not row.ready:
            continue
        away = [one for job_type in row.types for one in put_off.get(job_type, ())]
        if row.waiting <= 0 or (bringing and key != Family.SCAN.value):
            # A run asked for after changes finds nothing to do, or the files its pass has left are
            # on their way through the read and its pictures: the pass waits for no change.
            away = [one for one in away if one.why is not LaterFor.SETTLING]
        waiting_for: list[NamedFolder] = []
        later: Later | None = None
        held: HeldWork | None = None
        if away and len(away) >= row.outstanding:
            later = later_of(away)
            said, waiting_for = later.said, later.folders
        elif (
            pool is not None
            and holders
            and not pool.found_nothing_within(RAN_WITHIN)
            and now - _RAN.get(key, -math.inf) >= RAN_WITHIN
            and (ledger is None or ledger.open_run(Family(key)) is None)
        ):
            held = HeldWork(by=HeldBy.OTHER_TASKS, tasks=holders)
            said = held_words(held)
        else:
            continue
        answer[key] = row.model_copy(
            update={
                **_NOT_RUNNING,
                "reason": said,
                "held": held,
                "waiting_for": waiting_for,
                "later": later,
            }
        )
    return answer


#: The passes made from the files the read takes in: none can finish before the read does.
_AFTER_THE_READ = (Family.GENERATE, Family.FINGERPRINT, Family.IDENTIFY, Family.SEMANTIC)


def _counting(unread: FilesToRead | None) -> tuple[Family, ...]:
    """The rows a folder not listed yet leaves without a time: the read's alone where every such
    folder was read before, since the library's own counts hold its files."""
    if unread is None or unread.uncounted <= 0:
        return ()
    if unread.uncounted <= unread.read_before:
        return (Family.SCAN,)
    return (Family.SCAN, *_AFTER_THE_READ)


def _listing_again(unread: FilesToRead | None) -> bool:
    """Whether the read is only listing folders it read before, with no file listed and unread."""
    return _counting(unread) == (Family.SCAN,) and not any(
        unread.by_kind.values() if unread else ()
    )


def not_before_the_read(
    answer: dict[str, FamilyOfWork], alone: Collection[str] = (), *, listing: bool = False
) -> dict[str, FamilyOfWork]:
    """A pass after the read is not done before the read is: at least the read's time. Where the
    read cannot say, neither can it, and it says why the read cannot. A read with files waiting
    and no words of its own (none queued: they are away, so it is not reading them) is no floor,
    nor is one `listing` a folder it read before: the pass keeps its own range."""
    reading = answer.get(Family.SCAN.value)
    if reading is None or reading.waiting <= 0 or Family.SCAN.value in alone:
        return answer
    quick, slow = reading.quick_seconds, reading.slow_seconds
    if (quick is None or slow is None) and (listing or not reading.time_unknown):
        return answer
    for family in _AFTER_THE_READ:
        after = answer.get(family.value)
        if after is None or after.waiting <= 0 or family.value in alone:
            continue
        if after.quick_seconds is None or after.slow_seconds is None:
            continue
        if quick is None or slow is None:
            update: dict[str, object] = {
                "quick_seconds": None,
                "slow_seconds": None,
                "time_unknown": reading.time_unknown,
                "no_end": reading.no_end,
            }
        else:
            update = {
                "quick_seconds": max(after.quick_seconds, quick),
                "slow_seconds": max(after.slow_seconds, slow),
            }
        answer[family.value] = after.model_copy(update=update)
    return answer


def not_known_yet(
    answer: dict[str, FamilyOfWork],
    *,
    counting: Collection[Family],
    pace: str | None = None,
) -> dict[str, FamilyOfWork]:
    """No time on a row still `counting` (`_counting`), and the share that sets the pace on Scan
    and each pass after it with a task running now: one with none running reads nothing from it."""
    for family in (Family.SCAN, *_AFTER_THE_READ) if pace is not None else ():
        row = answer.get(family.value)
        if row is not None and row.running > 0 and row.pace is None:
            answer[family.value] = row.model_copy(update={"pace": pace})
    for family in counting:
        row = answer.get(family.value)
        # A row with words of its own (waiting behind another pass, held) says them, no time.
        if row is not None and row.reason is None:
            answer[family.value] = row.model_copy(update=_CALCULATING)
    return answer


#: The states a job is still to be worked on in, as the queue's summary spells them.
_UNFINISHED_STATES = frozenset(state.value for state in CANCELABLE_STATES)


#: Which task each pass is on Tasks; a test holds every id here to the task registry.
FAMILY_TASKS: dict[Family, str] = {
    Family.SCAN: "scan",
    Family.GENERATE: "generate",
    Family.IDENTIFY: "identify",
    Family.SEMANTIC: "smart-search",
}


async def _carrier_lines(
    queue: JobQueue | None, live: Sequence[LiveWork | LiveProducts] | None
) -> Sequence[LiveProducts | LiveWork]:
    """The product-carrying types' live rows, from `live` where given. Grouped by the queue, so no
    payload is parsed on the event loop for every read of this screen."""
    if queue is None:
        return []
    carriers = registered_product_carriers()
    if live is not None:
        return [line for line in live if line.type in carriers]
    return await queue.live_products(sorted(carriers))


async def _carried(
    work: Mapping[str, KindOfWork],
    queue: JobQueue | None,
    live: Sequence[LiveWork | LiveProducts] | None = None,
) -> tuple[dict[Family, float], dict[Family, int], dict[str, Family]]:
    """What the product-carrying task types have in flight, laid at each product's family, from `live`
    where given."""
    left: dict[Family, float] = {}
    outstanding: dict[Family, int] = {}
    # A carrier whose every live task is ONE family's: that family may price from its items.
    single: dict[str, Family] = {}
    if queue is None:
        return left, outstanding, single
    by_type: dict[str, list[LiveProducts | LiveWork]] = {}
    for line in await _carrier_lines(queue, live):
        by_type.setdefault(line.type, []).append(line)
    for job_type, lines in sorted(by_type.items()):
        kind = work.get(job_type)
        rows = sum(line.count for line in lines)
        units_each = kind.left_units / rows if kind is not None and kind.left_units else 1.0
        seen: set[Family] = set()
        for line in lines:
            families = {PRODUCT_FAMILIES[key] for key in line.products if key in PRODUCT_FAMILIES}
            seen |= families
            for family in families:
                left[family] = left.get(family, 0.0) + units_each * line.count
                outstanding[family] = outstanding.get(family, 0) + line.count
        if len(seen) == 1:
            single[job_type] = next(iter(seen))
    return left, outstanding, single
