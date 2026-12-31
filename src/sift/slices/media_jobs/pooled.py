# SPDX-License-Identifier: AGPL-3.0-or-later
"""Time left on the read and each pass after it: each its own work at its own measured pace, a pass
taking its share of the read's workers once the read ends, and none sooner than the read."""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import replace
from functools import partial
from itertools import pairwise
from typing import Any, NamedTuple

from sift.kernel.jobs import registered_product_carriers, time_left
from sift.kernel.jobs.families import LONG_PASSES, Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.registry import registered_alone
from sift.kernel.jobs.task_state import NoEnd
from sift.kernel.jobs.time_left import ANY_KIND, Import, Key
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.elsewhere import Elsewhere, last_of, less, with_time
from sift.slices.media_jobs.frames_left import at_their_like, by_frames
from sift.slices.media_jobs.job_types import PROBE
from sift.slices.media_jobs.pass_row import FamilyOfWork

#: What a row says in place of a time while it has stopped.
STALLED = "Waiting for other work."
#: What a row says while nothing of its work has finished to price it from.
FIRST_FILES = "Calculating: waiting for the first files to finish"

_STEADY = time_left.Steady()
#: The same for the range of the files with a task now.
#: The rows `say` may be handed, by their keys.
_FAMILY_KEYS = frozenset(one.value for one in LONG_PASSES)
#: When `say` last ran (`time.monotonic`): the clock that says the rows unasked waits on a screen's.
_LAST_SAID = [-math.inf]


def said_within(seconds: float) -> bool:
    """Whether the rows were said in the last `seconds`."""
    return time.monotonic() - _LAST_SAID[0] < seconds


def _left(
    types: Iterable[str], work: Mapping[str, KindOfWork], kinds: Mapping[str, Mapping[str, float]]
) -> dict[Key, float]:
    """Each type's items left, shared out by the media kinds its count gave."""
    left: dict[Key, float] = {}
    for job_type in types:
        one = work.get(job_type)
        if one is None or not one.waiting:
            continue
        mix = {kind: n for kind, n in kinds.get(job_type, {}).items() if n > 0}
        total = sum(mix.values())
        for kind, n in mix.items() if total else ((time_left.ANY_KIND, 1.0),):
            left[(job_type, kind)] = one.waiting * n / (total or 1.0)
    return left


def _pace(ledger: Ledger, family: Family, worked: float | None) -> float | None:
    """The worker seconds a second a family has measured itself getting, not the pool's count of
    workers, which it shares; read over a span that grows with the time its work takes."""
    rate = ledger.rate(family, time_left.WORK)
    if rate is None or worked is None:
        return None if rate is None else rate.per_second
    longer = ledger.rate(family, time_left.WORK, time_left.rate_over(worked / rate.per_second))
    return (longer or rate).per_second


#: A pass that ran a task this recently is not said to wait, nor to have stopped: one task
#: between two polls would turn the words off and on again.
RAN_WITHIN = 60.0
#: When each pass last had a task running (`time.monotonic`), kept by `not_running`.
LAST_RAN: dict[str, float] = {}


#: The wall seconds the pool's whole rate is read over: every pass's finished worker seconds.
POOL_OVER = 600.0
#: The share of the pool's worker seconds busy for no worker to have sat idle.
POOL_FULL = 0.95
#: Once the bound, the pool stays it until a worker sat idle this long.
IDLE_FOR = 60.0
#: Whether the pool was the bound at the last price.
POOL_HELD = [False]


#: A pass says Calculating until this long after its first figure: its first minutes' tasks
#: cost several times what the rest do, and a range priced from them was missed by hours.
SETTLE_AFTER = 120.0
#: Or this share of the time it has left, where that is less: a miss is as large as the run, and a
#: run of eight minutes said Calculating for four of them.
SETTLE_SHARE = 1 / 8
#: When each pass with work first had a figure (`time.monotonic`).
FIRST_PRICED: dict[Family, float] = {}


#: The read's files left as each pricing saw them, oldest first, and when they last fell: a walk
#: settling files with nothing in them to read (an archive found as it was) finishes no task, and
#: the fall of what it has left is then its only pace.
READ_LEFT: deque[tuple[float, float]] = deque()
READ_FELL = [-math.inf]


def _read_falling(files: float, now: float) -> float | None:
    """The files a second the read's files left fell over its newest `RATE_OVER` seconds, or None
    under a minute of it, with none fallen, or with none fallen for `STALLED_AFTER`. A count that
    rose (a walk counted or a file arrived) starts it again."""
    if files <= 0 or (READ_LEFT and files > READ_LEFT[-1][1]):
        READ_LEFT.clear()
    if READ_LEFT and files < READ_LEFT[-1][1]:
        READ_FELL[0] = now
    READ_LEFT.append((now, files))
    while len(READ_LEFT) > 2 and now - READ_LEFT[1][0] >= time_left.RATE_OVER:
        READ_LEFT.popleft()
    began, first = READ_LEFT[0]
    if now - began < 60 or first <= files or now - READ_FELL[0] >= time_left.STALLED_AFTER:
        return None
    return (first - files) / (now - began)


def _fitted(
    ledger: Ledger, family: Family, mine: Mapping[Key, float], prices: Mapping[Key, float]
) -> tuple[float, bool]:
    """The pass's worker seconds left, each kind at its share of its type's time as its own run's
    minutes measured it over the span its pace is read over, and whether every kind had a price."""
    worked, whole = time_left.priced_part(mine, prices)
    pace = _pace(ledger, family, worked)
    if not worked or not pace:
        return worked, whole
    # Types that make products of the same files rise and fall together: no minute can say which
    # of them took its time, so only a pass of one type has its kinds fitted.
    types = {job_type for (job_type, _kind), n in mine.items() if n > 0}
    if len(types) != 1:
        return worked, whole
    found = ledger.fitted(family, prices, time_left.rate_over(worked / pace), types.pop())
    if found is None:
        return worked, whole
    return time_left.priced_part(mine, found.prices)[0], whole


def _at_its_cost(ledger: Ledger, family: Family, priced: Priced, tasks: float) -> float:
    """`priced`'s worker seconds left, never more than its `tasks` left at the worker seconds a
    task it finished over the same busy seconds: its pace and its tasks a second read over two
    windows price the work left up to twice over for a minute while its pace climbs. The
    tasks left cost `Priced.against` as much as those finished."""
    left = priced.work or 0.0
    work = ledger.rate(family, time_left.WORK)
    each = ledger.rate(family, time_left.TASKS)
    if not left or not tasks or work is None or each is None or each.per_second <= 0:
        return left
    return min(left, tasks * priced.against * work.per_second / each.per_second)


def _going_on(ledger: Ledger, family: Family) -> bool:
    """Whether the pass's run is still its own: an import hands it a few files at a time, and its
    queue is empty between two of them for less than the gap that ends a run."""
    run = ledger.open_run(family)
    return run is not None and not run.stopped


def _settled(
    rows: Mapping[Family, FamilyOfWork],
    figs: Mapping[Family, Priced],
    now: float,
    ledger: Ledger,
) -> set[Family]:
    """The passes whose cost a task has settled; the clock starts at a pass's first figure with
    its tasks running, not while it waits its turn, and stops when its run ends."""
    for one, row in rows.items():
        if row.outstanding <= 0 and not _going_on(ledger, one):
            FIRST_PRICED.pop(one, None)
        elif (
            row.running > 0
            and figs[one].seconds is not None
            and (not figs[one].at_least or figs[one].most is not None)
        ):
            FIRST_PRICED.setdefault(one, now)
    for one, at in FIRST_PRICED.items():
        left = figs[one].seconds if one in figs else None
        if left is not None and now - at >= left * SETTLE_SHARE:
            # Settled for good: a figure that grows later does not take its time away.
            FIRST_PRICED[one] = min(at, now - SETTLE_AFTER)
    return {one for one, at in FIRST_PRICED.items() if now - at >= SETTLE_AFTER}


def _bounds(
    rows: Mapping[Family, FamilyOfWork],
    figs: Mapping[Family, Priced],
    stopped: Collection[Family],
    ledger: Ledger,
    settled: Collection[Family] = (),
    queued: Mapping[str, KindOfWork] | None = None,
    workers: int = 0,
) -> dict[Family, tuple[float, float]]:
    """Each pass's true bounds at the pool's whole rate: soonest if it gets every worker from now,
    latest if every other pass with work on these workers finishes first. Only while the pool of
    `workers` is the bound (`_pool_is_the_bound`): else each pass goes at what its own types or
    its share's places allow, and one ending frees no one. `queued` holds each type's tasks
    waiting. The claim takes the oldest task of any pass at one urgency, so nothing is known of
    who goes first: no share is guessed. The read claims first and a pass is not done before it,
    so its work comes before every pass's; it keeps its own pricing. A pass alone on the pool gets
    every worker, so both bounds are the pool's: its pace was measured while it shared. A pass not
    `settled` adds its files at this pass's cost a task, its own cost not yet known. A paused pass
    goes before none: it takes no worker until its Resume, and a pass is not slower for work
    nobody lets run."""
    now = time.monotonic()
    rate = _pool_rate(ledger, now, POOL_OVER)
    if rate <= 0 or not _pool_is_the_bound(ledger, now, workers):
        return {}
    work = {
        one: _at_its_cost(ledger, one, figs[one], _tasks_queued(row, queued or {}))
        for one, row in rows.items()
        if one in figs and one not in stopped and row.outstanding > 0
    }
    first = work.pop(Family.SCAN, 0.0)
    found: dict[Family, tuple[float, float]] = {}
    for one, left in work.items():
        each = left / files if left > 0 and (files := figs[one].files) else None
        others = sum(
            (figs[other].files or 0) * each if other not in settled and each else theirs
            for other, theirs in work.items()
            if other is not one and not rows[other].paused
        )
        if left > 0:
            found[one] = ((first + left) / rate, (first + left + others) / rate)
    return found


def _pool_rate(ledger: Ledger, now: float, over: float) -> float:
    """The worker seconds the passes finished a wall second over the newest `over` seconds; work
    under no pass (a merge, a backup) is none of theirs."""
    done = [ledger.throughput(one).worked_over(now, over) for one in LONG_PASSES]
    span = max((wall for _worked, wall in done), default=0.0)
    return sum(worked for worked, _wall in done) / span if span > 0 else 0.0


def _pool_is_the_bound(ledger: Ledger, now: float, workers: int) -> bool:
    """Whether the pool's `workers` were all busy over `POOL_OVER`, and once so, until a worker's
    whole `IDLE_FOR` sat idle. One poll's count of tasks running would turn the bounds on and off
    again."""
    if POOL_HELD[0]:
        POOL_HELD[0] = workers > 0 and _pool_rate(ledger, now, IDLE_FOR) > workers - 1
    else:
        POOL_HELD[0] = workers > 0 and _pool_rate(ledger, now, POOL_OVER) >= workers * POOL_FULL
    return POOL_HELD[0]


def _tasks_queued(row: FamilyOfWork, queued: Mapping[str, KindOfWork]) -> int:
    """The row's tasks waiting: one a file for each of its types."""
    return sum(kind.waiting or 0 for one in row.types if (kind := queued.get(one)))


def _all_stopped(rows: Mapping[Family, FamilyOfWork], ledger: Ledger) -> set[Family]:
    """The rows stopped. A pass behind others' tasks in the queue waits its turn and is priced from
    the share it gets; the read claims first, so it is never behind them."""
    now = time.monotonic()
    held = {
        one
        for one, row in rows.items()
        if row.running > 0 or now - LAST_RAN.get(one.value, -math.inf) < RAN_WITHIN
    }
    return {
        one
        for one, row in rows.items()
        if _stopped(row, ledger, one) and (one is Family.SCAN or not held - {one})
    }


def _stopped(row: FamilyOfWork, ledger: Ledger, family: Family) -> bool:
    gone = ledger.stopped_for(family)
    # Nothing left to do is no stall: a rescan that found nothing, walks put off.
    return (
        row.outstanding > 0
        and row.waiting > 0
        and row.running == 0
        and row.reason is None
        and gone is not None
        and gone >= time_left.STALLED_AFTER
    )


def _own_work(
    rows: Mapping[Family, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
) -> tuple[dict[Family, dict[Key, float]], dict[str, int]]:
    """Each pass's own items left, and their queues."""
    queued: dict[str, int] = {}
    own: dict[Family, dict[Key, float]] = {}
    for family, row in rows.items():
        if family is Family.SCAN:
            continue
        # A sub-task switched off never runs, so its waiting files have no price to wait for.
        off = {part.type for part in row.parts if not part.on}
        types = [one for one in row.types if one in work and one not in off]
        own[family] = _left(_without_carriers(types, work), work, kinds)
        queued.update({one: work[one].outstanding for one in types})
    return own, queued


def _together(each: Iterable[Mapping[Key, float]]) -> dict[Key, float]:
    """The items of several passes, all of them together."""
    found: dict[Key, float] = {}
    for mine in each:
        for key, n in mine.items():
            found[key] = found.get(key, 0.0) + n
    return found


def _with_the_few(
    prices: Mapping[Key, float], own: Mapping[Family, Mapping[Key, float]], ledger: Ledger
) -> dict[Key, float]:
    """`prices`, with a type of fewer files left than a price is quoted from at the mean of those
    timed, or before any at the dearest of its pass: waiting for a price would wait for its end."""
    found = dict(prices)
    for mine in own.values():
        priced = [
            each
            for (job_type, kind), n in mine.items()
            if n > 0
            and (each := prices.get((job_type, kind), prices.get((job_type, ANY_KIND)))) is not None
        ]
        for job_type in {job_type for (job_type, _kind), n in mine.items() if n > 0}:
            left = sum(n for (one, _kind), n in mine.items() if one == job_type)
            if (job_type, ANY_KIND) in prices or left >= time_left.FEWEST_PRICED or not priced:
                continue
            timed = ledger.timed(job_type)
            found[(job_type, ANY_KIND)] = sum(timed) / len(timed) if timed else max(priced)
    return found


def _without_carriers(types: list[str], work: Mapping[str, KindOfWork]) -> list[str]:
    """`types` less its carriers while any product of theirs waits: a carrier's files left are
    those products' files, each priced at a carrier's item (`_carried_prices`), not files again."""
    carriers = registered_product_carriers()
    if not any(one not in carriers and work[one].waiting for one in types):
        return types
    return [one for one in types if one not in carriers]


def _carried_prices(
    prices: Mapping[Key, float],
    rows: Mapping[Family, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]] | None = None,
) -> dict[Key, float]:
    """`prices`, with an item of a pass's own type priced at what the pass's carrier costs a file:
    a run pressed over the library makes every product of a file in one job, so the files waiting
    for the pass's types cost one carrier's item each. While the carrier has work going it is what
    makes the backlog, so its price stands over a type's own, which a few odd files of that type
    run by themselves set. Each kind's price is shared over the types by their files waiting, so
    the files of the most wanted type cost a carrier's item each."""
    found = dict(prices)
    carriers = registered_product_carriers()
    for row in rows.values():
        carrying = [one for one in row.types if one in carriers]
        waiting = [
            one
            for one in row.types
            if one not in carriers and (kind := work.get(one)) is not None and kind.waiting
        ]
        if not waiting:
            continue
        # A run's page between its handfuls of tasks is the run still going.
        going = any((kind := work.get(one)) is not None and kind.outstanding for one in carrying)
        for carrier in carrying:
            for (job_type, media), price in prices.items():
                if job_type != carrier:
                    continue
                share = _share(waiting, work, kinds or {}, media)
                for one in waiting:
                    if going:
                        found[(one, media)] = price * share
                    elif (one, ANY_KIND) not in prices:
                        found.setdefault((one, media), price / len(waiting))
    return found


def _with_no_read(
    ledger: Ledger,
    rows: Mapping[Family, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    prices: Mapping[Key, float],
    own: Mapping[Family, Mapping[Key, float]],
) -> dict[Family, float]:
    """Each pass's worker seconds left at what its items cost with no read beside them, and at
    `prices` where that is not known."""
    after = {**prices, **_carried_prices(ledger.prices(alone=True), rows, work, kinds)}
    return {
        family: time_left.priced_part(mine, time_left.pictures_apart(after, mine))[0]
        for family, mine in own.items()
    }


def _share(
    waiting: list[str],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    media: str,
) -> float:
    """The part of one carrier's item each waiting type's file of this kind costs: the most files
    any one type waits for over all of them, so together they cost a carrier's item a file."""

    def of(one: str) -> float:
        whole = work[one].waiting or 0
        mix = kinds.get(one, {})
        total = sum(n for n in mix.values() if n > 0)
        if media == ANY_KIND or not total:
            return float(whole)
        return whole * max(0.0, mix.get(media, 0.0)) / total

    counts = [of(one) for one in waiting]
    return max(counts) / sum(counts) if sum(counts) > 0 else 1.0 / len(waiting)


def _read_in_bytes(
    ledger: Ledger,
    unread: FilesToRead | None,
    read_pace: float | None,
    read: Mapping[Key, float],
    prices: Mapping[Key, float],
) -> tuple[float | None, float | None, float | None]:
    """The bytes of the files the read has left, and the bytes and the files a second it has read
    over the same minutes, or Nones: the walks' files by their listed sizes, the files already
    taken in at the mean of those read."""
    files = sum(read.values())
    if unread is None or not files:
        return None, None, None
    worked = time_left.work(read, prices)
    over = time_left.RATE_OVER
    if worked is not None and read_pace:
        over = time_left.rate_over(worked / read_pace)
    each = ledger.rate(Family.SCAN, time_left.ITEMS, over)
    if each is None:
        return None, None, None
    # Over the minutes the files' rate is quoted from: a minute of large files is no filling pipe.
    rate = ledger.rate(Family.SCAN, time_left.BYTES, over, filling=False)
    if rate is None:
        return None, None, None
    mean = rate.per_second * rate.seconds / rate.items
    return unread.bytes + max(0.0, files - unread.sized) * mean, rate.per_second, each.per_second


class Priced(NamedTuple):
    """A row's seconds left, whether they are the least it takes, and the figures behind them:
    the pace in worker seconds a second, the worker seconds left, what the read's end frees, and
    the read's own seconds left, which a pass after it is priced against."""

    seconds: float | None
    at_least: bool
    pace: float | None = None
    work: float | None = None
    freed: float | None = None
    read: float | None = None
    #: How far either side of `seconds` the range reaches; None: as far as the row's figures of
    #: the last hour missed (`_missed`).
    swing: float | None = time_left.RATIO
    #: The files left, a task each however many of the row's products a file lacks.
    files: int | None = None
    #: The most worker seconds its pictures with no price yet can add (`pictures_at_most`).
    most: float | None = None
    #: What a task left costs over what one finished did (`_task_against_done`).
    against: float = 1.0


def _seconds(
    family: Family,
    ledger: Ledger,
    job: Import,
    read_seconds: float | None,
    priced: Mapping[Family, tuple[float, bool]],
    uncounted: Collection[Family],
    alone: Mapping[Family, float],
    items: Mapping[Family, float],
    types_left: Mapping[Key, float] | None = None,
    spare: bool = False,
    tasks: float | None = None,
    carried: float | None = None,
    kinds_left: Collection[str] = (),
) -> Priced:
    """A row's seconds left, and what they were priced from: `alone` is each pass's work priced
    as it costs with no read beside it, `items` its items left. With `spare` workers in a pool
    the read is bound by, nothing waits on a worker: no type of the row goes faster when the read
    or a sibling type ends, so the row ends with its slowest of `types_left` at its own pace."""
    counting = family in uncounted
    if family is Family.SCAN:
        work = time_left.work(job.read, job.prices)
        if spare and read_seconds is not None:
            slowest, job_type = _slowest(ledger, family, types_left or {}, job.prices, read_seconds)
            if job_type is not None and slowest > read_seconds:
                swing = _swing(ledger, family, job_type, types_left or {}, job.prices)
                return Priced(slowest, counting, job.read_pace, work, None, slowest, swing)
        return Priced(read_seconds, counting, job.read_pace, work, None, read_seconds)
    every = sum(worked for worked, _whole in priced.values())
    worked, whole = priced.get(family, (0.0, True))
    pace = _pace(ledger, family, worked)
    each = ledger.rate(family) if pace is not None and not worked else None
    if each is not None and items.get(family):
        # A pace and no price of any kind left: its files at the files a second it finishes.
        by_files = max(items[family] / each.per_second, read_seconds or 0.0)
        return Priced(by_files, counting, pace, None, None, read_seconds)
    if pace is None or not worked:
        # A pass that has not measured a pace of its own is not priced at the read's: on a share
        # the read's workers mostly wait, and their pace is no measure of what the pass will get.
        return Priced(None, counting or not whole, pace, worked, None, read_seconds)
    worked = _same_window(ledger, family, worked, pace, tasks, carried, kinds_left)
    seconds: float | None = worked / pace
    if spare:
        slowest, job_type = _slowest(ledger, family, types_left or {}, job.prices, worked / pace)
        # Of one type and several kinds, its minutes say when it ends: the newest items' mean, a
        # few seconds of a busy pass, is no floor under them.
        kinds = types_left or {}
        fitted = len(kinds) > 1 and len({one for one, _kind in kinds}) == 1
        if job_type is None or (slowest <= worked / pace and not fitted):
            return Priced(worked / pace, counting or not whole, pace, worked, None, read_seconds)
        swing = _swing(ledger, family, job_type, kinds, job.prices)
        return Priced(slowest, counting or not whole, pace, worked, None, read_seconds, swing)
    freed = None
    if read_seconds is not None and job.read_pace:
        cheaper = None
        if job.pool_bound:
            # The read's workers go to the passes when it ends, each its share by its work.
            freed = job.read_pace * worked / every
        else:
            # Beside a read from a share the passes wait on its files, not on workers: at its end
            # the workers none of them use go to them, each its share by its work, and its items
            # no longer wait on the share's places beside the read's.
            used = sum(_pace(ledger, one, None) or 0.0 for one in priced) + job.read_pace
            freed = max(0.0, job.workers - used) * worked / every
            cheaper = alone.get(family)
        seconds = time_left.after_the_read(worked, pace, read_seconds, freed, cheaper)
    return Priced(seconds, counting or not whole, pace, worked, freed, read_seconds)


def _task_against_done(
    ledger: Ledger,
    family: Family,
    mine: Mapping[Key, float],
    framed: Mapping[Key, float],
    prices: Mapping[Key, float],
) -> float:
    """What a task of the files left (`mine`, and as frames `framed`) costs over what one of those
    finished did, by their kinds' prices: a video costs many of a picture, and a long one many of
    a short one. 1.0 with a kind of either not known."""
    left: dict[str, float] = {}
    frames: dict[str, float] = {}
    types: dict[str, float] = {}
    for (job_type, kind), n in mine.items():
        if n > 0:
            left[kind] = left.get(kind, 0.0) + n
            frames[kind] = frames.get(kind, 0.0) + framed[(job_type, kind)]
            types[job_type] = types.get(job_type, 0.0) + n
    done = {kind: n for kind, n in ledger.kinds_done(family).items() if n > 0}

    def each(kinds: Mapping[str, float], read: Mapping[str, float]) -> float | None:
        items = {(one, kind): n * w for one, w in types.items() for kind, n in read.items()}
        cost, whole = time_left.priced_part(items, prices)
        return cost / sum(kinds.values()) if whole and cost > 0 and ANY_KIND not in kinds else None

    ahead, behind = each(left, frames), each(done, ledger.kinds_done(family, frames=True))
    return 1.0 if ahead is None or behind is None else ahead / behind


def _same_window(
    ledger: Ledger,
    family: Family,
    worked: float,
    pace: float,
    tasks: float | None,
    carried: float | None = None,
    kinds: Collection[str] = (),
) -> float:
    """The worker seconds left from the minutes the pace is read over: the tasks left at the tasks
    a second finished over those same minutes, times the pace, both as the frames read. Items
    priced at the newest few hundred finished, over a pace read across up to an hour, are two
    samples of different items; a task's products are counted as items, so the rate is of tasks. Unchanged with no `tasks`.
    With the `carried` files at that rate on top: the pass ends with them. Unchanged too where
    those minutes did other `kinds` of file."""
    if not tasks and not carried:
        return worked
    within = time_left.rate_over(worked / pace)
    rate = ledger.rate(family, time_left.TASKS, within)
    if rate is None or rate.per_second <= 0:
        return worked
    if kinds and len({*kinds, *ledger.kinds_done(family, within)} - {ANY_KIND}) > 1:
        tasks = None
    read = ledger.rate(family, time_left.FRAMES, within) if tasks else None
    own = worked if read is None or not tasks else pace * tasks / read.per_second
    return own + pace * (carried or 0.0) / rate.per_second


def _tasks_left(
    own: Mapping[Key, float], row: FamilyOfWork, work: Mapping[str, KindOfWork]
) -> float | None:
    """The pass's tasks left while a carrier of its products is going, a file a task however many
    of them it lacks; None otherwise, and for work of more than one kind."""
    if len({kind for _type, kind in own} - {ANY_KIND}) > 1 or _types_left(own, row, work):
        return None
    per_type: dict[str, float] = {}
    for (job_type, _kind), n in own.items():
        per_type[job_type] = per_type.get(job_type, 0.0) + n
    return max(per_type.values(), default=0.0) or None


def _carried_left(
    row: FamilyOfWork, work: Mapping[str, KindOfWork], own: Mapping[Key, float] | None = None
) -> float | None:
    """The files waiting for the row's carrier past those its own items wait in (`own`, a file
    of each type): files lacking only products of no type of the pass, which it still runs
    before it ends. None with none."""
    carriers = registered_product_carriers()
    per_type: dict[str, float] = {}
    for (job_type, _kind), n in (own or {}).items():
        per_type[job_type] = per_type.get(job_type, 0.0) + n
    mine = max(per_type.values(), default=0.0)
    waiting = [work[one].waiting or 0 for one in row.types if one in carriers and one in work]
    return max(0.0, max(waiting, default=0) - mine) or None


#: The hours back a type's pace is compared hour with hour, for how far the next may swing.
SWING_HOURS = 6
#: The most either side of the figure a swing reaches: the high end at most three times the low.
SWING_MOST = 3.0**0.5


def _slowest(
    ledger: Ledger,
    family: Family,
    left: Mapping[Key, float],
    prices: Mapping[Key, float],
    seconds: float,
) -> tuple[float, str | None]:
    """The seconds the slowest of the pass's types takes at what it finished over the span its
    pace is read over, each of its kinds at its own share of that time, and that type; a type
    that finished none is not timed."""
    found = ledger.type_seconds(family, left, prices, time_left.rate_over(seconds))
    return max(((took, one) for one, took in found.items()), default=(0.0, None))


def _swing(
    ledger: Ledger,
    family: Family,
    job_type: str,
    left: Mapping[Key, float],
    prices: Mapping[Key, float],
) -> float | None:
    """How far either side of its figure a type's finish may land, at least `time_left.RATIO`:
    with one kind `left`, the most its pace moved from one of its last hours to the next. Several
    kinds move the pace by their mix alone, and None leaves it to what the figures missed."""
    if sum(1 for one, _kind in left if one == job_type) > 1:
        return None
    hours = ledger.hours_explained(family, job_type, prices, SWING_HOURS)
    moved = max([max(a, b) / min(a, b) for a, b in pairwise(hours)], default=1.0)
    return min(SWING_MOST, max(time_left.RATIO, moved))


def _missed(family: Family, priced: Priced, now: float, left: float) -> float:
    """How far either side of its figure the row's range reaches: its own swing, or as far as its
    figures of the last hour missed, between `time_left.RATIO` and `SWING_MOST`."""
    if priced.swing is not None or priced.seconds is None:
        return priced.swing or time_left.RATIO
    missed = _STEADY.missed(family, now, priced.seconds, left)
    return min(SWING_MOST, max(time_left.RATIO, missed))


def _after_the_others(
    rows: Mapping[Family, FamilyOfWork],
    figs: Mapping[Family, Priced],
    settled: Collection[Family],
    ledger: Ledger,
    prices: Mapping[Key, float],
) -> dict[Family, Priced]:
    """`figs`, each pass timed at the pace it has now only until the last of the passes running
    beside it ends, and then at the pace it goes at by itself, where it has been measured. For a
    pool with workers to spare: what they share is the storage. Not while one of them has a cost
    that has not `settled`."""
    going = {one for one, row in rows.items() if row.running > 0}
    found = dict(figs)
    for one in going - {Family.SCAN}:
        mine = figs[one]
        others = [figs[other].seconds if other in settled else None for other in going - {one}]
        ends = [seconds for seconds in others if seconds is not None]
        if mine.seconds is None or not ends or len(ends) < len(others):
            continue
        beside = max(ends)
        quicker = ledger.quicker_alone(one, prices) if mine.seconds > beside else None
        if quicker is not None:
            found[one] = mine._replace(seconds=beside + (mine.seconds - beside) / quicker)
    return found


def _spare(rows: Mapping[Family, FamilyOfWork], workers: int) -> bool:
    """Whether the pool has more workers idle than the read keeps busy: then nothing waits on a
    worker, and the read's end frees none that a pass would take. Beside a read from a share the
    idle workers are the share's doing, and its end makes the passes' items cheaper: not this."""
    running = sum(row.running for row in rows.values())
    reading = rows[Family.SCAN].running if Family.SCAN in rows else 0
    idle = workers - running
    return idle > 0 and idle >= reading


def _types_left(
    own: Mapping[Key, float], row: FamilyOfWork, work: Mapping[str, KindOfWork]
) -> dict[Key, float]:
    """The pass's files left by type and kind, none while a carrier of its products is going: its
    files are then the carrier's, priced by `_carried_prices`."""
    carriers = registered_product_carriers()
    if any(
        (kind := work.get(one)) is not None and kind.outstanding
        for one in carriers & set(row.types)
    ):
        return {}
    return {key: n for key, n in own.items() if n > 0}


#: The most the end with every picture at a video's cost may be of the one with none, to be said
#: first: a range shown goes on with the bounds however far apart they get.
PICTURES_APART = 3.0


def _with_the_pictures(
    priced: Priced, bounds: tuple[float, float] | None, showing: bool
) -> tuple[float, float] | None:
    """The true bounds of a pass whose pictures have no price yet: done with them in no time, or
    with each at what a video costs. None where those say too little."""
    if priced.seconds is None or not priced.pace or priced.most is None:
        return None
    low, high = bounds or (priced.seconds, priced.seconds)
    high += priced.most / priced.pace
    return (low, high) if showing or 0 < high <= low * PICTURES_APART else None


def _shown(
    answer: dict[str, FamilyOfWork],
    family: Family,
    row: FamilyOfWork,
    priced: Priced,
    now: float,
    ledger: Ledger,
    bounds: tuple[float, float] | None = None,
) -> None:
    """The row's time, steadied; while it has none, how long until it has. Only the least the work
    takes (a kind not priced yet, files not all counted) is no range to say: it is calculating.
    A pass beside others on the pool says its `bounds` (`_bounds`), and so does one whose pictures
    have no price yet (`_with_the_pictures`)."""
    if priced.seconds is None or (priced.at_least and bounds is None):
        # A pass running with a range shown keeps it, counted down: a poll whose figure dropped out
        # (its rate between windows, another pass's run beginning) does not turn it to Calculating.
        if row.running > 0:
            _unsettled(answer, family, row, now, ledger)
            return
        answer[family.value] = row.model_copy(
            update={
                "quick_seconds": None,
                "slow_seconds": None,
                **_calculating(ledger, family),
            }
        )
        return
    seconds, swing = priced.seconds, _missed(family, priced, now, row.waiting)
    if bounds is not None:
        # The pass's own swing either side, as a pass alone has always said.
        # The end with every picture at a video's cost is past any swing already.
        most = bounds[1] if priced.at_least else bounds[1] * swing
        quick, slow = _STEADY.contain(family, now, bounds[0] / swing, most)
    else:
        quick, slow = _STEADY.show(family, now, seconds / swing, seconds * swing, row.waiting)
    answer[family.value] = row.model_copy(
        update={"quick_seconds": int(quick), "slow_seconds": int(slow)}
    )


def _logged(row: FamilyOfWork) -> str | None:
    """A row's reason for the log, which counts the library folders the row names."""
    if not row.waiting_for:
        return row.reason
    return f"Waiting to reconnect to library folders: {len(row.waiting_for)}"


async def say(
    answer: Mapping[str, FamilyOfWork], ledger: Ledger, figures: Mapping[str, Priced]
) -> None:
    """Each priced row's time as the screen shows it, after every rule that moves it, in its run's
    `ledger.said` line with the figures it was priced from; only a window or a stop is scored."""
    _LAST_SAID[0] = time.monotonic()
    for key, row in answer.items():
        if key not in figures and key in _FAMILY_KEYS:
            ledger.row(
                Family(key),
                reason=_logged(row),
                unknown=row.time_unknown,
                quick=row.quick_seconds,
                slow=row.slow_seconds,
                outstanding=row.outstanding,
                running=row.running,
                waiting=row.waiting,
                done=row.done,
                total=row.total,
            )
    for key, priced in figures.items():
        row = answer[key]
        family = Family(key)
        if row.time_unknown == STALLED:
            await ledger.said(
                family, None, None, None, row.waiting, done=row.done, files_left=priced.files
            )
            continue
        quick, slow = row.quick_seconds, row.slow_seconds
        unknown = quick is None or slow is None
        await ledger.said(
            family,
            quick,
            slow,
            None if unknown else time_left.window_of(quick or 0, slow or 0),
            row.waiting,
            done=row.done,
            pace=priced.pace,
            work=priced.work,
            freed=priced.freed,
            seconds=priced.seconds,
            read=priced.read,
            measuring=unknown,
            files_left=priced.files,
        )


def _said_stalled(row: FamilyOfWork) -> FamilyOfWork:
    return row.model_copy(
        update={
            "quick_seconds": None,
            "slow_seconds": None,
            "time_unknown": STALLED,
            "no_end": NoEnd.STALLED,
        }
    )


def _settling(ledger: Ledger, left: float) -> float | None:
    """Files a second the read settles while not one of its tasks finishes: files with nothing in
    them to read. It has not stopped, and that fall is its pace. None where it is not so."""
    falling = _read_falling(left, time.monotonic())
    still = (ledger.stopped_for(Family.SCAN) or 0.0) >= time_left.STALLED_AFTER
    return falling if still else None


async def priced_together(
    answer: dict[str, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    ledger: Ledger,
    workers: int,
    pool_bound: bool,
    alone: Collection[str] = (),
    carried: Mapping[Family, Elsewhere] | None = None,
    **also: Any,
) -> dict[str, FamilyOfWork]:
    """`_priced_each` of each pass's own tasks' files; then a pass some of whose files another
    pass's tasks do (`carried`) ends no sooner than those."""
    elsewhere = carried or {}
    work = less(work, elsewhere)
    answer = await _priced_each(answer, work, kinds, ledger, workers, pool_bound, alone, **also)
    for family, other in elsewhere.items():
        row = answer.get(family.value)
        if row is None or row.reason is not None or family.value in alone:
            continue
        if row.time_unknown != STALLED:
            theirs = await _of_the_maker(answer, family, other, ledger, workers)
            own = any((work[one].waiting or 0) > 0 for one in row.types if one in work)
            answer[family.value] = last_of(row, [row, theirs] if own else [theirs])
    return answer


async def _of_the_maker(
    answer: dict[str, FamilyOfWork], family: Family, other: Elsewhere, ledger: Ledger, workers: int
) -> FamilyOfWork:
    """When the tasks of another pass that do this one's files are done with them. The maker's own
    time, while they are its work too; else, they do this pass's files alone, at what the newest
    of them cost."""
    maker = answer.get(other.maker.value)
    if maker is not None and maker.outstanding > 0 and maker.waiting > 0:
        return maker
    row = answer[family.value]
    found = await ledger.estimate(
        family,
        [],
        left=other.left,
        at_once=workers,
        tasks=other.tasks or None,
        frames=other.frames,
    )
    now = time.monotonic()
    if found is not None:
        quick, slow = _STEADY.show(
            family, now, found.quick_seconds, found.slow_seconds, float(other.left)
        )
        return with_time(row, replace(found, quick_seconds=int(quick), slow_seconds=int(slow)))
    # Its own ledger has none of these tasks: what has finished of them is in their pass's.
    _unsettled(answer, family, row, now, ledger, measured=other.maker)
    return answer[family.value]


def _each_priced(
    rows: Mapping[Family, FamilyOfWork],
    own: Mapping[Family, Mapping[Key, float]],
    framed: Mapping[Family, Mapping[Key, float]],
    read: Mapping[Key, float],
    work: Mapping[str, KindOfWork],
    prices: Mapping[Key, float],
    price: Callable[..., Priced],
    tasks: Mapping[Family, float | None],
    counting: Collection[Family],
    ledger: Ledger,
) -> dict[Family, Priced]:
    """Each row's figure by itself, before what the others and the pool say of it: its `own` files
    left, and those `framed`, as the frames they are read by."""
    figs: dict[Family, Priced] = {}
    for family, row in rows.items():
        mine = own.get(family, {})
        frames = framed.get(family, {})
        types_left = _types_left(read if family is Family.SCAN else frames, row, work)
        carried = _carried_left(row, work, mine)
        said = price(
            family,
            types_left=types_left,
            tasks=tasks.get(family),
            carried=carried,
            kinds_left={kind for _type, kind in mine} - {ANY_KIND},
        )
        if ledger.throughput(family).one_at_a_time and _mostly_queued(row, work):
            # What it has finished ran one at a time, and what is left will not.
            said = said._replace(seconds=None, pace=None)
        most = None
        if said.at_least and family not in counting:
            # A picture at what a whole video costs, not a frame of one.
            a_file = {
                key: prices[key] * frames[key] / n for key, n in mine.items() if key in prices
            }
            most = time_left.pictures_at_most(mine, {**prices, **a_file})
        against = _task_against_done(ledger, family, mine, frames, prices)
        figs[family] = said._replace(files=files_left(row, work), most=most, against=against)
    return figs


async def _priced_each(
    answer: dict[str, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    ledger: Ledger,
    workers: int,
    pool_bound: bool,
    alone: Collection[str] = (),
    counting: Collection[Family] = (),
    figures: dict[str, Priced] | None = None,
    unread: FilesToRead | None = None,
    recount: float | None = None,
    frames: Mapping[Key, float] | None = None,
) -> dict[str, FamilyOfWork]:
    """Each row at its own pace measured across its runs, else "Measuring."; `alone` rows keep their
    own. The time of a row still `counting` is the least the files counted so far take. What each
    row was priced from goes in `figures`, for `say`. `recount` is given while the count is older than a run's end: a row then keeps what it showed."""
    figures = {} if figures is None else figures
    rows = {one: answer[one.value] for one in LONG_PASSES if one.value in answer}
    stopped = _all_stopped(rows, ledger)
    reading = Family.SCAN in rows and rows[Family.SCAN].waiting > 0
    own, in_line = _own_work(rows, work, kinds)
    framed = {family: by_frames(mine, frames or {}, ledger) for family, mine in own.items()}
    passes = _together(framed.values())
    prices = at_their_like(_carried_prices(ledger.prices(), rows, work, kinds), own)
    prices = _with_the_few(prices, own, ledger)
    prices = time_left.pictures_apart(prices, passes)
    read = _left([PROBE], work, kinds) if reading else {}
    if (settling := _settling(ledger, sum(read.values()))) is not None:
        stopped.discard(Family.SCAN)
    read_pace = _pace(ledger, Family.SCAN, time_left.work(read, prices))
    read_bytes, bytes_pace, files_pace = _read_in_bytes(ledger, unread, read_pace, read, prices)
    job = Import(
        read=read,
        passes=passes,
        prices=prices,
        workers=workers,
        queued=in_line,
        read_pace=read_pace,
        pool_bound=pool_bound,
        read_bytes=read_bytes,
        bytes_pace=bytes_pace,
        files_pace=files_pace,
    )
    read_seconds = time_left.read_seconds(job) if reading and Family.SCAN not in stopped else None
    if read_seconds is None and settling is not None and Family.SCAN not in counting:
        read_seconds = sum(read.values()) / settling
    # A kind nothing has priced yet is left out: the rest is the least the pass takes.
    priced = {family: _fitted(ledger, family, mine, prices) for family, mine in framed.items()}
    by_itself = _with_no_read(ledger, rows, work, kinds, prices, framed)
    spare = pool_bound and _spare(rows, workers)
    tasks = {family: _tasks_left(mine, rows[family], work) for family, mine in framed.items()}
    items = {family: sum(mine.values()) for family, mine in own.items()}
    price = partial(_seconds, ledger=ledger, job=job, read_seconds=read_seconds, priced=priced)
    price = partial(price, uncounted=counting, alone=by_itself, spare=spare, items=items)
    figs = _each_priced(rows, own, framed, read, work, prices, price, tasks, counting, ledger)
    settled = _settled(rows, figs, now := time.monotonic(), ledger)
    figs = _after_the_others(rows, figs, settled, ledger, prices) if spare else figs
    bounds = _bounds(rows, figs, stopped, ledger, settled, work, workers) if pool_bound else {}
    for family, row in rows.items():
        said = figs[family]
        if family in stopped:
            _forget(family)
            answer[family.value] = _said_stalled(row)
            figures[family.value] = said
            continue
        at_rest = 0 < row.waiting_files <= row.waiting_for_task
        others = family.value in alone or at_rest or bool(row.time_unknown or row.reason)
        if others or min(row.waiting, row.outstanding) <= 0 or recount is not None:
            _between(answer, family, row, now, ledger, others=others)
            continue
        if family is not Family.SCAN and family not in settled:
            said = said._replace(seconds=None)
        within = bounds.get(family)
        if said.at_least:
            within = _with_the_pictures(said, within, _STEADY.held(family, now) is not None)
        _shown(answer, family, row, said, now, ledger, within)
        figures[family.value] = said
    return answer


def _between(
    answer: dict[str, FamilyOfWork],
    family: Family,
    row: FamilyOfWork,
    now: float,
    ledger: Ledger,
    *,
    others: bool,
) -> None:
    """A row with nothing queued this moment, or whose count is from before a run's end: its range
    waits out the moment, and ends with its run. One with words of `others` lets its range go."""
    if others:
        _forget(family)
    elif min(row.waiting, row.outstanding) > 0 or (row.waiting > 0 and _going_on(ledger, family)):
        _unsettled(answer, family, row, now, ledger)
    elif not _going_on(ledger, family):
        _forget(family)


def _forget(family: Family) -> None:
    _STEADY.forget(family)


def files_left(row: FamilyOfWork, work: Mapping[str, KindOfWork]) -> int:
    """The row's files left: a task makes every product a file lacks, so the most files any one of
    its types waits for, not their sum."""
    return max((kind.waiting or 0 for one in row.types if (kind := work.get(one))), default=0)


def _mostly_queued(row: FamilyOfWork, work: Mapping[str, KindOfWork]) -> bool:
    """Whether most of the row's files left have a task of their own in the queue."""
    apart = [one for one in row.types if one in work and one not in registered_alone()]
    return 2 * sum(work[one].outstanding for one in apart) > files_left(row, work)


def _unsettled(
    answer: dict[str, FamilyOfWork],
    family: Family,
    row: FamilyOfWork,
    now: float,
    ledger: Ledger,
    *,
    measured: Family | None = None,
) -> None:
    """A row while the count of what waits is older than a run's end: the range it showed, counted
    down, else what a row with no range says until the count lands, never a figure priced from
    the old count. `measured` is the pass whose tasks do its files, where that is another's."""
    held = _STEADY.held(family, now)
    update: dict[str, object] = {}
    if held is not None:
        update |= {"quick_seconds": int(held[0]), "slow_seconds": int(held[1])}
    else:
        update |= {
            "quick_seconds": None,
            "slow_seconds": None,
            **_calculating(ledger, measured or family),
        }
    answer[family.value] = row.model_copy(update=update)


def _calculating(ledger: Ledger, family: Family) -> dict[str, object]:
    """What a row says while it has no range: that nothing of its work has finished yet, or that
    it is measuring. One answer for a row priced and a row whose count is being taken again, so
    the two never take turns on screen, and no clock: when a rate is quoted is the work's."""
    if ledger.ready_in(family) is None:
        return {"time_unknown": FIRST_FILES, "no_end": NoEnd.FIRST_FILES}
    return {"time_unknown": time_left.MEASURING, "no_end": NoEnd.MEASURING}
