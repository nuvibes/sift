# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choosing between candidates by measuring them: readings taken round after round, each candidate
in turn, forward then back, so drift falls on all of them alike. Knows nothing of what it measures.

A candidate is a number where smaller costs less (encodes at the same time, readers, a batch). Its
work returns how much it did, or that and the seconds it took by its own timing; a reading is the
amount over the seconds, the work repeated until the reading lasts at least `least_seconds`.
Higher is better.

The rule: the smaller candidate wins unless a larger one is proven better, its gain past the spread
of both. A kept choice changes only on the same proof. A candidate that has clearly lost is not
read again; candidates that read alike within the margin end the choice early, since which one runs
decides nothing (`TIE`). Where the readings cannot settle it the answer is "can't tell", with why.
"""

from __future__ import annotations

import asyncio
import math
import statistics
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field

#: Why there is or is no choice.
CLEAR = "clear"
"""A choice, proven by the rule."""
KEPT = "kept"
"""The kept choice stands: nothing was proven better, nor proven as good for less."""
BUSY = "busy"
"""Other programs were busy for too much of the time allowed: too few good readings."""
DISTURBED = "other programs were busy"
"""The words in every sentence of a run that says a reading may be wrong for it: the view marks
each such sentence as a warning by them."""
OUT_OF_TIME = "out_of_time"
"""The time allowed ran out before enough readings were taken."""
TOO_CLOSE = "too_close"
"""A larger candidate may be better by more than the tolerance, but not past the spread."""
NONE_FIT = "none_fit"
"""Every candidate's work failed or was unfit."""
TIE = "tie"
"""The candidates still standing read within `NEAR_LEADER` of each other, so which one runs
decides nothing worth more readings: the smallest of them, or the kept one."""
SMALLER = "smaller"
"""The smaller wins: a candidate read once sat within the spread of the one proven, or a smaller
one read within `NEAR_LEADER` of the best and nothing was proven better than it. More at the same
time costs for nothing, so the smaller one runs."""

#: A candidate the leader beats by more than this, past the spread of both, has clearly lost and is
#: not read again.
LOST = 0.10

#: A figure's middle is never trusted closer than this share of itself: timer and scheduling.
FLOOR = 0.005

#: Where nothing is sure, no candidate whose best estimate is this far below the best one's is run.
NEAR_LEADER = 0.05

#: The expected range of n normal readings in standard deviations, n from 2 to 12.
_RANGE_TO_SIGMA = (1.128, 1.693, 2.059, 2.326, 2.534, 2.704, 2.847, 2.970, 3.078, 3.173, 3.258)

#: Student's t at 97.5% for n - 1 degrees of freedom, n from 2 to 12; 2.0 past them.
_T = (12.71, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201)

#: A median's error against a mean's, for normal readings.
_MEDIAN_ERROR = 1.253


class Unfit(Exception):
    """Raised by a candidate's work where the candidate may not be chosen (it failed, or the
    application fell behind under it). Its words are kept as the reason."""


@dataclass(frozen=True)
class Figure:
    """One candidate's good readings, and what they say."""

    candidate: int
    readings: tuple[float, ...] = ()
    discarded: int = 0
    """Readings thrown away because other programs were busy while they were taken."""
    unfit: str | None = None
    taken: tuple[int, ...] = ()
    """The round each reading was taken in, so two candidates compare reading by reading."""

    @property
    def middle(self) -> float:
        return statistics.median(self.readings) if self.readings else 0.0

    @property
    def half(self) -> float:
        """How far either side of the middle the true figure may be, about 95% sure: the spread
        of the readings, from their range, as the error of their median."""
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
        """The whole width of `low` to `high` as a share of the middle."""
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
    """The answer: a candidate, or None with why it can't tell."""

    chosen: int | None
    why: str
    figures: tuple[Figure, ...] = ()
    rounds: int = 0
    seconds: float = 0.0
    warmups: int = 0
    standing: tuple[int, ...] = ()
    """The fit candidates no other was proven to beat: where the choice could still be."""
    leaning: int | None = None
    """Where nothing is sure, what the smaller-wins rule picks from every candidate read (`lean`)."""

    def settled(self, held: int, *, kept: bool = False) -> tuple[int, bool]:
        """What to run, and whether it is sure: the choice. Else, not sure, to be measured again:
        `held` where it is a kept value (`kept`), still stands and reads within `NEAR_LEADER` of
        the best reading; else the smallest standing candidate surely within `NEAR_LEADER` of the
        best reading, or the best itself. `held` stays where nothing was measured at all."""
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
        """`candidate`'s figure, or the choice's."""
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
    """`one` over `other`, its middle and half: round by round where both were read in the same
    rounds, so what drifted under both cancels out; from the two figures where not."""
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
    """Whether `larger` is proven better: its gain past the spread of both, and worth having."""
    gain = ratio(larger, smaller)
    return gain is not None and gain[0] - gain[1] > 1 and gain[0] > 1 + worth


def surely_within(other: Figure, base: Figure, margin: float) -> bool:
    """Whether `other` is better than `base` by no more than `margin`, past their joint error."""
    gain = ratio(other, base)
    return gain is not None and gain[0] + gain[1] / 2 <= 1 + margin


def standing(figures: Sequence[Figure], *, worth: float) -> tuple[int, ...]:
    """The fit candidates read at least once that no other fit one is proven to beat, smallest
    first."""
    fit = sorted(
        (one for one in figures if one.unfit is None and one.readings),
        key=lambda one: one.candidate,
    )
    return tuple(
        one.candidate for one in fit if not any(beats(other, one, worth=worth) for other in fit)
    )


#: Where the best candidate's worst reading is this far over every other's best, two rounds are
#: enough: no reading to come can change the answer.
FAR_APART = 2.0


def far_apart(figures: Sequence[Figure]) -> bool:
    """Whether the best fit candidate's worst reading is `FAR_APART` over every other's best, each
    read at least twice."""
    fit = [one for one in figures if one.unfit is None]
    if len(fit) < 2 or any(len(one.readings) < 2 for one in fit):
        return False
    best = max(fit, key=lambda one: one.middle)
    worst = min(best.readings)
    return all(worst > FAR_APART * max(one.readings) for one in fit if one is not best)


def tied(figures: Sequence[Figure], *, least_readings: int, kept: int | None = None) -> int | None:
    """Where every fit candidate, each read `least_readings` times, has its middle within half
    `NEAR_LEADER` of the best and the best's gain over it is under twice `NEAR_LEADER` past their
    spread, the one to run: the kept one among them, else the smallest. None where it isn't a tie."""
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
    """Whether `larger`, read repeatedly, beats a candidate read once at `value`: that reading
    under its spread, and the gain worth having."""
    return math.isfinite(larger.half) and value < larger.low and larger.middle > value * (1 + worth)


def lean(figures: Sequence[Figure], once: Mapping[int, float], *, worth: float) -> int | None:
    """The smaller-wins answer from every candidate read, repeatedly (`figures`) or once (`once`):
    the smallest whose reading is within `NEAR_LEADER` of the best repeated one and that no
    repeated candidate beats past the spread. Which candidates happened to be read again changes
    nothing but how sure it is. None where nothing was read."""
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
    """The choice the figures prove, with the candidates read only once (`once`) held to the same
    rule: none may sit within the spread of the choice unless the smaller wins it. With why, and
    the smaller-wins answer (`lean`) for where nothing is sure."""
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
        # A larger one read once above the spread may be better; a smaller one within it may do
        # as well: neither is proven, so nothing is sure.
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
    """The choice the figures prove, or None and why; `figures` in any order."""
    fit = sorted((one for one in figures if one.unfit is None), key=lambda one: one.candidate)
    if not fit:
        return None, NONE_FIT
    if any(len(one.readings) < least_readings for one in fit):
        return None, OUT_OF_TIME
    # The best middle is never beaten, so there always is a first one not beaten.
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
    """What a choice in progress has: its rounds of readings, and the clock it keeps to."""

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
        """Round `at`'s readings against each candidate's middle in the other rounds but
        `without`, as one share; None where nothing compares."""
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
        """Whether round `at` reads off from the rest by more than `settle` and by more than the
        other rounds scatter among themselves."""
        level = self.level(at)
        if level is None:
            return False
        others = [self.level(i, at) for i in range(len(self.rounds)) if i != at]
        apart = [abs(one - 1) for one in others if one is not None]
        scatter = statistics.median(apart) if apart else 0.0
        return abs(level - 1) > max(self.settle, 3 * scatter)

    def drop_unsettled(self) -> None:
        """While the first round reads off from the rest, the device was still settling: drop it."""
        while len(self.rounds) > 2 and self._off(0):
            self.rounds.pop(0)
            self.dropped += 1

    def settled(self) -> bool:
        """Whether the newest round reads as the rest do."""
        return len(self.rounds) < 3 or not self._off(len(self.rounds) - 1)


async def _watched(
    reading: Awaitable[float],
    busy: Callable[[], bool],
    sleep: Callable[[float], Awaitable[None]],
    poll: float | None,
) -> tuple[float, bool]:
    """`reading`, with `busy` asked every `poll` seconds while it runs: its value, and whether any
    answer, the one after it included, was yes."""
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
    """Measure `candidates` and choose one. The work's `Unfit` drops a candidate and every wider one.

    `least_seconds` is the least a reading lasts, `seconds` the time allowed in all. Warm-up
    readings of the widest candidate run for `warm_seconds` and on until two in a row agree within
    `settle`. Then rounds, forward and back in turn, until the answer is clear and the newest round
    reads as the rest, or `max_rounds` or the time is used; a first round that reads off from the
    rest is dropped as part of the warm-up. A reading during which `busy` said yes is thrown away
    and taken again; while `busy` says yes before one, it waits `pause` and asks again. `earlier`
    are rounds kept from an interrupted choice, counted as taken and settled.

    With `climb`, the first round goes up from the smallest and stops after two candidates in a
    row that each gain less than `climb` over the one before; the rounds after it read only the best of
    that round and its neighbours, at most `near`. For many candidates in little time."""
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
    """A choice in progress as `choose` was asked for it: the candidates, the work that reads
    them, and where a climb's first round put the focus."""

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
    """Candidates the leader clearly beats (`LOST`): not read again, never chosen."""

    def length_for(self, candidate: int) -> float:
        """How long `candidate`'s next reading lasts: `least_seconds`, or half where its readings
        so far agree within `worth`, which a longer reading could not narrow usefully."""
        figure = self.taking.figure(candidate)
        if len(figure.readings) >= 2 and figure.spread < self.worth:
            return self.least_seconds / 2
        return self.least_seconds

    async def _run(self, candidate: int, began: float, timed: list[float]) -> float:
        """The work run on `candidate` until its readings last `length_for` it."""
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
        """Set aside each candidate, read twice or more, that the leader beats by `LOST`."""
        figures = [one for one in self.taking.figures(self.live()) if len(one.readings) >= 2]
        if len(figures) < 2:
            return
        leader = max(figures, key=lambda one: one.middle)
        for one in figures:
            if one is not leader and beats(leader, one, worth=LOST):
                self.lost.add(one.candidate)

    async def reading(self, candidate: int) -> float | None:
        """One good reading, or None where there was no time, or the candidate became unfit."""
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
        """Readings of the widest candidate until two in a row agree; how many were taken."""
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
        """The climb's single readings of the fit candidates not read again since."""
        live = self.live()
        fit = [one for one in self.ordered if one not in self.taking.unfit]
        return {
            one: value
            for one, value in self.climbed.items()
            if one in fit and one not in live and one not in self.lost
        }

    def decided(self) -> tuple[int | None, str, int | None]:
        """The choice, why, and the smaller-wins answer for where nothing is sure."""
        if not self.live():
            return None, NONE_FIT, None
        figures = self.taking.figures(self.live())
        if far_apart(figures):
            best = max(figures, key=lambda one: one.middle).candidate
            return best, CLEAR, best
        if len(figures) == 1 and self.lost and len(figures[0].readings) >= self.min_rounds:
            # Every other candidate clearly lost to this one.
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
        """One round of readings, forward or back by `rounds`; whether the time ran out in it."""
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
            # Only the best of the climb and its neighbours from here on.
            read = sorted(this)
            best = read.index(max(read, key=lambda at: this[at]))
            focus = read[max(0, best - 1) : best + 2][: self.near]
            # And the smallest that read near the best, so the smaller-wins rule has its readings.
            floor = (1 - NEAR_LEADER) * this[read[best]]
            near = next(at for at in read if this[at] >= floor)
            self.focus[:] = sorted({near, *focus})
            self.climbed.update(this)
        return out

    def result(self, rounds: int, started: float, warmups: int) -> Choice:
        """The choice the readings make, with every candidate's figure."""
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
    """Whether the climb's last two steps each gained under `climb`: one alone may be a shoulder
    before the curve rises again."""
    got = [this[at] for at in sorted(this)]
    return len(got) >= 3 and all(
        later < sooner * (1 + climb) for sooner, later in zip(got[-3:-1], got[-2:], strict=True)
    )
