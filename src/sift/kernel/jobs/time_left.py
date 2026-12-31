# SPDX-License-Identifier: AGPL-3.0-or-later
"""Time left priced as work: each item at what its type and media kind cost, done by the pool."""

from __future__ import annotations

import math
from collections import Counter, deque
from collections.abc import Collection, Hashable, Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field

#: Either side of the estimate: the range is the estimate over this to it times this.
RATIO = 1.3
#: A shown end moves only when the new figure is this far off it ...
MOVE_BY = 0.10
#: ... and has stayed off for this long, in seconds; one that falls, this long.
MOVE_AFTER = 60.0
MOVE_DOWN_AFTER = 30.0
#: A pass with work waiting, none running and nothing finished for this long has stopped.
STALLED_AFTER = 120.0
#: The live pace of a run is never read over less than this, in seconds.
PACE_AT_LEAST = 600.0
#: A price is quoted from this many items of a type and kind, over at most the newest `PRICED_OVER`.
FEWEST_PRICED = 10
PRICED_OVER = 200
#: How many presses a count of ended tasks is kept for.
PRESSES_COUNTED = 64
#: How far outside its words a said range may be from the real finish and still be right.
TOLERANCE = 60.0
#: The price of a type over every kind, for work whose kind nobody counted.
ANY_KIND = ""

Key = tuple[str, str]

#: What made the job running now: each model it ran and on what (device and group size), so a
#: price is never quoted over items made two ways. Set per job by the worker pool; a model run
#: adds to it from any thread the job's context was copied to.
MADE_WITH: ContextVar[set[str] | None] = ContextVar("made_with", default=None)


def made_with(what: str) -> None:
    """Note that the job running now ran `what` (a model, its device and its group size)."""
    found = MADE_WITH.get()
    if found is not None:
        found.add(what)


#: When each model last finished loading (`time.monotonic`), by its id.
_LOADED: dict[str, float] = {}


def loaded(model: str, now: float) -> None:
    """Note that `model` finished loading at `now`."""
    _LOADED[model] = now


def met_a_load(made: Iterable[str], began: float) -> bool:
    """Whether a task begun at `began` was under way while a model it ran was still loading. Its
    seconds hold a wait no later task has, so they are no price."""
    return any(began < _LOADED.get(model, -math.inf) for model in _by_model(made))


def _by_model(made: Iterable[str]) -> dict[str, str]:
    """Each model beside what it ran on, from `model@what`."""
    return {model: on for model, _at, on in (one.rpartition("@") for one in made)}


def made_another_way(was: Iterable[str], made: Iterable[str]) -> bool:
    """Whether a model both ran now runs on something else. A model only one of them ran says
    nothing: a reader runs only for a file the finder found text in."""
    before, now = _by_model(was), _by_model(made)
    return any(now[model] != on for model, on in before.items() if model in now)


def made_so_far(was: Iterable[str], made: Iterable[str]) -> frozenset[str]:
    """Every model either ran, on what it ran on last."""
    return frozenset(f"{model}@{on}" for model, on in (_by_model(was) | _by_model(made)).items())


#: The window's steps: up to how long, rounded out to how much. The screen says the middle of this
#: window as one figure, "about 12 hours" (`sayWindow`, `frontend/src/lib/shell/when.ts`), a span
#: only where the window is narrow: the window is what that "about" covers, and is what is scored.
_STEPS = ((3600.0, 300), (21600.0, 3600), (172800.0, 10800), (math.inf, 86400))
#: A high end under this is said as under a minute.
UNDER_A_MINUTE = 60.0
#: A low end of at least this is never rounded to nothing: it is rounded to `_STEPS`' first step.
LOW_KEPT_FROM = 300.0


def work(left: Mapping[Key, float], prices: Mapping[Key, float]) -> float | None:
    """Worker seconds of the items left, None where one has no price."""
    worked, whole = priced_part(left, prices)
    return worked if whole else None


def priced_part(left: Mapping[Key, float], prices: Mapping[Key, float]) -> tuple[float, bool]:
    """Worker seconds of the items left that have a price, and whether every one had."""
    total = 0.0
    whole = True
    for (job_type, kind), n in left.items():
        price = prices.get((job_type, kind), prices.get((job_type, ANY_KIND)))
        if price is None:
            whole = whole and n <= 0
            continue
        total += n * price
    return total, whole


def _pictures_unpriced(left: Mapping[Key, float], prices: Mapping[Key, float]) -> dict[Key, float]:
    """The pictures left of each type that has priced its videos and no picture."""
    return {
        (job_type, kind): n
        for (job_type, kind), n in left.items()
        if n > 0
        and kind == "image"
        and (job_type, kind) not in prices
        and (job_type, "video") in prices
    }


def pictures_apart(prices: Mapping[Key, float], left: Mapping[Key, float]) -> dict[Key, float]:
    """`prices`, with no pictures at the price over every kind while that is what the run's videos
    cost: a picture is one frame of what a pass reads many of in a video. They keep it where it
    adds no more than a figure's own swing (`RATIO`), and so does every other kind."""
    found = dict(prices)
    for (job_type, kind), n in _pictures_unpriced(left, prices).items():
        mine = {one: m for (of, one), m in left.items() if of == job_type and m > 0}
        every = found.pop((job_type, ANY_KIND), None)
        if every is None:
            continue
        rest = sum(m * prices.get((job_type, one), every) for one, m in mine.items() if one != kind)
        few = n < FEWEST_PRICED or n * every <= rest * (RATIO - 1)
        for one in mine:
            if one != kind or few:
                found.setdefault((job_type, one), every)
    return found


def pictures_at_most(left: Mapping[Key, float], prices: Mapping[Key, float]) -> float | None:
    """The most worker seconds the pictures with no price can take, each at what a video costs;
    None where anything else has no price, or nothing lacks one."""
    pictures = _pictures_unpriced(left, prices)
    others = {key: n for key, n in left.items() if key not in pictures}
    if not pictures or not priced_part(others, prices)[1]:
        return None
    return sum(n * prices[(job_type, "video")] for (job_type, _kind), n in pictures.items())


@dataclass(frozen=True, slots=True)
class Import:
    """What the read and the passes after it have left, and what the pool can do about it."""

    read: Mapping[Key, float]
    passes: Mapping[Key, float]
    prices: Mapping[Key, float]
    workers: int
    #: Jobs of each pass's type queued or running now.
    queued: Mapping[str, int] = field(default_factory=dict)
    #: Worker seconds of work per second the read has done, or None before it has a pace.
    read_pace: float | None = None
    #: False while the read waits on its share's places rather than on the pool's workers.
    pool_bound: bool = True
    #: The bytes of the files the read has left, and the bytes and the files a second it has read
    #: over the same minutes, where known.
    read_bytes: float | None = None
    bytes_pace: float | None = None
    files_pace: float | None = None


def per_file_and_byte(per_file: float, per_byte: float) -> float:
    """The read's seconds left where each file costs some seconds of its own and each byte some
    more: the time is a mix of the figure priced by files and the one priced by bytes, so lies
    between them, and their geometric middle is off by at most the root of their ratio."""
    return math.sqrt(per_file * per_byte)


def read_seconds(job: Import) -> float | None:
    """The read's seconds left at its own pace, None where it cannot be priced; bound by the pool,
    no sooner than all the work less what the passes have queued, over every worker. On a share
    with the bytes known, between its pace in files and its pace in bytes."""
    if not job.pool_bound and job.read_bytes is not None and job.bytes_pace and job.files_pace:
        files = sum(job.read.values())
        return per_file_and_byte(files / job.files_pace, job.read_bytes / job.bytes_pace)
    read = work(job.read, job.prices)
    if read is None or not job.read_pace:
        return None
    own = read / job.read_pace
    passes = work(job.passes, job.prices)
    if passes is None or not job.pool_bound:
        return own
    queued = sum(n * job.prices.get((t, ANY_KIND), 0.0) for t, n in job.queued.items())
    return max(own, (read + passes - queued) / max(1, job.workers))


def after_the_read(
    worked: float, pace: float, read: float, freed: float, alone: float | None = None
) -> float | None:
    """A pass's seconds left: `worked` worker seconds at its own `pace` while the read runs for
    `read` seconds, then at that and the `freed` worker seconds a second the read's end hands it.
    What is left at the read's end costs `alone`, the same items priced as they cost with no read
    beside them, where that is known: beside a read from a share they cost several times more."""
    if worked <= pace * read:
        return worked / pace if pace > 0 else 0.0
    after = pace + freed
    left = worked - pace * read
    if alone is not None and worked > 0:
        left = alone * left / worked
    return None if after <= 0 else read + left / after


#: What a rate is of: items finished, bytes read, worker seconds of finished work, or tasks.
ITEMS, BYTES, WORK, TASKS, FRAMES = 0, 1, 2, 3, 4

#: A family's rate is read over its newest this many seconds of having work due ...
RATE_OVER = 600.0
#: ... and there is none before this much of it, or before this many items finished in it: a
#: batch's first minute is its pipeline filling, measured 40 times slower than its second.
RATE_AFTER = 120.0
RATE_FEWEST = 20
#: Nor while the newest minute goes this many times faster than any before it: still filling.
RISING_AT_MOST = 2.0
#: Minutes older than this are not evidence of the pace now, however little of them was busy.
RATE_MINUTES_HELD = 60
#: A minute's own rate is read only with this much of it busy.
MINUTE_BUSY_AT_LEAST = 20.0
#: A family idle this long has finished its batch: the next one's pace is its own, so a share's
#: import is not quoted the pace of a local one before it.
BATCH_GAP_SECONDS = 120.0
#: Ticks further apart than this count as this much busy time: the process was not running.
TICK_AT_MOST = 15.0
#: What a row with work due says while no rate of its own has been measured yet.
MEASURING = "Estimating."
#: A rate is read over at most this share of the time it prices, within the minutes held: an hour
#: of a day's work, not its newest ten minutes, whose swings would move the finish by hours.
RATE_OVER_SHARE = 0.1


def rate_over(seconds: float) -> float:
    """The busy seconds a rate that prices this many seconds is read over."""
    return min(60.0 * RATE_MINUTES_HELD, max(RATE_OVER, seconds * RATE_OVER_SHARE))


@dataclass(frozen=True, slots=True)
class Rate:
    """What a family finished per second of the time it had work due (items, bytes or worker
    seconds)."""

    per_second: float
    items: float
    seconds: float


class Throughput:
    """One family's finished items and bytes by minute, with the seconds it had work due, across
    its runs: the rate is the work's, not one run's, so a pass that drains and refills keeps it."""

    def __init__(self) -> None:
        # [minute, busy seconds, items, bytes, worker seconds, tasks, frames]
        self._minutes: deque[list[float]] = deque(maxlen=RATE_MINUTES_HELD)
        #: Each of those minutes' tasks by kind of file, and the frames they read.
        self._kinds: dict[float, dict[str, list[float]]] = {}
        self._worked_at: float | None = None
        # When a rate was last said to be due (`ready_in`): it is quoted then, and never later.
        self._promised: float | None = None
        #: Everything held was finished by tasks of which only one runs at a time.
        self.one_at_a_time = False

    def _afresh(self) -> None:
        self._minutes.clear()
        self._kinds.clear()
        self._promised = None
        self.one_at_a_time = False

    def _now(self, now: float) -> list[float]:
        minute = now // 60
        while self._minutes and self._minutes[0][0] <= minute - RATE_MINUTES_HELD:
            self._kinds.pop(self._minutes.popleft()[0], None)
        if not self._minutes or self._minutes[-1][0] != minute:
            self._minutes.append([minute, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        return self._minutes[-1]

    def busy(self, now: float, seconds: float) -> None:
        if self._worked_at is not None and now - self._worked_at > BATCH_GAP_SECONDS:
            self._afresh()
        self._worked_at = now
        self._now(now)[1] += max(0.0, min(seconds, TICK_AT_MOST))

    def done(
        self,
        now: float,
        items: float,
        nbytes: float = 0.0,
        worked: float = 0.0,
        tasks: float = 0.0,
        kind: str = ANY_KIND,
        frames: float | None = None,
        *,
        one_at_a_time: bool = False,
    ) -> None:
        """Count a task's items. The first of a family's ordinary tasks after only those that run
        `one_at_a_time` starts its rate afresh: theirs is a single worker's."""
        if not one_at_a_time and self.one_at_a_time:
            self._afresh()
        elif one_at_a_time and not any(one[5] for one in self._minutes):
            self.one_at_a_time = True
        minute = self._now(now)
        frames = tasks if frames is None else frames
        minute[2] += items
        minute[3] += nbytes
        minute[4] += worked
        minute[5] += tasks
        minute[6] += frames
        by_kind = self._kinds.setdefault(minute[0], {}).setdefault(kind, [0.0, 0.0])
        by_kind[0] += tasks
        by_kind[1] += frames

    def kinds(self, now: float, over: float, *, frames: bool = False) -> dict[str, float]:
        """The tasks finished by kind of file, or the `frames` they read, over the minutes `rate`
        reads for `over`."""
        self._now(now)
        found: dict[str, float] = {}
        busy = 0.0
        for minute in reversed(self._minutes):
            if busy >= over:
                break
            busy += minute[1]
            for kind, done in self._kinds.get(minute[0], {}).items():
                found[kind] = found.get(kind, 0.0) + done[frames]
        return found

    def rate(
        self, now: float, of: int = ITEMS, over: float = RATE_OVER, *, filling: bool = True
    ) -> Rate | None:
        """The rate over the newest `over` busy seconds, or None before there is one to quote;
        `filling` False quotes it while the newest minute still outruns those before it."""
        busy, items, amount, rates = self._over(now, of, over)
        if amount <= 0 or busy <= 0:
            return None
        mean = amount / busy
        due = self._promised is not None and now >= self._promised
        if not due and (busy < RATE_AFTER or items < RATE_FEWEST):
            return None
        if not due and filling and len(rates) >= 2 and rates[0] > RISING_AT_MOST * max(rates[1:]):
            return None
        return Rate(mean, items, busy)

    def _over(self, now: float, of: int, over: float) -> tuple[float, float, float, list[float]]:
        """Busy seconds, items and amount over the newest `over` busy seconds, and the minutes'
        rates, newest first."""
        self._now(now)
        busy = items = amount = 0.0
        rates: list[float] = []
        for minute in reversed(self._minutes):
            if busy >= over:
                break
            seconds = minute[1]
            busy += seconds
            items += minute[2]
            amount += minute[2 + of]
            if seconds >= MINUTE_BUSY_AT_LEAST:
                rates.append(minute[2 + of] / seconds)
        return busy, items, amount, rates

    def worked_over(self, now: float, over: float) -> tuple[float, float]:
        """Worker seconds finished over the newest `over` wall seconds, the minute they begin in
        counted whole, and the wall seconds the minutes held reach back over. Only read: no
        minute is opened."""
        since = (now - over) // 60
        held = [minute for minute in self._minutes if minute[0] >= since]
        if not held:
            return 0.0, 0.0
        return sum(minute[4] for minute in held), now - held[0][0] * 60

    def ready_in(self, now: float) -> float | None:
        """Seconds until `rate` quotes one, never more than the last answer less the time since,
        and the rate is quoted when they run out; None while nothing has finished to say how long.
        A rate waits for `RATE_AFTER` busy seconds and `RATE_FEWEST` items at the pace so far."""
        if self.rate(now) is not None:
            return 0.0
        busy, items, _amount, _rates = self._over(now, ITEMS, RATE_OVER)
        if items <= 0 or busy <= 0:
            return None if self._promised is None else max(0.0, self._promised - now)
        need = max(RATE_AFTER - busy, (RATE_FEWEST - items) * busy / items, 0.0)
        # A rate the minutes would quote but for the newest outrunning them: a minute more.
        need = need or 60.0
        due = now + need
        self._promised = due if self._promised is None else min(self._promised, due)
        return max(0.0, self._promised - now)

    def clear(self) -> None:
        self._afresh()
        self._worked_at = None


#: A task by its type, the products it makes, in order, and its kind of file, empty where that is
#: not known: a preview costs many of a thumbnail, and a video many of a picture.
Task = tuple[str, tuple[str, ...], str]
#: The share of a press's tasks that may have no price yet, taken at the dearest: one in ten of
#: them videos among pictures is more of the time than all the pictures.
UNPRICED_SHARE = 0.02


def task_of(job_type: str, products: Iterable[str] | None = None, kind: str = "") -> Task:
    return job_type, tuple(sorted(products or ())), kind


def each_task(
    tasks: Mapping[Task, int],
    prices: Mapping[Task, float],
    workers: int,
    of: float | None = None,
) -> float | None:
    """The mean price of these tasks, or None while more than a few of them have none. `of` is how
    many tasks their press has had in all: the few are then a share of that, which does not shrink
    as the press goes, and a kind already finished still prices the rest."""
    known = {one: n for one, n in tasks.items() if one in prices and n > 0}
    whole = sum(n for n in tasks.values() if n > 0)
    unpriced = whole - sum(known.values())
    priced = prices if of is not None and not known else known
    if not priced or whole <= 0:
        return None
    if unpriced > max(workers, max(whole, of or 0) * UNPRICED_SHARE):
        return None
    dearest = max(prices[one] for one in priced)
    return (sum(n * prices[one] for one, n in known.items()) + unpriced * dearest) / whole


class TaskPace:
    """What the newest tasks cost, by task, and how many of a type went at once: a press's time
    left is its tasks left at both, so nothing it is told in products is priced as files."""

    def __init__(self) -> None:
        #: When each task ended (`time.monotonic`), the seconds a worker was on it, and the
        #: frames it read.
        self._cost: dict[Task, deque[tuple[float, float, float]]] = {}
        self._ran: dict[str, deque[tuple[float, float]]] = {}
        #: How many tasks of each type have ended, and how many had when a press was first read.
        self._ended: Counter[str] = Counter()
        self._ended_before: dict[tuple[str, float], int] = {}

    def done(
        self, task: Task, now: float, seconds: float, *, priced: bool = True, frames: float = 1.0
    ) -> None:
        """A task ended; one that is not `priced` counts as ended and says nothing of the cost."""
        self._ended[task[0]] += 1
        if not priced:
            return
        # Beside its kind's own, over every kind: what a row that names no kind is priced at.
        for kept in {task, task_of(task[0], task[1])}:
            self._cost.setdefault(kept, deque(maxlen=PRICED_OVER)).append((now, seconds, frames))
        self._ran.setdefault(task[0], deque(maxlen=PRICED_OVER)).append((now, seconds))

    def _ended_since(self, types: Iterable[str], press: float, since: float) -> int:
        """How many tasks of the press begun at `press` have ended: those since it was first read,
        and of those before, the newest that are still timed."""
        ended = 0
        for job_type in types:
            key = (job_type, press)
            if key not in self._ended_before:
                while len(self._ended_before) >= PRESSES_COUNTED:
                    del self._ended_before[next(iter(self._ended_before))]
                timed = sum(1 for at, _seconds in self._ran.get(job_type, ()) if at >= since)
                self._ended_before[key] = self._ended[job_type] - timed
            ended += self._ended[job_type] - self._ended_before[key]
        return ended

    def forget(self, job_type: str | None = None) -> None:
        """Drop what was timed, of one type where given: its tasks are made another way now."""
        for task in [one for one in self._cost if job_type in (None, one[0])]:
            del self._cost[task]
        for ran in [one for one in self._ran if job_type in (None, one)]:
            del self._ran[ran]

    def seconds(
        self,
        tasks: Mapping[Task, int],
        left: float,
        workers: int,
        since: float,
        press: float | None = None,
        frames: Mapping[Task, float] | None = None,
    ) -> tuple[float, int] | None:
        """The seconds `left` tasks of this mix take and how many it was read from, or None before
        enough have finished: the ones ended after `since` once a full round of the workers has,
        else the ones before. `press` names the press they are of (when it began, as it is kept),
        so the few with no price are a share of all it has had; `frames`, how many one of each
        task left reads."""
        types = {one[0] for one in tasks}
        ran = [one for job_type in types for one in self._ran.get(job_type, ())]
        own = [one for one in ran if one[0] >= since]
        fresh = len(own) >= max(FEWEST_PRICED, workers)
        prices = self.prices(types, since if fresh else None, frames)
        of = None
        if press is not None:
            of = sum(tasks.values()) + self._ended_since(sorted(types), press, since)
        each = each_task(tasks, prices, workers, of)
        if each is None:
            return None
        timed = own if fresh else ran
        return left * each / at_work(timed, workers), len(timed)

    def prices(
        self,
        types: Collection[str],
        since: float | None = None,
        frames: Mapping[Task, float] | None = None,
    ) -> dict[Task, float]:
        """The mean seconds of every task timed of these types, by those ended after `since` where
        enough have: one a press has finished still prices what is left. Of one whose `frames` are
        given, the seconds of that many frames at what a frame cost."""
        prices: dict[Task, float] = {}
        for task in [one for one in self._cost if one[0] in types]:
            kept = self._cost.get(task, ())
            mine = [] if since is None else [one for one in kept if one[0] >= since]
            sample = mine if len(mine) >= FEWEST_PRICED else kept
            if len(sample) >= FEWEST_PRICED:
                took = sum(seconds for _ended, seconds, _frames in sample)
                read = sum(one[2] for one in sample) / len(sample)
                prices[task] = took / len(sample) * (frames or {}).get(task, read) / read
        return prices


def at_work(ran: Sequence[tuple[float, float]], workers: int) -> float:
    """How many of these tasks went at once while any did, at most `workers`; the time with none
    under way (a pause, two runs apart) is left out. Read between the first of them to end and
    the longest of them before the last, where every task under way is one of these. Before there
    is that much, over them all less half of a task as one is met under way: the ones still
    going are beside the last of these and are not among them."""
    longest = max(seconds for _ended, seconds in ran)
    first = min(ended for ended, _seconds in ran)
    last = max(ended for ended, _seconds in ran) - longest
    whole = last - first >= longest
    spent = busy = 0.0
    upto = -math.inf
    for began, ended in sorted((ended - seconds, ended) for ended, seconds in ran):
        if whole:
            began, ended = max(began, first), min(ended, last)
        spent += max(0.0, ended - began)
        busy += max(0.0, ended - max(began, upto))
        upto = max(upto, ended)
    if not whole and spent > 0:
        busy -= sum(seconds * seconds for _ended, seconds in ran) / spent / 2
    return max(1.0, min(float(workers), spent / busy)) if busy > 0 else float(workers)


def band(seconds: float) -> tuple[float, float]:
    return seconds / RATIO, seconds * RATIO


def each_item(
    prices: Mapping[Key, float], job_types: Sequence[str], shares: Mapping[str, float]
) -> float | None:
    """Worker seconds one item of these types costs by the live sample, over the kinds left."""

    def of(kind: str) -> float | None:
        found = [
            price
            for one in job_types
            if (price := prices.get((one, kind), prices.get((one, ANY_KIND)))) is not None
        ]
        return sum(found) / len(found) if found else None

    total = 0.0
    for kind, share in (shares or {ANY_KIND: 1.0}).items():
        price = of(kind)
        if price is None:
            return None
        total += share * price
    return total


#: How hard a kind's fitted price is pulled to its live one: a price twice the live one costs as
#: much as this many whole minutes unexplained. On a recorded 11-hour pass of 10,600 videos and
#: 203,000 pictures, the videos first, its words held the end in 67.7% of minutes at 0.3, 69.6%
#: at 1, 71.1% at 10 and 71.2% at 30.
FIT_PULL = 10.0
#: The newest whole minutes of a run its kinds are fitted over: on the same pass 60 held 70.8% at
#: a median width of 3.3, 180 held 71.1% at 3.1, 360 held 72.1% at 3.4.
FIT_OVER = 180
#: The fewest minutes a kind's share is fitted from: on a recorded 25-minute pass the shares moved
#: by half from one minute to the next and its words held the end in 90% of polls against 94%;
#: from 30 they held in 94%, from 15 in 90%.
FIT_FEWEST = 30
#: The newest whole minutes whose work the fit must still explain in sum where it is not told the
#: span: the live pace's own.
FIT_HELD = 10


@dataclass(frozen=True, slots=True)
class Fit:
    """What a run's minutes say each key's item costs."""

    #: The elapsed seconds one item takes, at the pace of the newest minutes.
    elapsed: dict[Key, float]
    #: The live price moved by the fit, each type's newest minutes still costing what they did.
    prices: dict[Key, float]
    #: The seconds with work due of the newest minutes.
    busy: float


def fitted_elapsed(
    minutes: Sequence[tuple[Mapping[Key, float], float]],
    prices: Mapping[Key, float],
    held: int = FIT_HELD,
    pull: float = FIT_PULL,
) -> Fit | None:
    """What a run's whole minutes, oldest first, say an item of each priced key costs; None with
    no priced work in the newest `held` of them. Each minute's seconds are the sum over its items
    of what one takes. Fitted by least squares pulled to the live prices at the pace of the newest
    `held` minutes, each type's work over those kept: where every minute did the same mix, each
    is its live price at that pace."""
    # A minute with an item nothing prices cannot say what the priced ones cost.
    kept = [
        (counts, seconds)
        for counts, seconds in minutes
        if seconds > 0 and all(prices.get(key, 0) > 0 or n <= 0 for key, n in counts.items())
    ]
    keys = sorted({key for counts, _seconds in kept for key, n in counts.items() if n > 0})
    rows = [([float(counts.get(key, 0.0)) for key in keys], seconds) for counts, seconds in kept]
    recent = [sum(row[0][i] for row in rows[-held:]) for i in range(len(keys))]
    work = sum(n * prices[key] for n, key in zip(recent, keys, strict=True))
    busy = sum(seconds for _row, seconds in rows[-held:])
    if not keys or work <= 0 or busy <= 0:
        return None
    # Worker seconds a second: the workers the newest minutes kept busy.
    pace = work / busy
    prior = [prices[key] / pace for key in keys]
    groups = [key[0] for key in keys]
    fixed: set[int] = set() if len(rows) >= FIT_FEWEST else set(range(len(keys)))
    while True:
        found = _fit(rows, prior, recent, groups, pull, fixed)
        # A kind the minutes would price at nothing or less keeps its live price.
        negative = {i for i, e in enumerate(found) if e <= 0 and i not in fixed}
        if not negative:
            break
        fixed |= negative
    # A kind not in these minutes is taken at the newest minutes' pace.
    elapsed = {key: price / pace for key, price in prices.items()}
    elapsed.update(zip(keys, found, strict=True))
    moved = dict(prices)
    moved.update({key: prices[key] * e / p for key, e, p in zip(keys, found, prior, strict=True)})
    return Fit(elapsed, moved, busy)


def _fit(
    rows: Sequence[tuple[list[float], float]],
    prior: Sequence[float],
    recent: Sequence[float],
    groups: Sequence[str],
    pull: float,
    fixed: set[int],
) -> list[float]:
    """The elapsed price of each key: least squares over `rows` pulled to `prior`, the sum over
    the `recent` counts of each group's keys held at the prior's, the `fixed` keys at their prior."""
    free = [i for i in range(len(prior)) if i not in fixed]
    held = sorted({groups[i] for i in free if recent[i] > 0})
    size = len(free) + len(held)
    a = [[0.0] * (size + 1) for _ in range(size)]
    for counts, seconds in rows:
        residual = seconds - sum(n * p for n, p in zip(counts, prior, strict=True))
        for r, i in enumerate(free):
            if counts[i]:
                for c, j in enumerate(free):
                    a[r][c] += counts[i] * counts[j]
                a[r][size] += counts[i] * residual
    for r, i in enumerate(free):
        a[r][r] += pull * 3600.0 / prior[i] ** 2
        if groups[i] in held:
            row = len(free) + held.index(groups[i])
            a[r][row] = a[row][r] = recent[i]
    # Prices lie many orders of magnitude apart, and so do the squares above: each unknown is
    # solved in its own size, so no pivot is small because of the unit it is in.
    sizes = [1 / math.sqrt(a[r][r]) for r in range(len(free))]
    for row in range(len(free), size):
        sizes.append(1 / math.hypot(*(a[row][c] * sizes[c] for c in range(len(free)))))
    for r in range(size):
        a[r] = [x * sizes[r] * s for x, s in zip(a[r], [*sizes, 1.0], strict=True)]
    solved = _solve(a)
    found = list(prior)
    for r, i in enumerate(free):
        found[i] = prior[i] + solved[r] * sizes[r]
    return found


def _solve(a: list[list[float]]) -> list[float]:
    """The solution of the augmented square system `a`, by elimination. It always has one: the
    pull gives every price a square of its own, and no two groups hold the same price."""
    size = len(a)
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(size):
            if r != col and a[r][col]:
                ratio = a[r][col] / a[col][col]
                a[r] = [x - ratio * y for x, y in zip(a[r], a[col], strict=True)]
    return [a[r][size] / a[r][r] for r in range(size)]


def measured(work_seconds: float, rate: float | None, workers: int) -> tuple[int, int]:
    """The window of this much work at the run's measured rate, else spread over the workers."""
    quick, slow = band(work_seconds / (rate or max(1, workers)))
    return int(quick), int(slow)


def window_of(quick: float, slow: float) -> tuple[int, int]:
    """The window the words stand for: what the "about" of the figure in its middle covers."""
    if slow < UNDER_A_MINUTE:
        return 0, 60
    if slow <= 300:
        return 0, 300
    step = next(step for up_to, step in _STEPS if slow <= up_to)
    low = quick // step * step
    if low == 0 and quick >= LOW_KEPT_FROM:
        finest = _STEPS[0][1]
        low = quick // finest * finest
    return int(low), int(math.ceil(slow / step) * step)


def holds(quick: float, slow: float, seconds: float) -> bool:
    """Whether the window the words of this range stand for holds this figure."""
    low, high = window_of(quick, slow)
    return low <= seconds <= high


#: A shown range moves at most this many times nearer the figure in one move, and at most one
#: move a `MOVE_AFTER`, while the work left is within that many times what it was: a figure that
#: jumps because the newest files were cheaper is followed a step at a time, not believed immediately.
MOVE_MOST = 1.5
#: A figure's miss is read over the figures of this many seconds back ...
MISSED_OVER = 3600.0
#: ... each at least this old, one a minute: a younger one has had no time to be wrong.
MISSED_AFTER = 600.0


class Steady:
    """A shown range counts down with the clock, and moves only when the figure has stayed off;
    sooner when its words no longer hold the figure, but a step at a time (`MOVE_MOST`) unless
    the work left itself changed, and never to say "under a minute" over a slow end that is not."""

    def __init__(self) -> None:
        self._shown: dict[Hashable, tuple[float, float, float]] = {}
        self._off_since: dict[Hashable, float] = {}
        #: The work left at the last ask, as the caller counts it.
        self._left: dict[Hashable, float] = {}
        #: The figures of the last `MISSED_OVER`, one a minute: when, its seconds, the work left.
        self._figures: dict[Hashable, deque[tuple[float, float, float]]] = {}

    def missed(self, key: Hashable, now: float, seconds: float, left: float) -> float:
        """How many times over or under the figures of the last hour were, by where this one,
        `seconds` with `left` to do, puts the end: the root mean square of their misses, 1.0 with
        none to compare. A figure made with less work left than now was of other work."""
        kept = self._figures.setdefault(key, deque())
        while kept and now - kept[0][0] > MISSED_OVER:
            kept.popleft()
        misses = [
            math.log(max(UNDER_A_MINUTE, now - at + seconds) / max(UNDER_A_MINUTE, was))
            for at, was, had in kept
            if now - at >= MISSED_AFTER and had >= left
        ]
        if not kept or now - kept[-1][0] >= 60:
            kept.append((now, seconds, left))
        if not misses:
            return 1.0
        return math.exp(math.sqrt(sum(one * one for one in misses) / len(misses)))

    def show(
        self, key: Hashable, now: float, quick: float, slow: float, left: float | None = None
    ) -> tuple[float, float]:
        shown = self._shown.get(key)
        was_left = self._left.get(key)
        if left is not None:
            self._left[key] = left
        if shown is not None:
            at, was_quick, was_slow = shown
            quick_now = max(0.0, was_quick - (now - at))
            slow_now = max(0.0, was_slow - (now - at))
            off = abs(quick - quick_now) > MOVE_BY * max(quick_now, 1.0) or abs(
                slow - slow_now
            ) > MOVE_BY * max(slow_now, 1.0)
            # The words held hold the figure; "under a minute" holds its slow end too, so a range
            # counted down never says the end is that near while the figure with its swing is not.
            held = holds(quick_now, slow_now, math.sqrt(max(0.0, quick) * slow)) and (
                slow_now >= UNDER_A_MINUTE or slow < UNDER_A_MINUTE
            )
            if not off and held:
                self._off_since.pop(key, None)
                return quick_now, slow_now
            # A figure that falls is held for less than one that rises.
            hold = MOVE_DOWN_AFTER if slow < slow_now else MOVE_AFTER
            if held and now - self._off_since.setdefault(key, now) < hold and slow_now > 0:
                return quick_now, slow_now
            same_work = (
                left is not None
                and was_left is not None
                and max(left, was_left) <= MOVE_MOST * max(min(left, was_left), 1.0)
            )
            # A figure more than a step outside the shown range moves it immediately: the end it says
            # is not where the words put it. Inside that, a step a minute.
            far = slow < quick_now / MOVE_MOST or quick > slow_now * MOVE_MOST
            if same_work and slow_now >= UNDER_A_MINUTE and not far:
                if now - at < MOVE_AFTER:
                    return quick_now, slow_now
                quick = _step(quick_now, quick)
                slow = max(quick, _step(slow_now, slow))
        self._shown[key] = (now, quick, slow)
        self._off_since.pop(key, None)
        return quick, slow

    def contain(self, key: Hashable, now: float, fast: float, slow: float) -> tuple[float, float]:
        """True bounds, steadied: the range shown stays while the bounds' own words are its words,
        and otherwise moves to the bounds immediately, narrower or wider. Nothing is counted down
        or stepped: the bounds are the facts, and words looser than theirs say less than is known."""
        shown = self._shown.get(key)
        if shown is not None and window_of(fast, slow) == window_of(shown[1], shown[2]):
            # Held from now: a poll whose figure drops out counts down from here, not from when
            # the words were first said, and does not turn them over.
            self._shown[key] = (now, shown[1], shown[2])
            return shown[1], shown[2]
        self._shown[key] = (now, fast, slow)
        self._off_since.pop(key, None)
        return fast, slow

    def held(self, key: Hashable, now: float) -> tuple[float, float] | None:
        """The shown range counted down to `now`, unchanged; None when none is shown or it ran out."""
        shown = self._shown.get(key)
        if shown is None:
            return None
        at, quick, slow = shown
        if slow - (now - at) <= 0:
            return None
        return max(0.0, quick - (now - at)), slow - (now - at)

    def forget(self, key: Hashable) -> None:
        self._shown.pop(key, None)
        self._off_since.pop(key, None)
        self._left.pop(key, None)
        self._figures.pop(key, None)


def _step(shown: float, figure: float) -> float:
    """`figure`, or as near it as one step from `shown` reaches."""
    floor = max(shown, UNDER_A_MINUTE)
    return min(max(figure, floor / MOVE_MOST), floor * MOVE_MOST)


@dataclass(frozen=True, slots=True)
class Said:
    """One minute of what a row said: the window its words stood for, or that it had stopped."""

    at: int
    low: int | None
    high: int | None
    left: int
    stalled: bool = False


def score(said: Sequence[Said], ended: int) -> dict[str, object] | None:
    """How often the words held the real finish, in all and by third of the row's life."""
    if not said:
        return None
    first = said[0].at
    life = max(1, ended - first)
    thirds = [[0, 0], [0, 0], [0, 0]]
    stalled = 0
    for one in said:
        if one.stalled or one.low is None or one.high is None:
            stalled += one.stalled
            continue
        right = one.low - TOLERANCE <= ended - one.at <= one.high + TOLERANCE
        third = thirds[min(2, 3 * (one.at - first) // life)]
        third[0] += 1
        third[1] += right
    timed = sum(n for n, _right in thirds)
    return {
        "minutes": timed,
        "right": round(100 * sum(right for _n, right in thirds) / timed) if timed else None,
        "thirds": [round(100 * right / n) if n else None for n, right in thirds],
        "stalled": stalled,
    }
