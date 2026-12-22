# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whole mixes of work run together, compared on `choosing`: the advised mix, then one thing at a
time up or down around it, a step kept only where it is proven better.

A mix's score is the library work it gets done with every kind held to its share: each kind's
rate against its rate under the advised mix, multiplied together and the root taken (their
geometric mean). Halving one kind to gain as much on another scores lower, so one kind cannot win
by starving another; a storage gaining does not wait on another. A mix under which Sift falls
behind is not counted.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from sift.kernel.log import get_logger
from sift.slices.performance import choosing, resources
from sift.slices.performance.selftest import TOO_BUSY_SECONDS, storage_name

log = get_logger(__name__)

#: How long one reading of a mix runs, and the least time a step is given to be judged.
MIX_READING_SECONDS = 10.0

#: A storage reading at or above this share of the most it gave alone was full.
STORAGE_FULL = 0.9

FELL_BEHIND = "Sift fell behind"


@dataclass(frozen=True)
class Mix:
    """How much of each kind runs at the same time."""

    tasks: int
    previews: int
    models: tuple[tuple[str, int], ...] = ()
    reads: tuple[tuple[str, int], ...] = ()

    @property
    def encodes(self) -> int:
        return max(0, self.tasks - self.previews - sum(n for _, n in self.models))

    def described(self) -> str:
        said = f"{self.tasks} tasks ({self.previews} previews"
        said += "".join(f", {name} {n}" for name, n in self.models)
        said += f", {self.encodes} encodes)"
        reads = [f"{storage_name(storage)} at {n}" for storage, n in self.reads]
        return f"{said}, reading {', '.join(reads)}" if reads else said


@dataclass(frozen=True)
class Room:
    """Where each number may go: the widest tasks, previews and readers of each storage; what was
    typed by hand stays where it is."""

    most_tasks: int
    most_previews: int
    readers: Mapping[str, Sequence[int]] = field(default_factory=dict)
    """The reader counts tried on each storage, in order: a step goes to the next one."""
    typed: frozenset[str] = frozenset()
    """Which of "tasks", "previews" and each storage are a person's own number."""


def steps(mix: Mix, room: Room) -> list[tuple[str, Mix]]:
    """One thing at a time up or down: each step with what it changed."""
    found: list[tuple[str, Mix]] = []
    floor = mix.previews + sum(n for _, n in mix.models) + 1
    step = max(1, mix.tasks // 4)
    if "tasks" not in room.typed:
        if mix.tasks + step <= room.most_tasks:
            found.append(
                (f"tasks {mix.tasks} to {mix.tasks + step}", replace(mix, tasks=mix.tasks + step))
            )
        if mix.tasks - step >= max(1, floor - 1):
            found.append(
                (f"tasks {mix.tasks} to {mix.tasks - step}", replace(mix, tasks=mix.tasks - step))
            )
    if "previews" not in room.typed:
        if mix.previews + 1 <= min(room.most_previews, mix.tasks):
            found.append(
                (
                    f"previews {mix.previews} to {mix.previews + 1}",
                    replace(mix, previews=mix.previews + 1),
                )
            )
        if mix.previews > 1:
            found.append(
                (
                    f"previews {mix.previews} to {mix.previews - 1}",
                    replace(mix, previews=mix.previews - 1),
                )
            )
    for at, (storage, n) in enumerate(mix.reads):
        widths = list(room.readers.get(storage, ()))
        if storage in room.typed or n not in widths:
            continue
        where = widths.index(n)
        for other in widths[where + 1 : where + 2] + widths[max(0, where - 1) : where]:
            reads = (*mix.reads[:at], (storage, other), *mix.reads[at + 1 :])
            found.append(
                (f"{storage_name(storage)} readers {n} to {other}", replace(mix, reads=reads))
            )
    return found


@dataclass(frozen=True)
class Tried:
    """One mix as it was read: its score against the advised mix, and what was full under it."""

    mix: Mix
    step: str
    score: float | None = None
    low: float | None = None
    high: float | None = None
    full: tuple[str, ...] = ()
    unfit: str | None = None
    kept: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "mix": self.mix.described(),
            "step": self.step,
            "score": None if self.score is None else round(self.score, 3),
            "low": None if self.low is None else round(self.low, 3),
            "high": None if self.high is None else round(self.high, 3),
            "full": list(self.full),
            "unfit": self.unfit,
            "kept": self.kept,
        }


@dataclass(frozen=True)
class Search:
    """Every mix tried, and the one the search ended on."""

    advised: Mix
    settled: Mix
    tried: tuple[Tried, ...] = ()
    seconds: float = 0.0

    def said(self) -> list[str]:
        """What the search found, for the screen's reasons."""
        first = next((one for one in self.tried if one.kept), None)
        if first is None:
            return [f"Even at {self.advised.tasks} tasks, {FELL_BEHIND}."] if self.tried else []
        said = []
        behind = [one for one in self.tried if one.unfit and not one.step]
        if behind:
            said.append(
                f"At {behind[0].mix.tasks} tasks {FELL_BEHIND}, so it ran with {first.mix.tasks}."
            )
        if first.full:
            said.append(
                f"With the suggested numbers running together, {_listed(first.full)} "
                f"{_was(first.full)} fully used."
            )
        elif first.score is not None:
            said.append("With the suggested numbers running together, nothing was fully used.")
        moved = [one for one in self.tried if one.kept and one is not first]
        if moved:
            said.append(
                f"Changing {_listed([one.step for one in moved])} got more done, so Sift chose "
                f"{self.settled.described()}."
            )
        else:
            others = [one for one in self.tried if one.step and one is not first]
            if others:
                said.append(
                    f"Sift tried {len(others)} other {'mix' if len(others) == 1 else 'mixes'}, one "
                    f"number at a time, and none made a real difference."
                )
        return said


def _listed(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _was(parts: Sequence[str]) -> str:
    return "was" if len(parts) == 1 else "were"


#: One reading of a mix: each kind's count, the seconds, whether Sift fell behind, and the use.
Ran = tuple[Mapping[str, float], float, bool, resources.Use]

#: Runs a mix for at least the seconds given and says what it did.
RunMix = Callable[[Mix, float], Awaitable[Ran]]


def full_under(
    use: resources.Use, rates: Mapping[str, float], ceilings: Mapping[str, float]
) -> tuple[str, ...]:
    """The resources full under a mix: the device's own, and each storage reading near the most it
    gave alone."""
    storages = tuple(
        storage_name(storage)
        for storage, most in ceilings.items()
        if most > 0 and rates.get(f"read:{storage}", 0.0) >= STORAGE_FULL * most
    )
    return (*use.full(), *storages)


def decisive(mix: Mix, other: Mix, full: Sequence[str]) -> bool:
    """Whether a step from `mix` to `other` can decide anything: more of a kind only where what it
    runs on wasn't full under `mix`, and less only where it was. Run, any other step reads the same
    as `mix` within the spread, which costs a comparison and decides nothing."""
    if other.tasks != mix.tasks:
        return (other.tasks > mix.tasks) == (resources.PROCESSOR not in full)
    if other.previews != mix.previews:
        card = resources.CARD in full or resources.CARD_ENCODER in full
        return (other.previews > mix.previews) == (not card)
    widths = dict(mix.reads)
    for storage, n in other.reads:
        if widths.get(storage, n) != n:
            return (n > widths[storage]) == (storage_name(storage) not in full)
    return True


async def search(
    advised: Mix,
    room: Room,
    run: RunMix,
    *,
    seconds: float,
    ceilings: Mapping[str, float] | None = None,
    least_seconds: float = MIX_READING_SECONDS,
    busy: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    min_rounds: int = 3,
) -> Search:
    """From `advised`, one step at a time, each step compared on `choosing` against the mix it would
    replace and kept only where proven better; within `seconds` in all. Never raises for a mix
    under which Sift falls behind: that mix is not counted."""
    started = clock()
    end = started + seconds
    ceilings = ceilings or {}
    base: dict[str, float] = {}
    tried: list[Tried] = []
    used: dict[Mix, tuple[resources.Use, dict[str, float]]] = {}

    async def one_reading(mix: Mix) -> tuple[float, float]:
        counts, took, behind, use = await run(mix, least_seconds)
        rates = {kind: count / took for kind, count in counts.items() if took > 0}
        used[mix] = (use, rates)
        if behind:
            raise choosing.Unfit(FELL_BEHIND)
        if not base:
            base.update({kind: rate for kind, rate in rates.items() if rate > 0})
        return score(rates, base) * took, took

    advised, kept_up = await _advised_first(
        advised, room, one_reading, used, tried, ceilings, clock, end
    )
    if not kept_up:
        return Search(advised, advised, tuple(tried), clock() - started)
    current = advised
    seen = {advised}
    moved = True
    while moved and clock() < end:
        moved = False
        use, rates = used.get(current, (resources.Use(), {}))
        full = full_under(use, rates, ceilings)
        for step, other in steps(current, room):
            if other in seen or clock() + 2 * min_rounds * least_seconds > end:
                continue
            if not decisive(current, other, full):
                continue
            seen.add(other)
            one, chose = await _compared(
                current,
                other,
                step,
                one_reading,
                used,
                ceilings,
                least_seconds=least_seconds,
                seconds=max(0.0, end - clock()),
                min_rounds=min_rounds,
                busy=busy,
                clock=clock,
                sleep=sleep,
            )
            tried.append(one)
            log.info("performance.together.mix", **one.as_dict(), why=chose)
            if one.kept:
                current = other
                moved = True
                break
    return Search(advised, current, tuple(tried), clock() - started)


async def _advised_first(
    advised: Mix,
    room: Room,
    one_reading: Callable[[Mix], Awaitable[tuple[float, float]]],
    used: Mapping[Mix, tuple[resources.Use, dict[str, float]]],
    tried: list[Tried],
    ceilings: Mapping[str, float],
    clock: Callable[[], float],
    end: float,
) -> tuple[Mix, bool]:
    """The mix every other is scored against, and whether Sift kept up under it."""
    # The advised mix first, once: what every other is scored against. Where Sift fell behind
    # under it, fewer tasks until it keeps up.
    asked = advised
    while True:
        try:
            await one_reading(advised)
            break
        except choosing.Unfit as why:
            use, rates = used.get(advised, (resources.Use(), {}))
            tried.append(Tried(advised, "", unfit=str(why), full=full_under(use, rates, ceilings)))
            fewer = _fewer(advised, room)
            if fewer is None or clock() >= end:
                return advised, False
            advised = fewer
    use, rates = used[advised]
    tried.append(
        Tried(
            advised,
            "" if advised == asked else f"tasks {asked.tasks} to {advised.tasks}",
            1.0,
            full=full_under(use, rates, ceilings),
            kept=True,
        )
    )
    return advised, True


async def _compared(
    current: Mix,
    other: Mix,
    step: str,
    one_reading: Callable[[Mix], Awaitable[tuple[float, float]]],
    used: Mapping[Mix, tuple[resources.Use, dict[str, float]]],
    ceilings: Mapping[str, float],
    *,
    least_seconds: float,
    seconds: float,
    min_rounds: int,
    busy: Callable[[], bool],
    clock: Callable[[], float],
    sleep: Callable[[float], Awaitable[None]],
) -> tuple[Tried, str]:
    """`other` read in turns against `current`, as tried, scored against `current`; and why the
    choice went as it did."""
    pair = {0: current, 1: other}

    async def reading(which: int, pair: dict[int, Mix] = pair) -> tuple[float, float]:
        return await one_reading(pair[which])

    choice = await choosing.choose(
        (0, 1),
        reading,
        least_seconds=least_seconds,
        seconds=seconds,
        kept=0,
        min_rounds=min_rounds,
        max_rounds=min_rounds + 2,
        busy=busy,
        clock=clock,
        sleep=sleep,
        max_warmups=0,
    )
    figure = choice.figure(1)
    use, rates = used.get(other, (resources.Use(), {}))
    finite = figure is not None and figure.readings and math.isfinite(figure.half)
    mine = choice.figure(0)
    scale = mine.middle if mine is not None and mine.readings and mine.middle > 0 else 1.0
    one = Tried(
        other,
        step,
        score=figure.middle / scale if figure is not None and figure.readings else None,
        low=figure.low / scale if finite and figure is not None else None,
        high=figure.high / scale if finite and figure is not None else None,
        full=full_under(use, rates, ceilings),
        unfit=figure.unfit if figure is not None else None,
        kept=choice.chosen == 1,
    )
    return one, choice.why


def score(rates: Mapping[str, float], base: Mapping[str, float]) -> float:
    """Each kind's rate against its rate under the advised mix, as their geometric mean."""
    shares = [max(rates.get(kind, 0.0), 0.0) / rate for kind, rate in base.items() if rate > 0]
    if not shares or min(shares) <= 0:
        return 0.0
    return math.exp(sum(math.log(one) for one in shares) / len(shares))


def _fewer(mix: Mix, room: Room) -> Mix | None:
    """A quarter fewer tasks, and previews no more than them; None at one, or where typed."""
    if mix.tasks <= 1 or "tasks" in room.typed:
        return None
    tasks = mix.tasks - max(1, mix.tasks // 4)
    return replace(mix, tasks=tasks, previews=max(1, min(mix.previews, tasks)))


def behind_in(readings: Sequence[tuple[float, float, int]]) -> bool:
    """Whether the loop's or the threads' worst wait, or a count of falling behind, says Sift fell
    behind: the readings' rises over the mix."""
    return any(max(lag, wait) >= TOO_BUSY_SECONDS or count for lag, wait, count in readings)
