# SPDX-License-Identifier: AGPL-3.0-or-later
"""Time left on the read and each pass after it: each its own work at its own measured pace, a pass
taking its share of the read's workers once the read ends, and none sooner than the read."""

from __future__ import annotations

import math
import time
from collections.abc import Collection, Iterable, Mapping
from functools import partial
from itertools import pairwise
from typing import NamedTuple

from sift.kernel.jobs import registered_product_carriers, time_left
from sift.kernel.jobs.families import LONG_PASSES, Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.time_left import ANY_KIND, Import, Key
from sift.slices.media_jobs.activity_wire import FamilyOfWork, KindOfWork
from sift.slices.media_jobs.job_types import PROBE

#: What a row says in place of a time while it has stopped.
STALLED = "Waiting for other work."

_STEADY = time_left.Steady()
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


def _stopped(row: FamilyOfWork, ledger: Ledger, family: Family) -> bool:
    gone = ledger.stopped_for(family)
    return (
        row.outstanding > 0
        and row.running == 0
        and row.reason is None
        and gone is not None
        and gone >= time_left.STALLED_AFTER
    )


def _own_work(
    rows: Mapping[Family, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    standing: Mapping[str, int] | None,
) -> tuple[dict[Family, dict[Key, float]], dict[Key, float], dict[str, int]]:
    """Each pass's own items left less its task's files, all of them together, and their queues."""
    passes: dict[Key, float] = {}
    queued: dict[str, int] = {}
    own: dict[Family, dict[Key, float]] = {}
    for family, row in rows.items():
        if family is Family.SCAN:
            continue
        # A sub-task switched off never runs, so its waiting files have no price to wait for.
        off = {part.type for part in row.parts if not part.on}
        types = [one for one in row.types if one in work and one not in off]
        left = _left(_without_carriers(types, work), work, kinds)
        whole = sum(left.values())
        share = max(0.0, whole - (standing or {}).get(family.value, 0)) / whole if whole else 0.0
        own[family] = {key: n * share for key, n in left.items()}
        for key, n in own[family].items():
            passes[key] = passes.get(key, 0.0) + n
        queued.update({one: work[one].outstanding for one in types})
    return own, passes, queued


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
    #: How far either side of `seconds` the range reaches.
    swing: float = time_left.RATIO
    #: The files left, a task each however many of the row's products a file lacks.
    files: int | None = None


def _seconds(
    family: Family,
    ledger: Ledger,
    job: Import,
    read_seconds: float | None,
    priced: Mapping[Family, tuple[float, bool]],
    counting: bool,
    alone: Mapping[Family, float],
    items: Mapping[Family, float],
    types_left: Mapping[str, float] | None = None,
    spare: bool = False,
    tasks: float | None = None,
) -> Priced:
    """A row's seconds left, and what they were priced from: `alone` is each pass's work priced
    as it costs with no read beside it, `items` its items left. With `spare` workers in a pool
    the read is bound by, nothing waits on a worker: no type of the row goes faster when the read
    or a sibling type ends, so the row ends with its slowest of `types_left` at its own pace."""
    if family is Family.SCAN:
        work = time_left.work(job.read, job.prices)
        if spare and read_seconds is not None:
            slowest, job_type = _slowest(ledger, family, types_left or {}, read_seconds)
            if job_type is not None and slowest > read_seconds:
                swing = _swing(ledger, family, job_type)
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
    worked = _same_window(ledger, family, worked, pace, tasks)
    seconds: float | None = worked / pace
    if spare:
        slowest, job_type = _slowest(ledger, family, types_left or {}, worked / pace)
        if job_type is None or slowest <= worked / pace:
            return Priced(worked / pace, counting or not whole, pace, worked, None, read_seconds)
        swing = _swing(ledger, family, job_type)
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


def _same_window(
    ledger: Ledger, family: Family, worked: float, pace: float, tasks: float | None
) -> float:
    """The worker seconds left from the minutes the pace is read over: the tasks left at the tasks
    a second finished over those same minutes, times the pace. Items priced at the newest few
    hundred finished, over a pace read across up to an hour, are two samples of different items.
    Unchanged with no `tasks`: work of several kinds keeps its prices by kind."""
    if not tasks:
        return worked
    rate = ledger.rate(family, time_left.ITEMS, time_left.rate_over(worked / pace))
    if rate is None or rate.per_second <= 0:
        return worked
    return pace * tasks / rate.per_second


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


#: The hours back a type's pace is compared hour with hour, for how far the next may swing.
SWING_HOURS = 6
#: The most either side of the figure a swing reaches: the high end at most three times the low.
SWING_MOST = 3.0**0.5


def _slowest(
    ledger: Ledger, family: Family, types_left: Mapping[str, float], seconds: float
) -> tuple[float, str | None]:
    """The seconds the slowest of the pass's types takes at the files a second it finished over
    the span its pace is read over, and that type; a type that finished none is not timed."""
    found = ledger.done_by_type(family, time_left.rate_over(seconds))
    if found is None or found[1] < time_left.PACE_AT_LEAST:
        return 0.0, None
    done, span = found
    timed = [(left * span / done[one], one) for one, left in types_left.items() if done.get(one)]
    return max(timed, default=(0.0, None))


def _swing(ledger: Ledger, family: Family, job_type: str) -> float:
    """How far either side of its figure a type's finish may land: the most its files a second
    moved from one whole hour to the next over its last hours, at least `time_left.RATIO`."""
    rates: list[float] = []
    for hour in range(SWING_HOURS):
        found = ledger.done_by_type(family, 3600.0, ending=3600.0 * hour)
        if found is None or found[1] < time_left.PACE_AT_LEAST or not found[0].get(job_type):
            break
        rates.append(found[0][job_type] / found[1])
    moved = [max(a, b) / min(a, b) for a, b in pairwise(rates)]
    return min(SWING_MOST, max([time_left.RATIO, *moved]))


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
) -> dict[str, float]:
    """The pass's files left by type, none while a carrier of its products is going: its files
    are then the carrier's, priced by `_carried_prices`."""
    carriers = registered_product_carriers()
    if any(
        (kind := work.get(one)) is not None and kind.outstanding
        for one in carriers & set(row.types)
    ):
        return {}
    out: dict[str, float] = {}
    for (job_type, _kind), n in own.items():
        out[job_type] = out.get(job_type, 0.0) + n
    return out


def _shown(
    answer: dict[str, FamilyOfWork],
    family: Family,
    row: FamilyOfWork,
    priced: Priced,
    now: float,
    ledger: Ledger,
) -> None:
    """The row's time, steadied; while it has none, how long until it has. Only the least the work
    takes (a kind not priced yet, files not all counted) is no range to say: it is calculating."""
    if priced.seconds is None or priced.at_least:
        # The range shown before keeps its hold: one poll without a figure does not reset it.
        due = ledger.ready_in(family)
        answer[family.value] = row.model_copy(
            update={
                "quick_seconds": None,
                "slow_seconds": None,
                "time_unknown": time_left.MEASURING,
                "calculating_seconds": None if due is None else math.ceil(due),
            }
        )
        return
    seconds, swing = priced.seconds, priced.swing
    quick, slow = _STEADY.show(family, now, seconds / swing, seconds * swing)
    answer[family.value] = row.model_copy(
        update={"quick_seconds": int(quick), "slow_seconds": int(slow)}
    )


async def say(
    answer: Mapping[str, FamilyOfWork], ledger: Ledger, figures: Mapping[str, Priced]
) -> None:
    """Each priced row's time as the screen shows it, after every rule that moves it, in its run's
    `ledger.said` line with the figures it was priced from; only a window or a stop is scored."""
    _LAST_SAID[0] = time.monotonic()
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


async def priced_together(
    answer: dict[str, FamilyOfWork],
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    ledger: Ledger,
    workers: int,
    pool_bound: bool,
    alone: Collection[str] = (),
    standing: Mapping[str, int] | None = None,
    counting: bool = False,
    figures: dict[str, Priced] | None = None,
    unread: FilesToRead | None = None,
    recount: float | None = None,
) -> dict[str, FamilyOfWork]:
    """Each row at its own pace measured across its runs, else "Measuring."; `alone` rows keep their
    own, `standing` files wait for their task. While a walk is `counting`, each time is the least
    the files counted so far take. What each row was priced from goes in `figures`, for `say`.
    `recount` is the seconds until the count of what waits lands again after a run's end: until
    then a row keeps the range it showed, or is "Measuring.", and is not scored."""
    figures = {} if figures is None else figures
    families = [one for one in LONG_PASSES if one.value in answer]
    rows = {one: answer[one.value] for one in families}
    stopped = {one for one, row in rows.items() if _stopped(row, ledger, one)}
    prices = _carried_prices(ledger.prices(), rows, work, kinds)
    reading = Family.SCAN in rows and rows[Family.SCAN].waiting > 0
    own, passes, queued = _own_work(rows, work, kinds, standing)
    read = _left([PROBE], work, kinds) if reading else {}
    read_pace = _pace(ledger, Family.SCAN, time_left.work(read, prices))
    read_bytes, bytes_pace, files_pace = _read_in_bytes(ledger, unread, read_pace, read, prices)
    job = Import(
        read=read,
        passes=passes,
        prices=prices,
        workers=workers,
        queued=queued,
        read_pace=read_pace,
        pool_bound=pool_bound,
        read_bytes=read_bytes,
        bytes_pace=bytes_pace,
        files_pace=files_pace,
    )
    read_seconds = time_left.read_seconds(job) if reading and Family.SCAN not in stopped else None
    # A kind nothing has priced yet is left out: what the rest takes is the least the pass can.
    priced = {family: time_left.priced_part(mine, prices) for family, mine in own.items()}
    after = {**prices, **_carried_prices(ledger.prices(alone=True), rows, work, kinds)}
    by_itself = {family: time_left.priced_part(mine, after)[0] for family, mine in own.items()}
    items = {family: sum(mine.values()) for family, mine in own.items()}
    spare = pool_bound and _spare(rows, workers)
    now = time.monotonic()
    tasks = {family: _tasks_left(mine, rows[family], work) for family, mine in own.items()}
    price = partial(_seconds, ledger=ledger, job=job, read_seconds=read_seconds, priced=priced)
    price = partial(price, counting=counting, alone=by_itself, items=items, spare=spare)
    for family, row in rows.items():
        types_left = _types_left(read if family is Family.SCAN else own.get(family, {}), row, work)
        said = price(family, types_left=types_left, tasks=tasks.get(family))
        said = said._replace(files=files_left(row, work))
        if family in stopped:
            _STEADY.forget(family)
            answer[family.value] = row.model_copy(
                update={"quick_seconds": None, "slow_seconds": None, "time_unknown": STALLED}
            )
            figures[family.value] = said
            continue
        unqueued = min(row.waiting, row.outstanding) <= 0
        if unqueued or family.value in alone or row.time_unknown or row.reason:
            _STEADY.forget(family)
            continue
        if recount is not None:
            _unsettled(answer, family, row, now, recount)
            continue
        _shown(answer, family, row, said, now, ledger)
        figures[family.value] = said
    return answer


def files_left(row: FamilyOfWork, work: Mapping[str, KindOfWork]) -> int:
    """The row's files left: a task makes every product a file lacks, so the most files any one of
    its types waits for, not their sum."""
    return max((kind.waiting or 0 for one in row.types if (kind := work.get(one))), default=0)


def _unsettled(
    answer: dict[str, FamilyOfWork], family: Family, row: FamilyOfWork, now: float, recount: float
) -> None:
    """A row while the count of what waits is older than a run's end: the range it showed, counted
    down, else "Measuring." until the count lands, never a figure priced from the old count."""
    held = _STEADY.held(family, now)
    update: dict[str, object] = {}
    if held is not None:
        update |= {"quick_seconds": int(held[0]), "slow_seconds": int(held[1])}
    else:
        update |= {
            "quick_seconds": None,
            "slow_seconds": None,
            "time_unknown": time_left.MEASURING,
            "calculating_seconds": math.ceil(recount),
        }
    answer[family.value] = row.model_copy(update=update)
