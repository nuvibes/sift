# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.media_jobs.tests import series

pytestmark = pytest.mark.integration

HOUR = 3600.0
BAR = 89
DAY = {
    "scan": (90.9, 1.70),
    "fingerprint": (94.7, 1.70),
    "identify": (91.2, 2.07),
    "semantic": (91.2, 1.70),
}


def _held(said: list[series.Said], day: series.Day, over: float | None) -> dict[str, int | None]:
    return {
        family: None if one["held"] is None else round(one["held"])
        for family, one in series.scored(day, said, over).items()
    }


def test_what_the_screen_said_that_day_held_the_read_and_missed_the_passes() -> None:
    day = series.load("library-day.csv.gz")
    said = series.recorded(day)
    assert _held(said, day, HOUR) == {
        "scan": 100,
        "generate": 33,
        "fingerprint": 4,
        "identify": 2,
        "semantic": 75,
    }
    assert {round(one["said"] or 0) for one in series.scored(day, said, None).values()} == {55}


async def test_each_family_says_its_own_time_and_calculating_while_the_walk_counts(
    temp_db: Database,
) -> None:
    day = series.load("library-day.csv.gz")
    said = await series.play(day, temp_db)
    scored = series.scored(day, said, HOUR)
    assert {family: round(one["said"] or 0) for family, one in scored.items()} == {
        "scan": 56,
        "generate": 19,
        "fingerprint": 56,
        "identify": 56,
        "semantic": 56,
    }
    for over in (HOUR, 3 * HOUR):
        held = _held(said, day, over)
        assert held.pop("generate") == 0
        assert all((one or 0) >= BAR for one in held.values()), (over, held)
    assert all((one["width"] or 0) <= 3 for one in scored.values())
    for family, (right, wide) in DAY.items():
        assert (scored[family]["held"] or 0) >= right, (family, scored[family])
        assert (scored[family]["width"] or 0) <= wide, (family, scored[family])
    windows: dict[float, dict[str, tuple[int | None, int | None]]] = {}
    for one in said:
        if one.family != "scan" and one.slow:
            windows.setdefault(one.at, {})[one.family] = (one.quick, one.slow)
    three = [
        {mine["fingerprint"], mine["identify"], mine["semantic"]}
        for mine in windows.values()
        if {"fingerprint", "identify", "semantic"} <= set(mine)
    ]
    assert len(three) == 342 and sum(len(one) < 3 for one in three) == 0
