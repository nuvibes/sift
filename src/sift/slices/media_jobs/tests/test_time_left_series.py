# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recorded day of a large library on a network share, its read and its four passes all running,
replayed through the ledger and Activity's rows. Nothing finished in it, so each time said is
scored against the finish the next hours' real work points to, each family done with its slowest
type and a pass no sooner than the read."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.media_jobs.tests import series

pytestmark = pytest.mark.integration

HOUR = 3600.0
#: The share of ranged minutes whose range holds the finish, next hour and next three hours.
BAR = 89
#: Each family's share of ranged minutes held over the next hour, and its median width, as the
#: replay reads them: the same at every replay.
DAY = {
    "scan": (90.9, 1.70),
    "fingerprint": (94.7, 1.70),
    "identify": (90.5, 2.06),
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
    # Every family said one time or none: 4.5 hours of a folder count said nothing at all.
    assert {round(one["said"] or 0) for one in series.scored(day, said, None).values()} == {55}


async def test_each_family_says_its_own_time_and_calculating_while_the_walk_counts(
    temp_db: Database,
) -> None:
    day = series.load("library-day.csv.gz")
    said = await series.play(day, temp_db)
    scored = series.scored(day, said, HOUR)
    # Calculating while the walk counts, and Generate while two of its types have never finished.
    assert {family: round(one["said"] or 0) for family, one in scored.items()} == {
        "scan": 56,
        "generate": 19,
        "fingerprint": 56,
        "identify": 56,
        "semantic": 56,
    }
    for over in (HOUR, 3 * HOUR):
        held = _held(said, day, over)
        # Generate's ranges are scored at two minutes only: its previews finished one an hour.
        assert held.pop("generate") == 0
        assert all((one or 0) >= BAR for one in held.values()), (over, held)
    # Held by its width, not by a range wide enough to hold anything: the high end at most three
    # times the low at the median minute.
    assert all((one["width"] or 0) <= 3 for one in scored.values())
    # A ratchet on the next hour: held no less often, and no wider at the median minute.
    for family, (right, wide) in DAY.items():
        assert (scored[family]["held"] or 0) >= right, (family, scored[family])
        assert (scored[family]["width"] or 0) <= wide, (family, scored[family])
    # The passes with a window each say their own: on that day every one said the same; replayed,
    # none share a window at any of 342 reads.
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
