# SPDX-License-Identifier: AGPL-3.0-or-later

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

STALLED = "Waiting for other work."
FIRST_FILES = "Estimating: waiting for the first files to finish"

_STEADY = time_left.Steady()
_FAMILY_KEYS = frozenset(one.value for one in LONG_PASSES)
_LAST_SAID = [-math.inf]


def said_within(seconds: float) -> bool:
    return time.monotonic() - _LAST_SAID[0] < seconds


def _left(
    types: Iterable[str], work: Mapping[str, KindOfWork], kinds: Mapping[str, Mapping[str, float]]
) -> dict[Key, float]:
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
    rate = ledger.rate(family, time_left.WORK)
    if rate is None or worked is None:
        return None if rate is None else rate.per_second
    longer = ledger.rate(family, time_left.WORK, time_left.rate_over(worked / rate.per_second))
    return (longer or rate).per_second


RAN_WITHIN = 60.0
LAST_RAN: dict[str, float] = {}


POOL_OVER = 600.0
POOL_FULL = 0.95
IDLE_FOR = 60.0
POOL_HELD = [False]


SETTLE_AFTER = 120.0
SETTLE_SHARE = 1 / 8
FIRST_PRICED: dict[Family, float] = {}


READ_LEFT: deque[tuple[float, float]] = deque()
READ_FELL = [-math.inf]


def _read_falling(files: float, now: float) -> float | None:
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
    worked, whole = time_left.priced_part(mine, prices)
    pace = _pace(ledger, family, worked)
    if not worked or not pace:
        return worked, whole
    types = {job_type for (job_type, _kind), n in mine.items() if n > 0}
    if len(types) != 1:
        return worked, whole
    found = ledger.fitted(family, prices, time_left.rate_over(worked / pace), types.pop())
    if found is None:
        return worked, whole
    return time_left.priced_part(mine, found.prices)[0], whole


def _at_its_cost(ledger: Ledger, family: Family, priced: Priced, tasks: float) -> float:
    left = priced.work or 0.0
    work = ledger.rate(family, time_left.WORK)
    each = ledger.rate(family, time_left.TASKS)
    if not left or not tasks or work is None or each is None or each.per_second <= 0:
        return left
    return min(left, tasks * priced.against * work.per_second / each.per_second)


def _going_on(ledger: Ledger, family: Family) -> bool:
    run = ledger.open_run(family)
    return run is not None and not run.stopped


def _settled(
    rows: Mapping[Family, FamilyOfWork],
    figs: Mapping[Family, Priced],
    now: float,
    ledger: Ledger,
) -> set[Family]:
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
    done = [ledger.throughput(one).worked_over(now, over) for one in LONG_PASSES]
    span = max((wall for _worked, wall in done), default=0.0)
    return sum(worked for worked, _wall in done) / span if span > 0 else 0.0


def _pool_is_the_bound(ledger: Ledger, now: float, workers: int) -> bool:
    if POOL_HELD[0]:
        POOL_HELD[0] = workers > 0 and _pool_rate(ledger, now, IDLE_FOR) > workers - 1
    else:
        POOL_HELD[0] = workers > 0 and _pool_rate(ledger, now, POOL_OVER) >= workers * POOL_FULL
    return POOL_HELD[0]


def _tasks_queued(row: FamilyOfWork, queued: Mapping[str, KindOfWork]) -> int:
    return sum(kind.waiting or 0 for one in row.types if (kind := queued.get(one)))


def _all_stopped(rows: Mapping[Family, FamilyOfWork], ledger: Ledger) -> set[Family]:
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
    queued: dict[str, int] = {}
    own: dict[Family, dict[Key, float]] = {}
    for family, row in rows.items():
        if family is Family.SCAN:
            continue
        off = {part.type for part in row.parts if not part.on}
        types = [one for one in row.types if one in work and one not in off]
        own[family] = _left(_without_carriers(types, work), work, kinds)
        queued.update({one: work[one].outstanding for one in types})
    return own, queued


def _together(each: Iterable[Mapping[Key, float]]) -> dict[Key, float]:
    found: dict[Key, float] = {}
    for mine in each:
        for key, n in mine.items():
            found[key] = found.get(key, 0.0) + n
    return found


def _with_the_few(
    prices: Mapping[Key, float], own: Mapping[Family, Mapping[Key, float]], ledger: Ledger
) -> dict[Key, float]:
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
    rate = ledger.rate(Family.SCAN, time_left.BYTES, over, filling=False)
    if rate is None:
        return None, None, None
    mean = rate.per_second * rate.seconds / rate.items
    return unread.bytes + max(0.0, files - unread.sized) * mean, rate.per_second, each.per_second


class Priced(NamedTuple):
    seconds: float | None
    at_least: bool
    pace: float | None = None
    work: float | None = None
    freed: float | None = None
    read: float | None = None
    swing: float | None = time_left.RATIO
    files: int | None = None
    most: float | None = None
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
        by_files = max(items[family] / each.per_second, read_seconds or 0.0)
        return Priced(by_files, counting, pace, None, None, read_seconds)
    if pace is None or not worked:
        return Priced(None, counting or not whole, pace, worked, None, read_seconds)
    worked = _same_window(ledger, family, worked, pace, tasks, carried, kinds_left)
    seconds: float | None = worked / pace
    if spare:
        slowest, job_type = _slowest(ledger, family, types_left or {}, job.prices, worked / pace)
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
            freed = job.read_pace * worked / every
        else:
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
    if len({kind for _type, kind in own} - {ANY_KIND}) > 1 or _types_left(own, row, work):
        return None
    per_type: dict[str, float] = {}
    for (job_type, _kind), n in own.items():
        per_type[job_type] = per_type.get(job_type, 0.0) + n
    return max(per_type.values(), default=0.0) or None


def _carried_left(
    row: FamilyOfWork, work: Mapping[str, KindOfWork], own: Mapping[Key, float] | None = None
) -> float | None:
    carriers = registered_product_carriers()
    per_type: dict[str, float] = {}
    for (job_type, _kind), n in (own or {}).items():
        per_type[job_type] = per_type.get(job_type, 0.0) + n
    mine = max(per_type.values(), default=0.0)
    waiting = [work[one].waiting or 0 for one in row.types if one in carriers and one in work]
    return max(0.0, max(waiting, default=0) - mine) or None


SWING_HOURS = 6
SWING_MOST = 3.0**0.5


def _slowest(
    ledger: Ledger,
    family: Family,
    left: Mapping[Key, float],
    prices: Mapping[Key, float],
    seconds: float,
) -> tuple[float, str | None]:
    found = ledger.type_seconds(family, left, prices, time_left.rate_over(seconds))
    return max(((took, one) for one, took in found.items()), default=(0.0, None))


def _swing(
    ledger: Ledger,
    family: Family,
    job_type: str,
    left: Mapping[Key, float],
    prices: Mapping[Key, float],
) -> float | None:
    if sum(1 for one, _kind in left if one == job_type) > 1:
        return None
    hours = ledger.hours_explained(family, job_type, prices, SWING_HOURS)
    moved = max([max(a, b) / min(a, b) for a, b in pairwise(hours)], default=1.0)
    return min(SWING_MOST, max(time_left.RATIO, moved))


def _missed(family: Family, priced: Priced, now: float, left: float) -> float:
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
    running = sum(row.running for row in rows.values())
    reading = rows[Family.SCAN].running if Family.SCAN in rows else 0
    idle = workers - running
    return idle > 0 and idle >= reading


def _types_left(
    own: Mapping[Key, float], row: FamilyOfWork, work: Mapping[str, KindOfWork]
) -> dict[Key, float]:
    carriers = registered_product_carriers()
    if any(
        (kind := work.get(one)) is not None and kind.outstanding
        for one in carriers & set(row.types)
    ):
        return {}
    return {key: n for key, n in own.items() if n > 0}


PICTURES_APART = 3.0


def _with_the_pictures(
    priced: Priced, bounds: tuple[float, float] | None, showing: bool
) -> tuple[float, float] | None:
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
    if priced.seconds is None or (priced.at_least and bounds is None):
        if row.running > 0:
            _unsettled(answer, family, row, now, ledger)
            return
        answer[family.value] = row.model_copy(
            update={
                "quick_seconds": None,
                "slow_seconds": None,
                **_estimating(ledger, family),
            }
        )
        return
    seconds, swing = priced.seconds, _missed(family, priced, now, row.waiting)
    if bounds is not None:
        most = bounds[1] if priced.at_least else bounds[1] * swing
        quick, slow = _STEADY.contain(family, now, bounds[0] / swing, most)
    else:
        quick, slow = _STEADY.show(family, now, seconds / swing, seconds * swing, row.waiting)
    answer[family.value] = row.model_copy(
        update={"quick_seconds": int(quick), "slow_seconds": int(slow)}
    )


def _logged(row: FamilyOfWork) -> str | None:
    if not row.waiting_for:
        return row.reason
    return f"Waiting to reconnect to library folders: {len(row.waiting_for)}"


async def say(
    answer: Mapping[str, FamilyOfWork], ledger: Ledger, figures: Mapping[str, Priced]
) -> None:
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
            said = said._replace(seconds=None, pace=None)
        most = None
        if said.at_least and family not in counting:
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
    if others:
        _forget(family)
    elif min(row.waiting, row.outstanding) > 0 or (row.waiting > 0 and _going_on(ledger, family)):
        _unsettled(answer, family, row, now, ledger)
    elif not _going_on(ledger, family):
        _forget(family)


def _forget(family: Family) -> None:
    _STEADY.forget(family)


def files_left(row: FamilyOfWork, work: Mapping[str, KindOfWork]) -> int:
    return max((kind.waiting or 0 for one in row.types if (kind := work.get(one))), default=0)


def _mostly_queued(row: FamilyOfWork, work: Mapping[str, KindOfWork]) -> bool:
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
    held = _STEADY.held(family, now)
    update: dict[str, object] = {}
    if held is not None:
        update |= {"quick_seconds": int(held[0]), "slow_seconds": int(held[1])}
    else:
        update |= {
            "quick_seconds": None,
            "slow_seconds": None,
            **_estimating(ledger, measured or family),
        }
    answer[family.value] = row.model_copy(update=update)


def _estimating(ledger: Ledger, family: Family) -> dict[str, object]:
    if ledger.ready_in(family) is None:
        return {"time_unknown": FIRST_FILES, "no_end": NoEnd.FIRST_FILES}
    return {"time_unknown": time_left.MEASURING, "no_end": NoEnd.MEASURING}
