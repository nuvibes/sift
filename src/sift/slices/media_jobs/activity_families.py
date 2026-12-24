# SPDX-License-Identifier: AGPL-3.0-or-later
"""The long passes' rows on Activity: each family's work, time left and why it waits."""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import NamedTuple, cast

from sift.kernel import lanes
from sift.kernel.content.identity_counts import UNREAD_KINDS
from sift.kernel.content.library import LibraryStore
from sift.kernel.jobs import (
    CANCELABLE_STATES,
    JobQueue,
    JobState,
    PutOff,
    WorkerPool,
    counted_as,
    registered_families,
    registered_product_carriers,
)
from sift.kernel.jobs.failure_words import in_plain_words, kind_of
from sift.kernel.jobs.families import (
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
from sift.kernel.jobs.room import ROOM_FLOOR_BYTES
from sift.kernel.jobs.switchboard import Readiness, Switch, Switchboard
from sift.kernel.sizes import size_said
from sift.slices.media_jobs.activity_wire import (
    FamilyOfWork,
    KindOfWork,
    NamedFolder,
    PartOfWork,
)
from sift.slices.media_jobs.jobs import PROBE
from sift.slices.media_jobs.pooled import FIRST_FILES, RAN_WITHIN, Priced, priced_together, say
from sift.slices.media_jobs.pooled import LAST_RAN as _RAN
from sift.slices.media_jobs.presses import Presses
from sift.slices.media_jobs.router_controls import (
    PAUSED,
    parts_off,
    paused_parts,
    runs,
    switched_off,
)

#: What a pass that is not running says, in one sentence each: only the server can tell them apart.
NOTHING_WAITING = "Up to date"
WAITING_FOR_WINDOW = "Waiting for quiet hours."
#: With the hour the window opens, where the family declared it (`Switchboard.declare_window`).
WAITING_FOR_WINDOW_AT = "Waiting for quiet hours, which begin at {opens}."
#: A family whose every unfinished job waits for quiet hours; their hour is drawn at the top of Tasks.
WAITING_FOR_QUIET_HOURS = "Waiting for quiet hours."
PAUSED_FOR_THE_BENCHMARK = "Paused while Sift runs the benchmark."
AFTER_THE_BENCHMARK = "Waits until the benchmark's done."
_HOLD: dict[str, object] = {"time_unknown": AFTER_THE_BENCHMARK, "for_task": None, "pace": None}
#: What the Scan row and every pass after it say in place of a time before the first count of
#: what each has left lands, and while a folder is uncounted.
CALCULATING_THE_COUNT = "Calculating: counting the files in your library"
_CALCULATING: dict[str, object] = {
    "quick_seconds": None,
    "slow_seconds": None,
    "time_unknown": CALCULATING_THE_COUNT,
}
#: What sets the pace of the passes reading now, by the library folders on the share.
PACED_BY_SHARE = "Reading is limited by the network share that holds {folders}."
#: Said instead while a storage holding library folders has stopped answering (`lanes.stuck`).
NOT_ANSWERING = (
    "The drive or network share that holds {folders} stopped answering. Work that reads files"
    " there waits until the drive or share answers again."
)
#: How many of a share's folders its sentence names before the rest are counted.
NAMED_FOLDERS = 2
#: A pass with work waiting and none of it running while every worker is on the passes named.
WAITING_FOR_PASSES = "Waiting for {tasks}."
#: A pass whose every waiting task is put off until its library folder answers again.
WAITING_FOR_FOLDER = "Waiting for the library folder."
WAITING_FOR_FOLDERS = "Waiting for {folders:,} library folders."
#: The same with the folders named: those Sift still has, as `_joined` writes them.
WAITING_FOR_NAMED = "Waiting for {folders} to answer."
#: Work nobody pressed that waits for space on the disk Sift works on (`kernel/jobs/room.py`).
NO_ROOM = f"Blocked: less than {size_said(ROOM_FLOOR_BYTES)} free on the disk Sift works on."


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
        here = kind.waiting if kind.waiting is not None else kind.left_units
        left += here
        counted_left += here
        outstanding += kind.outstanding
        # From the library: a kind with no total adds nothing, so a queued run cannot swell it.
        if kind.total is not None:
            done += kind.done
            total += kind.total
            parts.append(
                PartOfWork(
                    type=job_type,
                    caption=counted_as(job_type),
                    done=min(kind.done, kind.total),
                    total=kind.total,
                )
            )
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
    """Held for quiet hours: work outstanding, none of it running, none of it carried by a
    coordinator (whose rows follow the press that made them), and every job of it held."""
    return (
        outstanding > 0
        and carried == 0
        and not any((states or {}).get(one, {}).get(JobState.RUNNING.value, 0) for one in own)
        and sum(int(held_rows.get(one, 0)) for one in own) >= outstanding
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
    pace: str | None = None,
    benchmark: bool = False,
    pool_bound: bool = True,
    known: bool = True,
    put_off: Mapping[str, Sequence[Away]] | None = None,
) -> dict[str, FamilyOfWork]:
    """The long passes, each with its estimate, its reason and what it may do. `presses` alone
    describe a family whose live work is theirs; `unread` is what the walks have still to read;
    `put_off` each type's rows put off to later. Until `known`, the first count of
    what each has left is under way: no row is priced, each says it is calculating, and nothing
    is scored."""
    grouped = _job_types_by_family()
    if unread is not None:
        arriving = _with_unread(work, arriving or {}, unread)[1]
        work, kinds = _with_unread(work, kinds or {}, unread)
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
        carried=await _carried(work, queue, live),
        carriers=registered_product_carriers(),
        # What quiet hours are holding back, read once for every family: the pool's caps alone
        # would say "Running" over a family whose every job is held at the claim.
        held_rows=held if held is not None else await _held_for_quiet_hours(board, queue),
        benchmark=benchmark,
        room=await board.room(),
        standing=standing or {},
        arriving=arriving or {},
    )
    answer, alone, standing_of = await _rows(grouped, reads)
    answer = pictured_in_the_read(answer, alone)
    figures: dict[str, Priced] = {}
    if not known:
        answer = {key: one.model_copy(update=_CALCULATING) for key, one in answer.items()}
    answer = not_running(answer, pool, put_off or {}, ledger)
    if known and ledger is not None and pool is not None:
        answer = await priced_together(
            answer,
            work,
            kinds or {},
            ledger,
            pool.concurrency,
            pool_bound,
            alone,
            standing_of,
            counting=bool(unread and unread.uncounted),
            figures=figures,
            unread=unread,
            recount=recount,
        )
    answer = not_before_the_read(answer, alone)
    answer = not_known_yet(answer, uncounted=0 if unread is None else unread.uncounted, pace=pace)
    if ledger is not None:
        # What the screen says, after the read's floor: the time the watcher reads is the one scored.
        await say(answer, ledger, figures)
    return {
        key: one.model_copy(update=_HOLD) if one.reason == PAUSED_FOR_THE_BENCHMARK else one
        for key, one in answer.items()
    }


async def _rows(
    grouped: Mapping[Family, list[str]], reads: _Reads
) -> tuple[dict[str, FamilyOfWork], set[str], dict[str, int]]:
    """Each long pass's row unpriced, the passes the presses alone describe, and each pass's files
    waiting for their task's own run."""
    answer: dict[str, FamilyOfWork] = {}
    alone: set[str] = set()
    standing_of: dict[str, int] = {}
    for family, types in grouped.items():
        answer[family.value], by_presses_alone, standing_of[family.value] = await _family(
            family, types, reads
        )
        if by_presses_alone:
            alone.add(family.value)
    return answer, alone, standing_of


def _job_types_by_family() -> dict[Family, list[str]]:
    """Each long pass's registered job types, every long pass named even with none."""
    grouped: dict[Family, list[str]] = {family: [] for family in LONG_PASSES}
    for job_type, family in registered_families().items():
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
    benchmark: bool = False
    room: bool = True
    standing: Mapping[str, int] = field(default_factory=dict)
    arriving: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


async def _own_work(
    family: Family, types: list[str], reads: _Reads
) -> tuple[list[str], list[str], tuple[float, float, int, int, list[PartOfWork], int]]:
    """The family's sub-tasks switched off, the kinds it is priced by, and its work counted
    without the ones off, whose lines are drawn and counted in nothing."""
    carried_left, carried_outstanding, carried_by = reads.carried
    off = await switched_off(reads.board, types, reads.work)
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
    priced = [one for one in counted_types if one not in reads.carriers] + [
        one for one, whose in carried_by.items() if whose is family
    ]
    return off, priced, counted


async def _family(
    family: Family, types: list[str], reads: _Reads
) -> tuple[FamilyOfWork, bool, int]:
    """One long pass's row, whether presses alone describe it, and its files waiting for a run."""
    _left, carried_outstanding, _by = reads.carried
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
    alone = outstanding > 0 and not carried_outstanding.get(family) and not (press and press.going)
    if press is not None and press.alone:
        estimate, standing = await _of_presses(reads, family, priced, press, at_once), 0
    else:
        estimate, standing = await _estimate(reads, family, priced, left, at_once, alone)
    on = await _switched_on(reads.board, types, reads.switches)
    ready = True if (state := reads.readiness.get(family)) is None else state.ready
    # A coordinator's cap is its press's, not the family's window: "held" asks of its own types.
    own = [one for one in types if one not in reads.carriers]
    held_now = _held(reads.pool, own)
    running = sum((reads.states or {}).get(one, {}).get(JobState.RUNNING.value, 0) for one in types)
    held_by = partial(
        _held_for_quiet,
        own,
        outstanding=outstanding,
        carried=carried_outstanding.get(family, 0),
        states=reads.states,
    )
    paused, parts = _paused(reads, family, types, parts, outstanding)
    done, total, waiting, for_task = _in_files(family, parts, (done, total), left, priced, reads)
    row = FamilyOfWork(
        label=FAMILY_LABELS[family],
        types=sorted(types),
        on=on,
        ready=ready,
        problem=None if state is None else state.problem,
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
        time_unknown=_for_task(for_task, more=False) if standing and standing >= left else None,
        for_task=_for_task(for_task, more=True) if 0 < standing < left else None,
        waiting_for_task=for_task,
        paused=paused,
        reason=PAUSED
        if paused
        else _reason(
            left=left,
            outstanding=outstanding,
            on=on,
            ready=ready,
            held=held_now,
            # Asked only of a held family: the hour is the answer to "held until when".
            opens=await reads.board.window_opens(family) if held_now else None,
            quiet=held_by(held_rows=reads.held_rows),
            by_benchmark=reads.benchmark and outstanding > 0 and not running,
            no_room=not reads.room and outstanding > 0 and not running,
        ),
        task=FAMILY_TASKS.get(family),
        runs=runs(family, off),
        running=running,
    )
    if press is None or not press.alone:
        return row, False, standing
    return _why_no_time(row, press, left), True, standing


def _why_no_time(row: FamilyOfWork, press: Presses, left: float) -> FamilyOfWork:
    """The row of presses alone, saying what a time not known yet waits for."""
    if row.reason is not None:
        return row
    if press.weighing:
        # Pressed before its count was kept, and not weighed by its first page: no time yet.
        return row.model_copy(update=_CALCULATING)
    if row.quick_seconds is None and left > 0:
        return row.model_copy(update={"time_unknown": FIRST_FILES})
    return row


#: The job type each product's work is counted under: the parts that are made for the same files.
_PRODUCT_PARTS = frozenset(PRODUCT_TYPES.values())


def files_once(
    family: Family, parts: Sequence[PartOfWork], done: int, total: int
) -> tuple[int, int]:
    """The row's done and total in FILES, each counted once: the parts of a pass are made for the
    same files, so the files are the most any part wants, and a file is done when every part of it
    is (the files left are the most any one part has left). A Smart Search switch-over is a second
    pass over every file already described, so while one is under way the row counts that pass
    alone; its new files still waiting for a first description are their own part's line."""
    counted = [part for part in parts if part.on and part.total > 0]
    if family is Family.SEMANTIC:
        again = [part for part in counted if part.type not in _PRODUCT_PARTS]
        if again:
            return sum(part.done for part in again), sum(part.total for part in again)
    made = [part for part in counted if part.type in _PRODUCT_PARTS]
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
    any one part has left and has standing, never the parts added together."""
    whole = round(left)
    for_task = round(min(left, sum(standing.get(one, 0) for one in priced)))
    counted = [part for part in parts if part.on and part.total > 0]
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


def _paused(
    reads: _Reads, family: Family, types: Sequence[str], parts: list[PartOfWork], outstanding: int
) -> tuple[bool, list[PartOfWork]]:
    """Whether the pass is paused, and its parts marked: by its own Pause, or by its sub-tasks and
    its carrier paused one by one, which hold it as surely."""
    paused, parts = paused_parts(reads.pool, types, parts)
    free, own_hold = _free_tasks(reads, family, types)
    return paused or (outstanding > 0 and free == 0 and own_hold), parts


def _free_tasks(reads: _Reads, family: Family, types: Sequence[str]) -> tuple[int, bool]:
    """The pass's tasks queued or running that no pause holds, and whether what holds the rest is
    its own: its types, or a carrier of its own family. A carrier's tasks count while any carrier
    with tasks is free."""
    pause = Pause() if reads.pool is None else reads.pool.holding.pause
    free = sum(
        kind.outstanding
        for one in types
        if one not in reads.carriers
        and (kind := reads.work.get(one)) is not None
        and not pause.holds(one)
    )
    bringing = [
        one
        for one in sorted(reads.carriers)
        if (kind := reads.work.get(one)) is not None and kind.outstanding > 0
    ]
    carried = reads.carried[1].get(family, 0)
    if carried and (not bringing or not all(pause.holds(one) for one in bringing)):
        free += carried
    families = registered_families()
    own = not carried or all(families.get(one) is family for one in bringing)
    return free, own


def _for_task(files: int, *, more: bool) -> str | None:
    """What waits for its task's own run, said apart from the time left, or None for nothing."""
    if files <= 0:
        return None
    said = f"{files:,} more" if more else f"{files:,}"
    return (
        f"{said} waits until its own task runs."
        if files == 1
        else f"{said} wait until their own task runs."
    )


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
    the row; beside the library's work, what they make again is added to it."""
    if not press.going:
        return library_left, done, total, parts
    if press.alone:
        tallies = {job_type: list(counted) for job_type, counted in press.parts.items()}
        for job_type in {*press.folders_done, *press.folders_total}:
            made = press.folders_done.get(job_type, 0)
            tally = tallies.setdefault(job_type, [0, 0])
            tally[0] += made
            tally[1] += max(made, press.folders_total.get(job_type, 0))
        order = {part.type: index for index, part in enumerate(parts)}
        lines = [
            PartOfWork(type=job_type, caption=counted_as(job_type), done=min(got, of), total=of)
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
    lines = []
    for part in parts:
        got, of = press.again_parts.get(part.type, [0, 0])
        lines.append(part.model_copy(update={"done": part.done + got, "total": part.total + of}))
        done, total = done + got, total + of
    return library_left + press.again_live, done, total, lines


def pictured_in_the_read(
    answer: dict[str, FamilyOfWork], alone: Collection[str] = ()
) -> dict[str, FamilyOfWork]:
    """Generate's work arriving from the read counted as Generate running, so the tail of a first
    import does not read "Not started" between one file's pictures and the next file's read."""
    generate = answer.get(Family.GENERATE.value)
    read = answer.get(Family.SCAN.value)
    if generate is None or read is None or read.outstanding <= 0 or generate.waiting <= 0:
        return answer
    # A read somebody pressed for files already in the library hands Generate nothing, and a
    # Generate row that is a press over some files is not waiting for the library's read.
    if {Family.SCAN.value, Family.GENERATE.value} & set(alone):
        return answer
    answer[Family.GENERATE.value] = generate.model_copy(
        update={"outstanding": generate.outstanding + read.outstanding}
    )
    return answer


#: What a pass that is not running says in place of a time, and which of its words go with it.
_NOT_RUNNING: dict[str, object] = {
    "quick_seconds": None,
    "slow_seconds": None,
    "time_unknown": None,
    "pace": None,
    "for_task": None,
}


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
    for key, row in answer.items():
        if row.outstanding <= 0 or row.running > 0 or row.reason is not None:
            continue
        if not row.on or not row.ready:
            continue
        away = [one for job_type in row.types for one in put_off.get(job_type, ())]
        # A row put off with no words of its own is a start somebody set, not a hold.
        waiting_for: list[NamedFolder] = []
        if away and len(away) >= row.outstanding and all(one.words for one in away):
            said, waiting_for = _put_off_words(away)
        elif (
            pool is not None
            and holders
            and not pool.found_nothing_within(RAN_WITHIN)
            and now - _RAN.get(key, -math.inf) >= RAN_WITHIN
            and (ledger is None or ledger.open_run(Family(key)) is None)
        ):
            said = WAITING_FOR_PASSES.format(tasks=_joined(holders))
        else:
            continue
        answer[key] = row.model_copy(
            update={**_NOT_RUNNING, "reason": said, "waiting_for": waiting_for}
        )
    return answer


class Away(NamedTuple):
    """A row put off to later: the words it was put off with, and its library folder, where it is
    over one Sift still has."""

    words: str
    folder: NamedFolder | None = None


def over_folders(
    put_off: Mapping[str, Sequence[PutOff]], folders: Mapping[str, NamedFolder]
) -> dict[str, list[Away]]:
    """The rows put off to later by type, each with its library folder, of `folders` by root."""
    return {
        job_type: [Away(one.words, folders.get(one.root_id or "")) for one in rows]
        for job_type, rows in put_off.items()
    }


def _put_off_words(away: Sequence[Away]) -> tuple[str, list[NamedFolder]]:
    """What a pass whose every waiting task is put off says: its folders that do not answer, by
    name (counted where Sift has none of them any more), or the plain words of the first."""
    if any(getattr(kind_of(one.words), "name", None) != "library-unreachable" for one in away):
        return in_plain_words(away[0].words), []
    named = {(one.folder.id, one.folder.name): one.folder for one in away if one.folder is not None}
    if named:
        folders = sorted(named.values(), key=lambda one: one.name)
        return WAITING_FOR_NAMED.format(folders=_joined([one.name for one in folders])), folders
    if len(away) == 1:
        return WAITING_FOR_FOLDER, []
    return WAITING_FOR_FOLDERS.format(folders=len(away)), []


#: The passes made from the files the read takes in: none can finish before the read does.
_AFTER_THE_READ = (Family.GENERATE, Family.FINGERPRINT, Family.IDENTIFY, Family.SEMANTIC)


def _with_unread(
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    unread: FilesToRead,
) -> tuple[dict[str, KindOfWork], dict[str, dict[str, float]]]:
    """The read (key "") and each product after it with the walks' files not yet taken in added to
    what it has left, to its total and to its mix, by the library's rule for an unread file
    (`UNREAD_KINDS`). A file taken in leaves the walk's count as the library's starts counting it."""
    added = dict(work)
    mixed = {job_type: dict(mix) for job_type, mix in kinds.items()}
    for key, job_type in (("", PROBE), *PRODUCT_TYPES.items()):
        kind = work.get(job_type)
        # A product switched off wants nothing and has no total; a new library's read has 0.
        if kind is None or kind.waiting is None or not (kind.total or job_type == PROBE):
            continue
        wanted = UNREAD_KINDS.get(key)
        coming = {one: n for one, n in unread.by_kind.items() if wanted is None or one in wanted}
        files = round(sum(coming.values()))
        if files <= 0 or (key and PRODUCT_FAMILIES[key] not in _AFTER_THE_READ):
            continue
        added[job_type] = kind.model_copy(
            update={"waiting": kind.waiting + files, "total": (kind.total or 0) + files}
        )
        mix = mixed.setdefault(job_type, {})
        for one, n in coming.items():
            mix[one] = mix.get(one, 0.0) + n
    return added, mixed


def not_before_the_read(
    answer: dict[str, FamilyOfWork], alone: Collection[str] = ()
) -> dict[str, FamilyOfWork]:
    """A pass after the read is not done before the read is: at least the read's time. Where the
    read cannot say, neither can it, and it says why the read cannot. A read with files waiting
    and no words of its own (none queued: they are away, so it is not reading them) is no floor:
    the pass keeps its own range."""
    reading = answer.get(Family.SCAN.value)
    if reading is None or reading.waiting <= 0 or Family.SCAN.value in alone:
        return answer
    quick, slow = reading.quick_seconds, reading.slow_seconds
    if (quick is None or slow is None) and not reading.time_unknown:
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
            }
        else:
            update = {
                "quick_seconds": max(after.quick_seconds, quick),
                "slow_seconds": max(after.slow_seconds, slow),
            }
        answer[family.value] = after.model_copy(update=update)
    return answer


def not_known_yet(
    answer: dict[str, FamilyOfWork], *, uncounted: int, pace: str | None = None
) -> dict[str, FamilyOfWork]:
    """No time on the Scan row or any pass after it while a folder waits to be counted, and the
    share that sets the pace on each of them with a task running now: the share's readers are
    those tasks, and a pass with none running reads nothing from it."""
    for family in (Family.SCAN, *_AFTER_THE_READ) if pace is not None else ():
        row = answer.get(family.value)
        if row is not None and row.running > 0 and row.pace is None:
            answer[family.value] = row.model_copy(update={"pace": pace})
    if uncounted <= 0:
        return answer
    for family in (Family.SCAN, *_AFTER_THE_READ):
        row = answer.get(family.value)
        # A row with words of its own (waiting behind another pass, held) says them, no time.
        if row is not None and row.reason is None:
            answer[family.value] = row.model_copy(
                update={
                    "quick_seconds": None,
                    "slow_seconds": None,
                    "time_unknown": CALCULATING_THE_COUNT,
                }
            )
    return answer


#: How long a share's readers are watched for, and the share of it they must have spent waiting,
#: between them, for the share to be named as what sets the pace.
PACE_WINDOW_SECONDS = 60.0
PACE_WAITED_SHARE = 0.5


class ShareWaits:
    """Each network share's seconds waited, as the page has seen them over the last minute."""

    def __init__(self, waits: tuple[str, ...] = ("urgent_wait_seconds", "ordinary_wait_seconds")):
        self._waits = waits
        self._seen: deque[tuple[float, dict[str, float]]] = deque()

    def busiest(self, readings: Mapping[str, Mapping[str, object]], now: float) -> str | None:
        """The share whose readers waited most of the last minute, by its key, or None."""
        totals = {
            key: sum(cast(float, one[wait]) for wait in self._waits)
            for key, one in readings.items()
            if one.get("remote")
        }
        seen = self._seen
        seen.append((now, totals))
        while len(seen) > 1 and now - seen[1][0] >= PACE_WINDOW_SECONDS:
            seen.popleft()
        then, before = seen[0]
        span = now - then
        # A page not read for a while has no last minute to speak of: watch again from here.
        if span > 2 * PACE_WINDOW_SECONDS:
            seen.clear()
            seen.append((now, totals))
        if not PACE_WINDOW_SECONDS <= span <= 2 * PACE_WINDOW_SECONDS:
            return None
        waited = {key: total - before.get(key, 0.0) for key, total in totals.items()}
        key = max(waited, key=waited.__getitem__, default=None)
        return key if key is not None and waited[key] >= PACE_WAITED_SHARE * span else None


_SHARE_WAITS = ShareWaits()
#: The files' reads alone: waiting on a share's places, the read is that share's, not the pool's.
_READ_WAITS = ShareWaits(("urgent_wait_seconds",))


def _pool_bound() -> bool:
    installed = lanes.installed()
    return installed is None or _READ_WAITS.busiest(installed.readings(), time.monotonic()) is None


def _joined(names: Sequence[str]) -> str:
    """Names said as "A", "A and B", "A, B and C", and past `NAMED_FOLDERS` + 1 the rest
    counted: "A, B and 10 more"."""
    if len(names) > NAMED_FOLDERS + 1:
        return f"{', '.join(names[:NAMED_FOLDERS])} and {len(names) - NAMED_FOLDERS:,} more"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


async def _paced_by(library: LibraryStore | None) -> str | None:
    """The sentence naming the share that sets the read's pace, by its library folders, or None."""
    installed = lanes.installed()
    if installed is None:
        return None
    if library is not None and lanes.stuck():
        quiet = sorted(
            root.name
            for root in await library.roots()
            if lanes.stopped_answering(Path(root.abs_path))
        )
        if quiet:
            return NOT_ANSWERING.format(folders=_joined(quiet))
    readings = installed.readings()
    busiest = _SHARE_WAITS.busiest(readings, time.monotonic())
    if busiest is None or library is None:
        return None
    names = sorted(
        root.name
        for root in await library.roots()
        if lanes.storage_for(Path(root.abs_path) / "walk").key == busiest
    )
    # No figure: the share's own count leaves out what the tools read through it, which is most
    # of what a pass after the read takes from it.
    return PACED_BY_SHARE.format(folders=_joined(names)) if names else None


#: The states a job is still to be worked on in, as the queue's summary spells them.
_UNFINISHED_STATES = frozenset(state.value for state in CANCELABLE_STATES)


#: Which task each pass is on Tasks; a test holds every id here to the task registry.
FAMILY_TASKS: dict[Family, str] = {
    Family.SCAN: "scan",
    Family.GENERATE: "generate",
    Family.IDENTIFY: "identify",
    Family.SEMANTIC: "smart-search",
}


async def _carried(
    work: Mapping[str, KindOfWork],
    queue: JobQueue | None,
    live: Sequence[LiveWork] | None = None,
) -> tuple[dict[Family, float], dict[Family, int], dict[str, Family]]:
    """What the product-carrying task types have in flight, laid at each product's family, from `live`
    where given."""
    left: dict[Family, float] = {}
    outstanding: dict[Family, int] = {}
    # A carrier whose every live task is ONE family's: that family may price from its items.
    single: dict[str, Family] = {}
    if queue is None:
        return left, outstanding, single
    # Grouped by the queue, so no payload is parsed on the event loop for every read of this screen.
    carriers = registered_product_carriers()
    by_type: dict[str, list[LiveProducts | LiveWork]] = {}
    lines: Sequence[LiveProducts | LiveWork] = (
        [line for line in live if line.type in carriers]
        if live is not None
        else await queue.live_products(sorted(carriers))
    )
    for line in lines:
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


def _reason(
    *,
    left: float,
    outstanding: int,
    on: bool,
    ready: bool,
    held: bool,
    opens: str | None = None,
    quiet: bool = False,
    by_benchmark: bool = False,
    no_room: bool = False,
) -> str | None:
    """Why this pass is not running, in one sentence, or None while it is."""
    if not on or not ready:
        # Both already have their own words on the family; a third copy could only disagree.
        return None
    if by_benchmark:
        return PAUSED_FOR_THE_BENCHMARK
    if no_room:
        return NO_ROOM
    if held:
        return WAITING_FOR_WINDOW if opens is None else WAITING_FOR_WINDOW_AT.format(opens=opens)
    if quiet:
        return WAITING_FOR_QUIET_HOURS
    if left <= 0 and outstanding == 0:
        return NOTHING_WAITING
    # Work nobody has started is not a reason: its estimate is what somebody pressing Run now reads.
    return None
