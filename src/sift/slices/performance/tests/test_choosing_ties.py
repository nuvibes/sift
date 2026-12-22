# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tie between a small width and a large one goes to the small one, whichever widths happened to
be read again: fed the three whole runs of the card where 2 and 6 read within 1% of each other and
the answer came out 6, 6 and 2."""

from __future__ import annotations

import pytest

from sift.slices.performance import choosing
from sift.slices.performance.choosing import (
    SMALLER,
    TOO_CLOSE,
    Choice,
    Figure,
    lean,
    verdict,
)
from sift.slices.performance.selftest_figures import how_sure
from sift.slices.performance.tests.test_choosing import Machine, chosen, curve

#: What the card's choice runs on when nothing was kept (`measure_encoder.CAREFUL_PREVIEWS`).
HELD = 1


def figure(candidate: int, middle: float, low: float, high: float, readings: int = 3) -> Figure:
    """A figure whose readings give this middle and this low and high (`Figure.half`)."""
    shape = {2: [1.0, -1.0], 3: [1.0, -1.0, 0.0], 4: [1.0, -1.0, 0.5, -0.5]}[readings]
    unit = Figure(candidate, tuple(middle + step for step in shape)).half
    scale = (high - low) / 2 / unit
    return Figure(candidate, tuple(middle + step * scale for step in shape))


#: The three runs as recorded on the quiet PC: what was read again, and what was read once.
RUN_1 = (
    [
        figure(4, 1.6388, 0.9535, 2.3242, 4),
        figure(6, 1.7719, 1.1887, 2.3551, 4),
        figure(8, 1.5654, 1.5316, 1.5993, 4),
    ],
    {1: 1.1537, 2: 1.7479, 3: 1.29},
)
RUN_2 = ([figure(6, 1.7463, 1.55, 1.94, 2)], {2: 1.7647})
RUN_3 = (
    [
        figure(1, 1.101, -0.002, 2.20),
        figure(2, 1.7742, 1.35, 2.20),
        figure(3, 1.3003, 0.73, 1.88),
    ],
    {4: 1.6406, 6: 1.7689, 8: 1.5647},
)


def answer(run: tuple[list[Figure], dict[int, float]]) -> tuple[int, bool, str]:
    figures, once = run
    picked, why, leaning = verdict(
        figures, once, least_readings=3, worth=0.03, tolerance=0.05, kept=None
    )
    standing = choosing.standing(figures, worth=0.03)
    found = Choice(picked, why, tuple(figures), standing=standing, leaning=leaning)
    number, sure = found.settled(HELD)
    return number, sure, why


@pytest.mark.parametrize("run", [RUN_1, RUN_2, RUN_3], ids=["run-1", "run-2", "run-3"])
def test_the_three_runs_give_one_answer_the_smaller(
    run: tuple[list[Figure], dict[int, float]],
) -> None:
    number, sure, why = answer(run)
    assert number == 2
    if sure:
        assert why == SMALLER


def test_which_widths_were_read_again_does_not_change_the_answer() -> None:
    """Run 1 as if 2 had been read again and 6 only once: still 2."""
    swapped = (
        [figure(2, 1.7479, 1.20, 2.30, 4), figure(4, 1.6388, 0.9535, 2.3242, 4)],
        {1: 1.1537, 3: 1.29, 6: 1.7719, 8: 1.5654},
    )
    assert answer(swapped)[0] == answer(RUN_1)[0] == 2


def test_a_width_read_once_within_the_spread_of_the_choice_leaves_it_unsure_unless_smaller_wins() -> (
    None
):
    proven = [figure(1, 1.0, 0.98, 1.02), figure(2, 1.80, 1.76, 1.84), figure(3, 1.30, 1.27, 1.33)]
    larger_within = verdict(proven, {6: 1.82}, least_readings=3, worth=0.03, tolerance=0.05)
    assert larger_within == (2, SMALLER, 2)
    larger_above = verdict(proven, {6: 2.10}, least_readings=3, worth=0.03, tolerance=0.05)
    assert larger_above[:2] == (None, TOO_CLOSE)
    smaller_within = verdict(
        [figure(2, 1.0, 0.90, 1.10), figure(4, 1.80, 1.70, 1.90), figure(6, 1.30, 1.2, 1.4)],
        {3: 1.72},
        least_readings=3,
        worth=0.03,
        tolerance=0.05,
    )
    assert smaller_within == (3, SMALLER, 3)
    alone = verdict(proven, {}, least_readings=3, worth=0.03, tolerance=0.05)
    assert alone[0] == 2 and alone[1] != SMALLER


def test_the_smaller_wins_rule_reads_every_width() -> None:
    assert lean([figure(6, 1.77, 1.70, 1.84)], {2: 1.75, 1: 1.15}, worth=0.03) == 2
    assert lean([figure(6, 1.77, 1.74, 1.80)], {2: 1.60}, worth=0.03) == 6, "2 proven worse"


def test_the_screen_says_the_smaller_won() -> None:
    said = how_sure(SMALLER, sure=True, rounds=3, low=1.7, high=1.8, unit="previews a second")
    assert "so Sift uses the smaller one" in said


async def test_after_a_climb_the_smallest_near_the_best_is_read_again_and_runs() -> None:
    """The card's curve with 2 and 6 alike: the climb's best is 6, and 2 is read again and wins."""
    rates = {1: 1.15, 2: 1.75, 3: 1.29, 4: 1.64, 6: 1.77, 8: 1.57}
    machine = Machine(curve(**{f"c{at}": value for at, value in rates.items()}), noise=0.005)
    found = await chosen(machine, tuple(rates), climb=0.05, near=3, max_warmups=0)
    assert machine.order[len(rates) :].count(2) >= 3
    assert found.settled(HELD)[0] == 2
