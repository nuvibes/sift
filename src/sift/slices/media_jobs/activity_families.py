# SPDX-License-Identifier: AGPL-3.0-or-later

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
from sift.slices.media_jobs.activity_records import ESTIMATING_THE_COUNT, priced_rows, recorded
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
from sift.slices.media_jobs.frames_left import VideoLengths
from sift.slices.media_jobs.parked_work import less_the_parked, with_a_turn, with_the_parked
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.pooled import FIRST_FILES, RAN_WITHIN, Priced, say
from sift.slices.media_jobs.pooled import LAST_RAN as _RAN
from sift.slices.media_jobs.presses import Presses
from sift.slices.media_jobs.router_controls import (
    part_line,
    parts_off,
    paused_parts,
    runs,
    switched_off,
)
from sift.slices.media_jobs.work_coming import with_unread

AFTER_THE_BENCHMARK = "Waiting for the benchmark to finish."
_HOLD: dict[str, object] = {
    "time_unknown": AFTER_THE_BENCHMARK,
    "no_end": None,
    "pace": None,
}
_ESTIMATING: dict[str, object] = {
    "quick_seconds": None,
    "slow_seconds": None,
    "time_unknown": ESTIMATING_THE_COUNT,
    "no_end": NoEnd.COUNTING,
}


async def _held_for_quiet_hours(board: Switchboard, queue: JobQueue | None) -> Mapping[str, int]:
    hold = await board.quiet_hold()
    if queue is None or hold.open:
        return {}
    return await queue.held_by_type(hold.types)


def _running_together(
    pool: WorkerPool | None,
    job_types: Sequence[str],
    work: Mapping[str, KindOfWork] | None = None,
) -> int:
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
    counted_left = 0.0
    done = 0
    total = 0
    parts: list[PartOfWork] = []
    for job_type in types:
        kind = work.get(job_type)
        if kind is None or job_type in carriers:
            continue
        if job_type in CHECKS:
            outstanding += kind.outstanding
            continue
        here = kind.waiting if kind.waiting is not None else kind.left_units
        left += here
        counted_left += here
        outstanding += kind.outstanding
        if kind.total is not None:
            done += kind.done
            total += kind.total
            parts.append(part_line(job_type, min(kind.done, kind.total), kind.total))
    return left, counted_left, done, total, parts, outstanding


async def _switched_on(
    board: Switchboard, types: Sequence[str], switches: Mapping[str, Switch]
) -> bool:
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
    return (
        outstanding > 0
        and not any((states or {}).get(one, {}).get(JobState.RUNNING.value, 0) for one in own)
        and carried + sum(int(held_rows.get(one, 0)) for one in own) >= outstanding
    )


def _carried_and_held(reads: _Reads, family: Family) -> int:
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
    videos: VideoLengths | None = None,
) -> dict[str, FamilyOfWork]:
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
    if known:
        price = partial(priced_rows, unread=unread, recount=recount, pool_bound=pool_bound)
        price = partial(price, counting=_counting(unread))
        lengths = (videos or VideoLengths({}, {})).where(standing_by_type)
        answer = await price(answer, reads, alone, standing_by_type, lengths, figures)
    answer = await _told(answer, alone, unread, pace, ledger, figures)
    return recorded(_held_by_the_benchmark(answer), reads, own, coming or {}, unread, since)


def _uncounted(answer: Mapping[str, FamilyOfWork]) -> dict[str, FamilyOfWork]:
    return {key: one.model_copy(update=_ESTIMATING) for key, one in answer.items()}


def _ended_since(
    answer: Mapping[str, FamilyOfWork], recount: float | None, ended: Collection[str] | None
) -> set[str]:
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
    return {
        key: one.model_copy(update=_NOT_RUNNING)
        if one.paused or one.reason == PAUSED_FOR_THE_CHECK
        else one
        for key, one in answer.items()
    }


async def _rows(
    grouped: Mapping[Family, list[str]], reads: _Reads
) -> tuple[dict[str, FamilyOfWork], set[str], dict[str, int]]:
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
    grouped: dict[Family, list[str]] = {family: [] for family in LONG_PASSES}
    for job_type, registered in registered_families().items():
        family = CHECKS.get(job_type, registered)
        if family in grouped:
            grouped[family].append(job_type)
    return grouped


@dataclass(frozen=True, slots=True)
class _Reads:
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
    settling: Collection[str] = ()


async def _own_work(
    family: Family, types: list[str], reads: _Reads
) -> tuple[list[str], list[str], tuple[float, float, int, int, list[PartOfWork], int]]:
    carried_left, carried_outstanding, carried_by = reads.carried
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
    priced = [one for one in counted_types if one not in {*reads.carriers, *CHECKS}] + [
        one for one, whose in carried_by.items() if whose is family
    ]
    return off, priced, counted


async def _family(
    family: Family, types: list[str], reads: _Reads
) -> tuple[FamilyOfWork, bool, int]:
    off, priced, (left, counted_left, done, total, parts, outstanding) = await _own_work(
        family, types, reads
    )
    at_once = _running_together(reads.pool, types, reads.work)
    press = None if reads.presses is None else reads.presses.get(family)
    if press is not None:
        press.held = sum(int(reads.held_rows.get(one, 0)) for one in types)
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
    return kind is not None and bool(kind.total)


def _reason(held: HeldWork | None, *, up_to_date: bool) -> str | None:
    if held is not None:
        return held_words(held)
    return NOTHING_WAITING if up_to_date else None


def _walked(lines: Sequence[LiveProducts | LiveWork], family: Family) -> bool:
    return any(
        line.named
        and not getattr(line, "pressed", False)
        and any(PRODUCT_FAMILIES.get(key) is family for key in line.products)
        for line in lines
    )


def _why_no_time(row: FamilyOfWork, press: Presses, left: float) -> FamilyOfWork:
    if row.reason is not None:
        return row
    if press.weighing:
        return row.model_copy(update=_ESTIMATING)
    if row.quick_seconds is None and left > 0:
        return row.model_copy(update={"time_unknown": FIRST_FILES, "no_end": NoEnd.FIRST_FILES})
    return row


_PRODUCT_PARTS = frozenset(PRODUCT_TYPES.values())


def _left_in(parts: Sequence[PartOfWork]) -> int:
    return sum(part.total - min(part.done, part.total) for part in parts)


def _switch_over(family: Family, counted: Sequence[PartOfWork]) -> list[PartOfWork]:
    if family is not Family.SEMANTIC:
        return []
    again = [part for part in counted if part.type not in _PRODUCT_PARTS]
    first = [part for part in counted if part.type in _PRODUCT_PARTS]
    return again if _left_in(again) or not _left_in(first) else []


def files_once(
    family: Family, parts: Sequence[PartOfWork], done: int, total: int
) -> tuple[int, int]:
    counted = [part for part in parts if part.on and part.total > 0]
    if again := _switch_over(family, counted):
        return sum(part.done for part in again), sum(part.total for part in again)
    made = [part for part in counted if part.type in _PRODUCT_PARTS]
    if family is Family.SEMANTIC and made and len(made) != len(counted):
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
    counted = [part for part in parts if part.on and part.total > 0]
    if again := _switch_over(family, counted):
        whole = _left_in(again)
        return whole, min(whole, sum(standing.get(part.type, 0) for part in again))
    whole = round(left)
    for_task = round(min(left, sum(standing.get(one, 0) for one in priced)))
    made = [part for part in counted if part.type in _PRODUCT_PARTS]
    lefts = [part.total - min(part.done, part.total) for part in made]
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
    if reads.ledger is None or press.weighing:
        return None
    return await reads.ledger.estimate(
        family,
        priced,
        left=press.files_left,
        at_once=at_once,
        tasks=press.tasks,
        since=press.since,
        frames=press.frames,
    )


def _with_presses(
    press: Presses, library_left: float, done: int, total: int, parts: list[PartOfWork]
) -> tuple[float, int, int, list[PartOfWork]]:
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
    generate = answer.get(Family.GENERATE.value)
    read = answer.get(Family.SCAN.value)
    if generate is None or read is None or read.outstanding <= 0 or generate.waiting <= 0:
        return answer
    if read.waiting <= 0:
        return answer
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
    if ledger is None:
        return answer
    for key in since:
        row = answer[key]
        run = ledger.run_making(Family(key))
        if run is None or run.stopped or row.outstanding > 0 or row.waiting <= 0 or key in alone:
            continue
        answer[key] = row.model_copy(update={"outstanding": 1})
    return answer


_NOT_RUNNING: dict[str, object] = {
    "quick_seconds": None,
    "slow_seconds": None,
    "time_unknown": None,
    "no_end": None,
    "pace": None,
}


def _bringing(answer: Mapping[str, FamilyOfWork], put_off: Mapping[str, Sequence[Away]]) -> bool:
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
    now = time.monotonic()
    _RAN.update((key, now) for key, row in answer.items() if row.running > 0)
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


_AFTER_THE_READ = (Family.GENERATE, Family.FINGERPRINT, Family.IDENTIFY, Family.SEMANTIC)


def _counting(unread: FilesToRead | None) -> tuple[Family, ...]:
    if unread is None or unread.uncounted <= 0:
        return ()
    if unread.uncounted <= unread.read_before:
        return (Family.SCAN,)
    return (Family.SCAN, *_AFTER_THE_READ)


def _listing_again(unread: FilesToRead | None) -> bool:
    return _counting(unread) == (Family.SCAN,) and not any(
        unread.by_kind.values() if unread else ()
    )


def not_before_the_read(
    answer: dict[str, FamilyOfWork], alone: Collection[str] = (), *, listing: bool = False
) -> dict[str, FamilyOfWork]:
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
    for family in (Family.SCAN, *_AFTER_THE_READ) if pace is not None else ():
        row = answer.get(family.value)
        if row is not None and row.running > 0 and row.pace is None:
            answer[family.value] = row.model_copy(update={"pace": pace})
    for family in counting:
        row = answer.get(family.value)
        if row is not None and row.reason is None:
            answer[family.value] = row.model_copy(update=_ESTIMATING)
    return answer


_UNFINISHED_STATES = frozenset(state.value for state in CANCELABLE_STATES)


FAMILY_TASKS: dict[Family, str] = {
    Family.SCAN: "scan",
    Family.GENERATE: "generate",
    Family.IDENTIFY: "identify",
    Family.SEMANTIC: "smart-search",
}


async def _carrier_lines(
    queue: JobQueue | None, live: Sequence[LiveWork | LiveProducts] | None
) -> Sequence[LiveProducts | LiveWork]:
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
    left: dict[Family, float] = {}
    outstanding: dict[Family, int] = {}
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
