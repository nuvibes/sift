# SPDX-License-Identifier: AGPL-3.0-or-later
"""Choosing by measuring, on simulated work whose right answer is known: noise, drift, a slow
start, a near tie, other programs busy, a candidate that fails."""

from __future__ import annotations

import random
from collections.abc import Callable

import pytest

from sift.slices.performance import choosing
from sift.slices.performance.choosing import (
    BUSY,
    CLEAR,
    KEPT,
    NONE_FIT,
    OUT_OF_TIME,
    TOO_CLOSE,
    Figure,
    Unfit,
    choose,
    decide,
)


class Machine:
    """A simulated device: `rate(candidate, now)` units a second, each unit `unit` seconds long,
    readings off by `noise` at random; `busy(now)` says when other programs were busy."""

    def __init__(
        self,
        rate: Callable[[int, float], float],
        *,
        noise: float = 0.0,
        unit: float = 2.0,
        seed: int = 1,
        busy: Callable[[float], bool] = lambda _now: False,
        slowed_by_busy: float = 0.5,
    ) -> None:
        self.now = 0.0
        self.rate = rate
        self.noise = noise
        self.unit = unit
        self.random = random.Random(seed)
        self.busy_at = busy
        self.slowed = slowed_by_busy
        self.order: list[int] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0.01)

    def busy(self) -> bool:
        return self.busy_at(self.now)

    async def work(self, candidate: int) -> float:
        self.order.append(candidate)
        began = self.now
        self.now += self.unit
        rate = self.rate(candidate, began)
        if self.busy_at(began) or self.busy_at(self.now):
            rate *= self.slowed
        return self.unit * rate * (1 + self.random.gauss(0, self.noise))


def curve(**at: float) -> Callable[[int, float], float]:
    table = {int(key[1:]): value for key, value in at.items()}
    return lambda candidate, _now: table[candidate]


async def chosen(
    machine: Machine, candidates: tuple[int, ...] = (1, 2, 4, 8), **knobs: object
) -> choosing.Choice:
    knobs = {"least_seconds": 4.0, "seconds": 600.0, "poll": None, **knobs}
    return await choose(
        candidates,
        machine.work,
        busy=machine.busy,
        clock=machine.clock,
        sleep=machine.sleep,
        **knobs,  # type: ignore[arg-type]
    )


async def test_the_smallest_within_reach_of_the_best_is_chosen_on_steady_readings() -> None:
    machine = Machine(curve(c1=1.0, c2=1.9, c4=3.0, c8=3.05), noise=0.01)
    found = await chosen(machine)
    assert (found.chosen, found.why) == (4, CLEAR)
    assert found.rounds == 3, "clear after the least rounds, so it stops"


async def test_noise_never_leads_more_than_the_tolerance_from_the_best() -> None:
    """Many runs with noisy readings: a choice is never 5% off the best; can't tell is allowed."""
    worst = 0.0
    told = 0
    for seed in range(60):
        rates = {1: 1.0, 2: 1.8, 4: 2.6, 8: 2.75, 16: 2.8}
        machine = Machine(
            curve(**{f"c{key}": value for key, value in rates.items()}), noise=0.03, seed=seed
        )
        found = await chosen(machine, (1, 2, 4, 8, 16))
        if found.chosen is None:
            continue
        told += 1
        worst = max(worst, 1 - rates[found.chosen] / max(rates.values()))
    assert worst <= 0.05
    assert told >= 30, "noise this size still lets most runs choose"


async def test_drift_falls_on_every_candidate_alike() -> None:
    """The device slows steadily all run; the wider candidates, if always measured last, would
    read worse. Rounds forward and back cancel it."""

    def slowing(candidate: int, now: float) -> float:
        return {1: 1.0, 2: 1.97, 4: 2.0, 8: 2.02}[candidate] * (1 - now / 1000)

    found = await chosen(Machine(slowing, noise=0.005), min_rounds=4)
    assert found.chosen == 2


async def test_a_slow_first_minute_is_warmed_through_and_not_counted() -> None:
    """The first minute runs at half speed (a cold cache, a clock ramping up); readings of ten
    seconds. The rounds taken in it read off from the later ones and are dropped."""
    true = {1: 1.0, 2: 2.0, 4: 2.02, 8: 2.03}

    def cold(candidate: int, now: float) -> float:
        return true[candidate] * (0.5 if now < 60 else 1.0)

    found = await chosen(Machine(cold, noise=0.005), least_seconds=10.0)
    assert found.chosen == 2
    assert found.warmups >= 3
    assert all(one.middle > 0.95 * true[one.candidate] for one in found.figures)


async def test_a_near_tie_goes_to_the_smaller() -> None:
    machine = Machine(curve(c1=1.0, c2=1.97, c4=2.0, c8=2.01), noise=0.02)
    found = await chosen(machine)
    assert found.chosen == 2


async def test_a_gain_too_small_to_prove_and_too_large_to_ignore_is_cant_tell() -> None:
    """Eight percent apart under twenty percent noise, with three rounds allowed."""
    machine = Machine(curve(c1=1.0, c2=1.08), noise=0.2, seed=3)
    found = await chosen(machine, (1, 2), max_rounds=3)
    assert found.chosen in {None, 2}
    if found.chosen is None:
        assert found.why == TOO_CLOSE


async def test_a_busy_reading_is_thrown_away_and_taken_again() -> None:
    """Other programs busy from 30 s to 40 s: what was read then is not counted."""
    machine = Machine(
        curve(c1=1.0, c2=2.0, c4=2.01, c8=2.02),
        busy=lambda now: 30 <= now < 40,
        slowed_by_busy=0.1,
    )
    found = await chosen(machine, max_warmups=0)
    assert found.chosen == 2
    assert sum(one.discarded for one in found.figures) >= 1
    assert all(min(one.readings) > 0.9 for one in found.figures)


async def test_busy_the_whole_time_says_so_and_does_not_loop() -> None:
    machine = Machine(curve(c1=1.0, c2=2.0), busy=lambda _now: True)
    found = await chosen(machine, (1, 2), seconds=120.0)
    assert (found.chosen, found.why) == (None, BUSY)
    assert machine.now <= 125.0
    assert machine.order == [], "nothing measured while busy"


async def test_out_of_time_is_cant_tell() -> None:
    machine = Machine(curve(c1=1.0, c2=2.0, c4=3.0, c8=3.1), unit=10.0)
    found = await chosen(machine, seconds=50.0, least_seconds=10.0, max_warmups=0)
    assert (found.chosen, found.why) == (None, OUT_OF_TIME)
    assert machine.now <= 60.0


async def test_each_reading_lasts_the_least_it_is_given_until_its_readings_agree() -> None:
    """Two readings of 5 s each; once a candidate's agree within `worth`, half that. The one that
    clearly lost after two rounds is not read again."""
    machine = Machine(curve(c1=1.0, c2=2.0), unit=1.0)
    found = await chosen(machine, (1, 2), least_seconds=5.0, max_warmups=0)
    assert found.chosen == 2 and found.rounds == 3
    assert machine.order.count(1) == 5 + 5
    assert machine.order.count(2) == 5 + 5 + 3, "the third reading lasts half, in whole units"


async def test_an_unfit_candidate_and_every_wider_one_drop_out() -> None:
    async def work(candidate: int) -> float:
        if candidate == 4:  # 8 would read well, but a wider one than an unfit one is never read
            raise Unfit("fell behind")
        await machine.sleep(2.0)
        return 2.0 * candidate

    machine = Machine(curve(c1=1.0))
    found = await choose(
        (1, 2, 4, 8),
        work,
        least_seconds=2,
        seconds=300,
        clock=machine.clock,
        sleep=machine.sleep,
        poll=None,
    )
    assert found.chosen == 2
    assert found.figure(4).unfit == "fell behind"  # type: ignore[union-attr]
    assert not found.figure(8).readings  # type: ignore[union-attr]


async def test_every_candidate_unfit_is_none_fit() -> None:
    async def work(_candidate: int) -> float:
        raise Unfit("failed")

    machine = Machine(curve(c1=1.0))
    found = await choose(
        (1, 2),
        work,
        least_seconds=1,
        seconds=60,
        clock=machine.clock,
        sleep=machine.sleep,
        poll=None,
    )
    assert (found.chosen, found.why) == (None, NONE_FIT)


async def test_a_kept_choice_changes_only_on_proof() -> None:
    """Kept at 4: readings where 2 and 4 are within noise keep it; a clear loss moves it."""
    two = Figure(2, (1.96, 1.97, 1.95), taken=(0, 1, 2))
    four = Figure(4, (2.0, 2.04, 1.97), taken=(0, 1, 2))
    rule = {"least_readings": 3, "worth": 0.03, "tolerance": 0.05}
    assert decide([two, four], **rule) == (2, CLEAR)  # type: ignore[arg-type]
    assert decide([two, four], kept=4, **rule) == (4, KEPT)  # type: ignore[arg-type]
    same = Figure(4, (1.96, 1.97, 1.95), taken=(0, 1, 2))
    assert decide([two, same], kept=4, **rule) == (2, CLEAR)  # type: ignore[arg-type]

    worse = Machine(curve(c1=1.0, c2=2.0, c4=1.5, c8=1.4), noise=0.01)
    assert (await chosen(worse, kept=4)).chosen == 2


async def test_readings_kept_from_an_interrupted_choice_are_carried_on() -> None:
    machine = Machine(curve(c1=1.0, c2=2.0), noise=0.0)
    found = await chosen(machine, (1, 2), earlier=[{1: 1.0, 2: 2.0}, {1: 1.0, 2: 2.0}])
    assert found.chosen == 2 and found.rounds == 1


async def test_the_watch_catches_busy_inside_a_long_reading() -> None:
    """Busy only in the middle of a reading: asked before and after, it would be missed."""
    import asyncio

    machine = Machine(curve(c1=1.0, c2=2.0), busy=lambda now: 3 <= now < 4)

    async def work(candidate: int) -> float:
        for _ in range(8):
            machine.now += 1.0
            await asyncio.sleep(0)
        return 8.0 * candidate

    async def turn(_seconds: float) -> None:
        await asyncio.sleep(0)

    found = await choose(
        (1, 2),
        work,
        least_seconds=8,
        seconds=600,
        clock=machine.clock,
        sleep=turn,
        busy=machine.busy,
        poll=1.0,
        max_warmups=0,
    )
    assert found.figure(1).discarded == 1  # type: ignore[union-attr]
    assert found.chosen == 2


def test_the_rule_on_figures() -> None:
    small = Figure(1, (1.0, 1.01, 0.99))
    big_proven = Figure(2, (1.2, 1.21, 1.19))
    big_overlapping = Figure(2, (1.0, 1.3, 1.1))
    assert decide([small, big_proven], least_readings=3, worth=0.03, tolerance=0.05) == (2, CLEAR)
    assert decide([small, big_overlapping], least_readings=3, worth=0.03, tolerance=0.05) == (
        None,
        TOO_CLOSE,
    )
    tie = Figure(2, (1.01, 1.012, 1.008))
    assert decide([small, tie], least_readings=3, worth=0.03, tolerance=0.05) == (1, CLEAR)
    assert decide([small], least_readings=4, worth=0.03, tolerance=0.05) == (None, OUT_OF_TIME)


def test_more_readings_narrow_the_spread() -> None:
    few = Figure(1, (0.9, 1.0, 1.1))
    many = Figure(1, (0.9, 1.0, 1.1, 0.95, 1.05, 1.0, 0.98, 1.02, 1.01))
    assert many.spread < few.spread
    assert Figure(1, (1.0, 1.0, 1.0)).spread == pytest.approx(2 * choosing.FLOOR)


async def test_cant_tell_keeps_a_value_still_standing_and_leaves_one_proven_worse() -> None:
    """Noisy near tie between 1 and 2, with 8 clearly worse: a default of 2 stays, a default of 8
    or one no longer among the candidates moves to the smallest still standing, not sure."""
    machine = Machine(curve(c1=1.0, c2=1.07, c4=0.4, c8=0.3), noise=0.12, seed=4)
    found = await chosen(machine, max_rounds=3)
    assert found.chosen is None
    assert 8 not in found.standing and 4 not in found.standing
    assert 2 in found.standing and found.settled(2, kept=True) == (2, False)
    for held in (8, 32):
        picked, sure = found.settled(held, kept=True)
        assert picked in found.standing and not sure


def _standing(**middles: tuple[float, ...]) -> choosing.Choice:
    figures = tuple(
        Figure(int(key[1:]), values, taken=tuple(range(len(values))))
        for key, values in middles.items()
    )
    return choosing.Choice(
        None, TOO_CLOSE, figures=figures, standing=tuple(one.candidate for one in figures)
    )


def test_unsure_and_nothing_kept_runs_the_best_reading_unless_a_smaller_is_surely_near() -> None:
    """The fault this guards: 8 run, read 10.8% below 16, because it was the smallest standing."""
    far = _standing(c8=(0.89, 0.90, 0.88), c16=(1.0, 0.99, 1.01))
    assert far.settled(2) == (16, False)
    assert far.settled(8, kept=True) == (16, False), "a kept value read 10% below is left too"
    near = _standing(c8=(0.98, 0.985, 0.975), c16=(1.0, 0.99, 1.01))
    assert near.settled(2) == (8, False)
    loose = _standing(c8=(0.97, 0.85, 1.09), c16=(1.0, 0.99, 1.01))
    assert loose.settled(2) == (16, False), "within 5% only on its middle, not on the evidence"
    kept_near = _standing(c4=(0.97, 0.965, 0.975), c8=(0.98, 0.985, 0.975), c16=(1.0, 0.99, 1.01))
    assert kept_near.settled(4, kept=True) == (4, False)
    assert kept_near.settled(4) == (4, False)


def test_settled_takes_the_choice_and_keeps_the_held_value_when_nothing_was_measured() -> None:
    assert choosing.Choice(4, CLEAR, standing=(4, 8)).settled(8) == (4, True)
    assert choosing.Choice(None, BUSY).settled(8) == (8, False)
    held_unread = choosing.Choice(None, TOO_CLOSE, standing=(1, 2))
    assert held_unread.settled(2, kept=True) == (2, False)
    assert held_unread.settled(8) == (8, False), "no readings: the held value stays"


async def test_the_newest_round_must_read_as_the_rest_before_it_stops() -> None:
    """Clear after three rounds, but the third read the whole device 30% slow: one more."""
    rounds: list[int] = []

    def rate(candidate: int, now: float) -> float:
        return {1: 1.0, 2: 1.5}[candidate] * (0.7 if 8.0 <= now < 12.0 else 1.0)

    machine = Machine(rate, unit=2.0)
    found = await chosen(machine, (1, 2), least_seconds=2.0, max_warmups=0)
    rounds.append(found.rounds)
    assert found.chosen == 2 and found.rounds >= 4


async def test_far_apart_two_rounds_are_enough() -> None:
    """Twenty times apart: no reading to come can change the answer."""
    machine = Machine(curve(c1=1.0, c2=20.0), noise=0.05)
    found = await chosen(machine, (1, 2), max_warmups=0)
    assert (found.chosen, found.why, found.rounds) == (2, CLEAR, 2)
    near = Machine(curve(c1=1.0, c2=1.5), noise=0.05)
    assert (await chosen(near, (1, 2), max_warmups=0)).rounds >= 3


async def test_after_a_climb_only_the_best_and_its_neighbours_are_read() -> None:
    """Seven widths, gains fading from 8: after the climb the rounds read
    only the best of it and its neighbours, and the answer is within 5% of the best."""
    rates = {1: 1.0, 2: 1.9, 4: 3.3, 6: 4.2, 8: 4.6, 12: 4.7, 16: 4.75}
    machine = Machine(curve(**{f"c{at}": value for at, value in rates.items()}), noise=0.01)
    found = await chosen(machine, tuple(rates), climb=0.05, max_warmups=0, least_seconds=2.0)
    assert found.chosen is not None and rates[found.chosen] >= 0.95 * max(rates.values())
    after = machine.order[len(rates) :]
    assert set(after) <= {8, 12, 16} and len(set(after)) <= 3


async def test_a_climb_goes_on_past_a_shoulder() -> None:
    """One small step, then the curve rises again: the climb does not stop at the shoulder."""
    rates = {1: 1.0, 2: 1.02, 4: 2.0, 6: 3.0, 8: 3.05, 12: 3.06}
    machine = Machine(curve(**{f"c{at}": value for at, value in rates.items()}), noise=0.005)
    found = await chosen(machine, tuple(rates), climb=0.05, max_warmups=0)
    assert found.chosen in (6, 8)


async def test_a_candidate_that_clearly_lost_is_not_read_again() -> None:
    """Width 1 reads a third of the best: set aside once it has lost by `LOST`, so it has fewer
    readings than the least rounds, while the rest read on."""
    machine = Machine(curve(c1=1.0, c2=3.0, c4=3.1, c8=3.12), noise=0.03, seed=4)
    found = await chosen(machine, min_rounds=4)
    lost = len(found.figure(1).readings)  # type: ignore[union-attr]
    assert lost < 4 <= min(len(one.readings) for one in found.figures if one.candidate != 1)
    assert found.chosen != 1


async def test_a_tie_within_the_margin_ends_early_on_the_smallest() -> None:
    """Width 4 reads 3% under 8 with more noise than the rule can resolve: rather than read on to
    `max_rounds`, the choice ends at the least rounds on the smaller."""
    machine = Machine(curve(c4=2.9, c8=3.0), noise=0.03, seed=0)
    found = await chosen(machine, (4, 8), max_rounds=9)
    assert (found.chosen, found.why, found.rounds) == (4, choosing.TIE, 3)


def test_a_tie_needs_every_candidate_near_the_leader() -> None:
    near = Figure(4, (3.0, 2.98, 3.02), taken=(0, 1, 2))
    best = Figure(8, (3.03, 3.01, 3.05), taken=(0, 1, 2))
    far = Figure(2, (2.6, 2.62, 2.58), taken=(0, 1, 2))
    assert choosing.tied((near, best), least_readings=3) == 4
    assert choosing.tied((near, best), least_readings=3, kept=8) == 8
    assert choosing.tied((far, near, best), least_readings=3) is None
    assert choosing.tied((near, best), least_readings=4) is None
