# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import math
import statistics
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field

CLEAR = "clear"
KEPT = "kept"
BUSY = "busy"
DISTURBED = "other programs were busy"
OUT_OF_TIME = "out_of_time"
TOO_CLOSE = "too_close"
NONE_FIT = "none_fit"
TIE = "tie"
SMALLER = "smaller"

LOST = 0.10

FLOOR = 0.005

NEAR_LEADER = 0.05

_RANGE_TO_SIGMA = (1.128, 1.693, 2.059, 2.326, 2.534, 2.704, 2.847, 2.970, 3.078, 3.173, 3.258)

_T = (12.71, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201)

_MEDIAN_ERROR = 1.253


class Unfit(Exception):
    pass


@dataclass(frozen=True)
class Figure:
    candidate: int
    readings: tuple[float, ...] = ()
    discarded: int = 0
    unfit: str | None = None
    taken: tuple[int, ...] = ()

    @property
    def middle(self) -> float:
        return statistics.median(self.readings) if self.readings else 0.0

    @property
    def half(self) -> float:
        n = len(self.readings)
        if n < 2:
            return math.inf
        at = min(n, len(_T) + 1) - 2
        sigma = (max(self.readings) - min(self.readings)) / _RANGE_TO_SIGMA[at]
        t = _T[at] if n <= len(_T) + 1 else 2.0
        return max(t * _MEDIAN_ERROR * sigma / math.sqrt(n), FLOOR * abs(self.middle))

    @property
    def low(self) -> float:
        return self.middle - self.half

    @property
    def high(self) -> float:
        return self.middle + self.half

    @property
    def spread(self) -> float:
        return 2 * self.half / self.middle if self.middle > 0 else math.inf

    def as_dict(self) -> dict[str, object]:
        finite = math.isfinite(self.half)
        return {
            "candidate": self.candidate,
            "middle": round(self.middle, 4),
            "low": round(self.low, 4) if finite else None,
            "high": round(self.high, 4) if finite else None,
            "readings": len(self.readings),
            "discarded": self.discarded,
            "unfit": self.unfit,
        }


@dataclass(frozen=True)
class Choice:
    chosen: int | None
    why: str
    figures: tuple[Figure, ...] = ()
    rounds: int = 0
    seconds: float = 0.0
    warmups: int = 0
    standing: tuple[int, ...] = ()
    leaning: int | None = None

    def settled(self, held: int, *, kept: bool = False) -> tuple[int, bool]:
        if self.chosen is not None:
            return self.chosen, True
        read = [
            one
            for one in (self.figure(candidate) for candidate in self.standing)
            if one is not None and one.readings
        ]
        if not read:
            return held, False
        leader = max(read, key=lambda one: one.middle)
        floor = (1 - NEAR_LEADER) * leader.middle
        if kept and held in self.standing:
            own = self.figure(held)
            if own is None or not own.readings or own.middle >= floor:
                return held, False
        if self.leaning is not None:
            return self.leaning, False
        near = next(
            one
            for one in sorted(read, key=lambda one: one.candidate)
            if one is leader or (one.middle >= floor and surely_within(leader, one, NEAR_LEADER))
        )
        return near.candidate, False

    def figure(self, candidate: int | None = None) -> Figure | None:
        wanted = self.chosen if candidate is None else candidate
        return next((one for one in self.figures if one.candidate == wanted), None)

    def as_dict(self) -> dict[str, object]:
        return {
            "chosen": self.chosen,
            "why": self.why,
            "rounds": self.rounds,
            "seconds": round(self.seconds, 1),
            "warmups": self.warmups,
            "figures": [one.as_dict() for one in self.figures],
        }


def _by_round(figure: Figure) -> dict[int, float]:
    if len(figure.taken) != len(figure.readings):
        return {}
    return dict(zip(figure.taken, figure.readings, strict=True))


def ratio(one: Figure, other: Figure) -> tuple[float, float] | None:
    theirs = _by_round(other)
    paired = tuple(
        value / theirs[at] for at, value in _by_round(one).items() if theirs.get(at, 0) > 0
    )
    if len(paired) >= 2:
        both = Figure(one.candidate, paired)
        return both.middle, both.half
    if one.middle <= 0 or other.middle <= 0 or len(one.readings) < 2 or len(other.readings) < 2:
        return None
    middle = one.middle / other.middle
    return middle, middle * math.hypot(one.half / one.middle, other.half / other.middle)


def beats(larger: Figure, smaller: Figure, *, worth: float) -> bool:
    gain = ratio(larger, smaller)
    return gain is not None and gain[0] - gain[1] > 1 and gain[0] > 1 + worth


def surely_within(other: Figure, base: Figure, margin: float) -> bool:
    gain = ratio(other, base)
    return gain is not None and gain[0] + gain[1] / 2 <= 1 + margin


def standing(figures: Sequence[Figure], *, worth: float) -> tuple[int, ...]:
    fit = sorted(
        (one for one in figures if one.unfit is None and one.readings),
        key=lambda one: one.candidate,
    )
    return tuple(
        one.candidate for one in fit if not any(beats(other, one, worth=worth) for other in fit)
    )


FAR_APART = 2.0


def far_apart(figures: Sequence[Figure]) -> bool:
    fit = [one for one in figures if one.unfit is None]
    if len(fit) < 2 or any(len(one.readings) < 2 for one in fit):
        return False
    best = max(fit, key=lambda one: one.middle)
    worst = min(best.readings)
    return all(worst > FAR_APART * max(one.readings) for one in fit if one is not best)


def tied(figures: Sequence[Figure], *, least_readings: int, kept: int | None = None) -> int | None:
    fit = sorted((one for one in figures if one.unfit is None), key=lambda one: one.candidate)
    if len(fit) < 2 or any(len(one.readings) < least_readings for one in fit):
        return None
    leader = max(fit, key=lambda one: one.middle)
    for one in fit:
        if one is leader:
            continue
        gain = ratio(leader, one)
        if gain is None or gain[0] > 1 + NEAR_LEADER / 2 or gain[0] + gain[1] > 1 + 2 * NEAR_LEADER:
            return None
    if kept is not None and any(one.candidate == kept for one in fit):
        return kept
    return fit[0].candidate


def _beats_once(larger: Figure, value: float, *, worth: float) -> bool:
    return math.isfinite(larger.half) and value < larger.low and larger.middle > value * (1 + worth)


def lean(figures: Sequence[Figure], once: Mapping[int, float], *, worth: float) -> int | None:
    read = [one for one in figures if one.unfit is None and one.readings]
    if not read and not once:
        return None
    best = max((one.middle for one in read), default=max(once.values(), default=0.0))
    floor = (1 - NEAR_LEADER) * best
    options: list[tuple[int, float, Figure | None]] = [
        (one.candidate, one.middle, one) for one in read
    ]
    options += [(candidate, value, None) for candidate, value in once.items()]
    for candidate, value, own in sorted(options, key=lambda option: option[0]):
        if value < floor:
            continue
        beaten = any(
            beats(other, own, worth=worth)
            if own is not None
            else _beats_once(other, value, worth=worth)
            for other in read
            if other.candidate != candidate
        )
        if not beaten:
            return candidate
    return max(read, key=lambda one: one.middle).candidate if read else None


def verdict(
    figures: Sequence[Figure],
    once: Mapping[int, float],
    *,
    least_readings: int,
    worth: float,
    tolerance: float,
    kept: int | None = None,
) -> tuple[int | None, str, int | None]:
    chosen, why = decide(
        figures, least_readings=least_readings, worth=worth, tolerance=tolerance, kept=kept
    )
    if chosen is None and why == TOO_CLOSE:
        even = tied(figures, least_readings=least_readings, kept=kept)
        if even is not None:
            chosen, why = even, TIE
    leaning = lean(figures, once, worth=worth)
    if chosen is None or why == KEPT:
        return chosen, why, leaning if chosen is None else chosen
    own = next(one for one in figures if one.candidate == chosen)
    if leaning is not None and leaning < chosen:
        return leaning, SMALLER, leaning
    for candidate, value in once.items():
        larger_above = candidate > chosen and value > max(own.high, own.middle * (1 + worth))
        if larger_above or (candidate < chosen and value >= own.low):
            return None, TOO_CLOSE, leaning
        if candidate > chosen and own.low <= value:
            why = SMALLER
    return chosen, why, chosen


def decide(
    figures: Sequence[Figure],
    *,
    least_readings: int,
    worth: float,
    tolerance: float,
    kept: int | None = None,
) -> tuple[int | None, str]:
    fit = sorted((one for one in figures if one.unfit is None), key=lambda one: one.candidate)
    if not fit:
        return None, NONE_FIT
    if any(len(one.readings) < least_readings for one in fit):
        return None, OUT_OF_TIME
    chosen = next(one for one in fit if not any(beats(other, one, worth=worth) for other in fit))
    if not all(surely_within(other, chosen, tolerance) for other in fit if other is not chosen):
        return None, TOO_CLOSE
    held = next((one for one in fit if one.candidate == kept), None)
    if (
        held is not None
        and held.candidate > chosen.candidate
        and not surely_within(held, chosen, worth)
    ):
        return held.candidate, KEPT
    return chosen.candidate, CLEAR


@dataclass
class _Taking:
    clock: Callable[[], float]
    end: float
    settle: float
    rounds: list[dict[int, float]] = field(default_factory=list)
    dropped: int = 0
    discarded: dict[int, int] = field(default_factory=dict)
    unfit: dict[int, str] = field(default_factory=dict)
    lasted: dict[int, float] = field(default_factory=dict)
    busy_last: bool = False

    def figure(self, candidate: int) -> Figure:
        kept = [(at, one[candidate]) for at, one in enumerate(self.rounds) if candidate in one]
        return Figure(
            candidate,
            tuple(value for _, value in kept),
            self.discarded.get(candidate, 0),
            self.unfit.get(candidate),
            tuple(at + self.dropped for at, _ in kept),
        )

    def figures(self, candidates: Sequence[int]) -> tuple[Figure, ...]:
        return tuple(self.figure(one) for one in candidates)

    def room_for(self, candidate: int, least: float) -> bool:
        return self.clock() + max(least, self.lasted.get(candidate, least)) <= self.end

    def level(self, at: int, without: int | None = None) -> float | None:
        shares = []
        for candidate, value in self.rounds[at].items():
            others = [
                one[candidate]
                for i, one in enumerate(self.rounds)
                if i not in {at, without} and candidate in one
            ]
            if others and statistics.median(others) > 0:
                shares.append(value / statistics.median(others))
        return statistics.median(shares) if shares else None

    def _off(self, at: int) -> bool:
        level = self.level(at)
        if level is None:
            return False
        others = [self.level(i, at) for i in range(len(self.rounds)) if i != at]
        apart = [abs(one - 1) for one in others if one is not None]
        scatter = statistics.median(apart) if apart else 0.0
        return abs(level - 1) > max(self.settle, 3 * scatter)

    def drop_unsettled(self) -> None:
        while len(self.rounds) > 2 and self._off(0):
            self.rounds.pop(0)
            self.dropped += 1

    def settled(self) -> bool:
        return len(self.rounds) < 3 or not self._off(len(self.rounds) - 1)


async def _watched(
    reading: Awaitable[float],
    busy: Callable[[], bool],
    sleep: Callable[[float], Awaitable[None]],
    poll: float | None,
) -> tuple[float, bool]:
    if poll is None:
        value = await reading
        return value, busy()
    seen = False

    async def watch() -> None:
        nonlocal seen
        while True:
            await sleep(poll)
            seen = seen or busy()

    watcher = asyncio.ensure_future(watch())
    try:
        value = await reading
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
    return value, seen or busy()


async def choose(
    candidates: Sequence[int],
    work: Callable[[int], Awaitable[float | tuple[float, float]]],
    *,
    least_seconds: float,
    seconds: float,
    kept: int | None = None,
    min_rounds: int = 3,
    max_rounds: int = 9,
    worth: float = 0.03,
    tolerance: float = 0.05,
    settle: float = 0.05,
    warm_seconds: float = 0.0,
    max_warmups: int = 6,
    busy: Callable[[], bool] = lambda: False,
    pause: float = 5.0,
    poll: float | None = 1.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    heard: Callable[[int, float], None] | None = None,
    earlier: Sequence[Mapping[int, float]] = (),
    climb: float | None = None,
    near: int = 3,
) -> Choice:
    ordered = sorted(set(candidates))
    if not ordered:
        return Choice(None, NONE_FIT)
    started = clock()
    taking = _Taking(clock=clock, end=started + seconds, settle=settle)
    taking.rounds = [
        {one: value for one, value in kept_round.items() if one in ordered}
        for kept_round in earlier
    ]
    state = _Choosing(
        ordered=ordered,
        work=work,
        taking=taking,
        least_seconds=least_seconds,
        kept=kept,
        min_rounds=min_rounds,
        worth=worth,
        tolerance=tolerance,
        busy=busy,
        pause=pause,
        poll=poll,
        heard=heard,
        sleep=sleep,
        climb=climb,
        near=near,
        earlier=bool(earlier),
    )
    warmups = 0
    if not taking.rounds:
        warmups = await state.warm_up(started, warm_seconds, max_warmups, settle)

    rounds = 0
    while rounds < max_rounds and state.live():
        out = await state.one_round(rounds)
        rounds += 1
        settled = taking.settled()
        taking.drop_unsettled()
        state.prune()
        if out or (state.decided()[0] is not None and settled):
            break
    return state.result(rounds, started, warmups)


@dataclass
class _Choosing:
    ordered: list[int]
    work: Callable[[int], Awaitable[float | tuple[float, float]]]
    taking: _Taking
    least_seconds: float
    kept: int | None
    min_rounds: int
    worth: float
    tolerance: float
    busy: Callable[[], bool]
    pause: float
    poll: float | None
    heard: Callable[[int, float], None] | None
    sleep: Callable[[float], Awaitable[None]]
    climb: float | None
    near: int
    earlier: bool
    focus: list[int] = field(default_factory=list)
    climbed: dict[int, float] = field(default_factory=dict)
    lost: set[int] = field(default_factory=set)

    def length_for(self, candidate: int) -> float:
        figure = self.taking.figure(candidate)
        if len(figure.readings) >= 2 and figure.spread < self.worth:
            return self.least_seconds / 2
        return self.least_seconds

    async def _run(self, candidate: int, began: float, timed: list[float]) -> float:
        clock = self.taking.clock
        least = self.length_for(candidate)
        while True:
            did = await self.work(candidate)
            amount, seconds = did if isinstance(did, tuple) else (did, None)
            timed[0] += amount
            timed[1] = clock() - began if seconds is None else timed[1] + seconds
            if timed[1] >= least:
                return timed[0]

    def prune(self) -> None:
        figures = [one for one in self.taking.figures(self.live()) if len(one.readings) >= 2]
        if len(figures) < 2:
            return
        leader = max(figures, key=lambda one: one.middle)
        for one in figures:
            if one is not leader and beats(leader, one, worth=LOST):
                self.lost.add(one.candidate)

    async def reading(self, candidate: int) -> float | None:
        taking = self.taking
        clock = taking.clock
        while taking.room_for(candidate, self.least_seconds):
            if self.busy():
                taking.busy_last = True
                await self.sleep(max(0.01, min(self.pause, taking.end - clock())))
                continue
            began = clock()

            timed = [0.0, 0.0]

            try:
                amount, was_busy = await _watched(
                    self._run(candidate, began, timed), self.busy, self.sleep, self.poll
                )
            except Unfit as why:
                taking.unfit[candidate] = str(why) or "unfit"
                return None
            took = timed[1]
            taking.lasted[candidate] = took
            if was_busy:
                taking.discarded[candidate] = taking.discarded.get(candidate, 0) + 1
                taking.busy_last = True
                continue
            taking.busy_last = False
            value = amount / took if took > 0 else 0.0
            if self.heard is not None:
                self.heard(candidate, value)
            return value
        return None

    async def warm_up(
        self, started: float, warm_seconds: float, max_warmups: int, settle: float
    ) -> int:
        warmups = 0
        widest = self.ordered[-1]
        last: float | None = None
        while warmups < max_warmups:
            value = await self.reading(widest)
            if value is None:
                break
            warmups += 1
            agreed = last is not None and abs(value - last) <= settle * abs(last)
            if agreed and self.taking.clock() - started >= warm_seconds:
                break
            last = value
        return warmups

    def live(self) -> list[int]:
        unfit = [one for one in self.ordered if one in self.taking.unfit]
        fit = [
            one for one in self.ordered if (not unfit or one < min(unfit)) and one not in self.lost
        ]
        return [one for one in fit if one in self.focus] if self.focus else fit

    def once(self) -> dict[int, float]:
        live = self.live()
        fit = [one for one in self.ordered if one not in self.taking.unfit]
        return {
            one: value
            for one, value in self.climbed.items()
            if one in fit and one not in live and one not in self.lost
        }

    def decided(self) -> tuple[int | None, str, int | None]:
        if not self.live():
            return None, NONE_FIT, None
        figures = self.taking.figures(self.live())
        if far_apart(figures):
            best = max(figures, key=lambda one: one.middle).candidate
            return best, CLEAR, best
        if len(figures) == 1 and self.lost and len(figures[0].readings) >= self.min_rounds:
            return figures[0].candidate, CLEAR, figures[0].candidate
        return verdict(
            figures,
            self.once(),
            least_readings=self.min_rounds,
            worth=self.worth,
            tolerance=self.tolerance,
            kept=self.kept,
        )

    def _climbing(self, rounds: int) -> bool:
        return self.climb is not None and rounds == 0 and not self.earlier

    async def one_round(self, rounds: int) -> bool:
        this: dict[int, float] = {}
        out = False
        for one in self.live() if rounds % 2 == 0 else list(reversed(self.live())):
            if one not in self.live():
                continue
            value = await self.reading(one)
            if value is None and one not in self.taking.unfit:
                out = True
                break
            if value is not None:
                this[one] = value
                climb = self.climb
                if climb is not None and self._climbing(rounds) and _climb_ends(this, climb):
                    break
        if this:
            self.taking.rounds.append(this)
        if self._climbing(rounds) and this:
            read = sorted(this)
            best = read.index(max(read, key=lambda at: this[at]))
            focus = read[max(0, best - 1) : best + 2][: self.near]
            floor = (1 - NEAR_LEADER) * this[read[best]]
            near = next(at for at in read if this[at] >= floor)
            self.focus[:] = sorted({near, *focus})
            self.climbed.update(this)
        return out

    def result(self, rounds: int, started: float, warmups: int) -> Choice:
        taking = self.taking
        chosen, why, leaning = self.decided()
        if chosen is None and why == OUT_OF_TIME and taking.busy_last:
            why = BUSY
        figures = tuple(
            Figure(one.candidate, (self.climbed[one.candidate],))
            if not one.readings
            and one.unfit is None
            and one.candidate in self.climbed
            and one.candidate not in self.focus
            else one
            for one in taking.figures(self.ordered)
        )
        return Choice(
            chosen=chosen,
            why=why,
            figures=figures,
            rounds=rounds,
            seconds=taking.clock() - started,
            warmups=warmups + taking.dropped,
            standing=standing(taking.figures(self.live()), worth=self.worth) if self.live() else (),
            leaning=leaning,
        )


def _climb_ends(this: Mapping[int, float], climb: float) -> bool:
    got = [this[at] for at in sorted(this)]
    return len(got) >= 3 and all(
        later < sooner * (1 + climb) for sooner, later in zip(got[-3:-1], got[-2:], strict=True)
    )
