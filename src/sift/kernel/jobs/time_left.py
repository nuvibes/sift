# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
from collections import Counter, deque
from collections.abc import Collection, Hashable, Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field

RATIO = 1.3
MOVE_BY = 0.10
MOVE_AFTER = 60.0
MOVE_DOWN_AFTER = 30.0
STALLED_AFTER = 120.0
PACE_AT_LEAST = 600.0
FEWEST_PRICED = 10
PRICED_OVER = 200
PRESSES_COUNTED = 64
TOLERANCE = 60.0
ANY_KIND = ""

Key = tuple[str, str]

MADE_WITH: ContextVar[set[str] | None] = ContextVar("made_with", default=None)


def made_with(what: str) -> None:
    found = MADE_WITH.get()
    if found is not None:
        found.add(what)


_LOADED: dict[str, float] = {}


def loaded(model: str, now: float) -> None:
    _LOADED[model] = now


def met_a_load(made: Iterable[str], began: float) -> bool:
    return any(began < _LOADED.get(model, -math.inf) for model in _by_model(made))


def _by_model(made: Iterable[str]) -> dict[str, str]:
    return {model: on for model, _at, on in (one.rpartition("@") for one in made)}


def made_another_way(was: Iterable[str], made: Iterable[str]) -> bool:
    before, now = _by_model(was), _by_model(made)
    return any(now[model] != on for model, on in before.items() if model in now)


def made_so_far(was: Iterable[str], made: Iterable[str]) -> frozenset[str]:
    return frozenset(f"{model}@{on}" for model, on in (_by_model(was) | _by_model(made)).items())


_STEPS = ((3600.0, 300), (21600.0, 3600), (172800.0, 10800), (math.inf, 86400))
UNDER_A_MINUTE = 60.0
LOW_KEPT_FROM = 300.0


def work(left: Mapping[Key, float], prices: Mapping[Key, float]) -> float | None:
    worked, whole = priced_part(left, prices)
    return worked if whole else None


def priced_part(left: Mapping[Key, float], prices: Mapping[Key, float]) -> tuple[float, bool]:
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
    return {
        (job_type, kind): n
        for (job_type, kind), n in left.items()
        if n > 0
        and kind == "image"
        and (job_type, kind) not in prices
        and (job_type, "video") in prices
    }


def pictures_apart(prices: Mapping[Key, float], left: Mapping[Key, float]) -> dict[Key, float]:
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
    pictures = _pictures_unpriced(left, prices)
    others = {key: n for key, n in left.items() if key not in pictures}
    if not pictures or not priced_part(others, prices)[1]:
        return None
    return sum(n * prices[(job_type, "video")] for (job_type, _kind), n in pictures.items())


@dataclass(frozen=True, slots=True)
class Import:
    read: Mapping[Key, float]
    passes: Mapping[Key, float]
    prices: Mapping[Key, float]
    workers: int
    queued: Mapping[str, int] = field(default_factory=dict)
    read_pace: float | None = None
    pool_bound: bool = True
    read_bytes: float | None = None
    bytes_pace: float | None = None
    files_pace: float | None = None


def per_file_and_byte(per_file: float, per_byte: float) -> float:
    return math.sqrt(per_file * per_byte)


def read_seconds(job: Import) -> float | None:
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
    if worked <= pace * read:
        return worked / pace if pace > 0 else 0.0
    after = pace + freed
    left = worked - pace * read
    if alone is not None and worked > 0:
        left = alone * left / worked
    return None if after <= 0 else read + left / after


ITEMS, BYTES, WORK, TASKS, FRAMES = 0, 1, 2, 3, 4

RATE_OVER = 600.0
RATE_AFTER = 120.0
RATE_FEWEST = 20
RISING_AT_MOST = 2.0
RATE_MINUTES_HELD = 60
MINUTE_BUSY_AT_LEAST = 20.0
BATCH_GAP_SECONDS = 120.0
TICK_AT_MOST = 15.0
MEASURING = "Estimating."
RATE_OVER_SHARE = 0.1


def rate_over(seconds: float) -> float:
    return min(60.0 * RATE_MINUTES_HELD, max(RATE_OVER, seconds * RATE_OVER_SHARE))


@dataclass(frozen=True, slots=True)
class Rate:
    per_second: float
    items: float
    seconds: float


class Throughput:
    def __init__(self) -> None:
        self._minutes: deque[list[float]] = deque(maxlen=RATE_MINUTES_HELD)
        self._kinds: dict[float, dict[str, list[float]]] = {}
        self._worked_at: float | None = None
        self._promised: float | None = None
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
        since = (now - over) // 60
        held = [minute for minute in self._minutes if minute[0] >= since]
        if not held:
            return 0.0, 0.0
        return sum(minute[4] for minute in held), now - held[0][0] * 60

    def ready_in(self, now: float) -> float | None:
        if self.rate(now) is not None:
            return 0.0
        busy, items, _amount, _rates = self._over(now, ITEMS, RATE_OVER)
        if items <= 0 or busy <= 0:
            return None if self._promised is None else max(0.0, self._promised - now)
        need = max(RATE_AFTER - busy, (RATE_FEWEST - items) * busy / items, 0.0)
        need = need or 60.0
        due = now + need
        self._promised = due if self._promised is None else min(self._promised, due)
        return max(0.0, self._promised - now)

    def clear(self) -> None:
        self._afresh()
        self._worked_at = None


Task = tuple[str, tuple[str, ...], str]
UNPRICED_SHARE = 0.02


def task_of(job_type: str, products: Iterable[str] | None = None, kind: str = "") -> Task:
    return job_type, tuple(sorted(products or ())), kind


def each_task(
    tasks: Mapping[Task, int],
    prices: Mapping[Task, float],
    workers: int,
    of: float | None = None,
) -> float | None:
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
    def __init__(self) -> None:
        self._cost: dict[Task, deque[tuple[float, float, float]]] = {}
        self._ran: dict[str, deque[tuple[float, float]]] = {}
        self._ended: Counter[str] = Counter()
        self._ended_before: dict[tuple[str, float], int] = {}

    def done(
        self, task: Task, now: float, seconds: float, *, priced: bool = True, frames: float = 1.0
    ) -> None:
        self._ended[task[0]] += 1
        if not priced:
            return
        for kept in {task, task_of(task[0], task[1])}:
            self._cost.setdefault(kept, deque(maxlen=PRICED_OVER)).append((now, seconds, frames))
        self._ran.setdefault(task[0], deque(maxlen=PRICED_OVER)).append((now, seconds))

    def _ended_since(self, types: Iterable[str], press: float, since: float) -> int:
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


FIT_PULL = 10.0
FIT_OVER = 180
FIT_FEWEST = 30
FIT_HELD = 10


@dataclass(frozen=True, slots=True)
class Fit:
    elapsed: dict[Key, float]
    prices: dict[Key, float]
    busy: float


def fitted_elapsed(
    minutes: Sequence[tuple[Mapping[Key, float], float]],
    prices: Mapping[Key, float],
    held: int = FIT_HELD,
    pull: float = FIT_PULL,
) -> Fit | None:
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
    pace = work / busy
    prior = [prices[key] / pace for key in keys]
    groups = [key[0] for key in keys]
    fixed: set[int] = set() if len(rows) >= FIT_FEWEST else set(range(len(keys)))
    while True:
        found = _fit(rows, prior, recent, groups, pull, fixed)
        negative = {i for i, e in enumerate(found) if e <= 0 and i not in fixed}
        if not negative:
            break
        fixed |= negative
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
    quick, slow = band(work_seconds / (rate or max(1, workers)))
    return int(quick), int(slow)


def window_of(quick: float, slow: float) -> tuple[int, int]:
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
    low, high = window_of(quick, slow)
    return low <= seconds <= high


MOVE_MOST = 1.5
MISSED_OVER = 3600.0
MISSED_AFTER = 600.0


class Steady:
    def __init__(self) -> None:
        self._shown: dict[Hashable, tuple[float, float, float]] = {}
        self._off_since: dict[Hashable, float] = {}
        self._left: dict[Hashable, float] = {}
        self._figures: dict[Hashable, deque[tuple[float, float, float]]] = {}

    def missed(self, key: Hashable, now: float, seconds: float, left: float) -> float:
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
            held = holds(quick_now, slow_now, math.sqrt(max(0.0, quick) * slow)) and (
                slow_now >= UNDER_A_MINUTE or slow < UNDER_A_MINUTE
            )
            if not off and held:
                self._off_since.pop(key, None)
                return quick_now, slow_now
            hold = MOVE_DOWN_AFTER if slow < slow_now else MOVE_AFTER
            if held and now - self._off_since.setdefault(key, now) < hold and slow_now > 0:
                return quick_now, slow_now
            same_work = (
                left is not None
                and was_left is not None
                and max(left, was_left) <= MOVE_MOST * max(min(left, was_left), 1.0)
            )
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
        shown = self._shown.get(key)
        if shown is not None and window_of(fast, slow) == window_of(shown[1], shown[2]):
            self._shown[key] = (now, shown[1], shown[2])
            return shown[1], shown[2]
        self._shown[key] = (now, fast, slow)
        self._off_since.pop(key, None)
        return fast, slow

    def held(self, key: Hashable, now: float) -> tuple[float, float] | None:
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
    floor = max(shown, UNDER_A_MINUTE)
    return min(max(figure, floor / MOVE_MOST), floor * MOVE_MOST)


@dataclass(frozen=True, slots=True)
class Said:
    at: int
    low: int | None
    high: int | None
    left: int
    stalled: bool = False


def score(said: Sequence[Said], ended: int) -> dict[str, object] | None:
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
