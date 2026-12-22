# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass's kinds priced by what each takes of its time: fitted to its run's own minutes, so a kind
that keeps fewer workers busy is not priced at the pace another kind set."""

from __future__ import annotations

import statistics
from collections import Counter

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import ledger, ledger_estimates, ledger_run, time_left
from sift.kernel.jobs.families import Family
from sift.slices.media_jobs.tests import series
from sift.slices.media_jobs.tests.replay import Clock

VIDEO = ("describe", "video")
PICTURE = ("describe", "image")
#: Worker seconds an item, as the newest items priced them: a video's against a picture's is off.
PRICES = {VIDEO: 2.0, PICTURE: 0.13}


def _minute(videos: int, pictures: int) -> tuple[dict[tuple[str, str], float], float]:
    """A minute whose items took what a video and a picture really take: 1.75 s and 0.09 s."""
    return {VIDEO: videos, PICTURE: pictures}, videos * 1.75 + pictures * 0.09


def test_minutes_of_one_mix_keep_the_live_prices_at_their_pace() -> None:
    minutes = [({VIDEO: n, PICTURE: 10 * n}, 60.0) for n in (4, 9, 6, 12, 7, 5) * 5]
    found = time_left.fitted_elapsed(minutes, PRICES, held=3)
    assert found is not None
    work = sum(n * PRICES[VIDEO] + 10 * n * PRICES[PICTURE] for n in (12, 7, 5))
    for key, price in PRICES.items():
        assert found.elapsed[key] == pytest.approx(price * 180 / work, rel=1e-9)
        assert found.prices[key] == pytest.approx(price, rel=1e-9)


def test_minutes_of_another_mix_price_each_kind_by_what_it_takes() -> None:
    # Three hours of it.
    mix = ((30, 80), (25, 180), (10, 400), (2, 600), (20, 300))
    minutes = [_minute(v, p) for v, p in mix * 36]
    found = time_left.fitted_elapsed(minutes, PRICES, held=2)
    assert found is not None
    assert found.elapsed[VIDEO] == pytest.approx(1.75, rel=0.05)
    assert found.elapsed[PICTURE] == pytest.approx(0.09, rel=0.05)
    # Under half an hour of them is no fit: the live prices stand.
    few = time_left.fitted_elapsed(minutes[: time_left.FIT_FEWEST - 1], PRICES, held=2)
    assert few is not None
    assert few.prices == PRICES


def test_two_odd_minutes_over_and_over_do_not_overturn_the_live_prices() -> None:
    minutes = [({VIDEO: 30, PICTURE: 200}, 60.0), ({VIDEO: 10, PICTURE: 210}, 60.0)] * 15
    found = time_left.fitted_elapsed(minutes, PRICES, held=2)
    assert found is not None
    # Alone they would say a video takes half a picture's time.
    assert found.elapsed[VIDEO] > 10 * found.elapsed[PICTURE]


def _widths(said: list[series.Said]) -> list[float]:
    """How wide each time's words were, the high end over the low (one under a minute as one)."""
    windows = [
        time_left.window_of(one.quick, one.slow)
        for one in said
        if one.quick is not None and one.slow is not None
    ]
    return [high / max(low, 60) for low, high in windows]


def _words(said: list[series.Said], day: series.Day) -> tuple[float, float]:
    """The share of minutes whose words held the real end, in percent, and their median width."""
    end = max(end for _at, end, _type, _took, ok, _kind in day.jobs if ok)
    held = timed = 0
    for one in said:
        if one.family != "semantic" or one.quick is None or one.slow is None or one.at >= end:
            continue
        low, high = time_left.window_of(one.quick, one.slow)
        held += low - time_left.TOLERANCE <= end - one.at <= high + time_left.TOLERANCE
        timed += 1
    return 100 * held / timed, statistics.median(_widths(said))


@pytest.mark.integration
async def test_a_pass_whose_videos_come_first_is_priced_by_what_each_kind_takes(
    temp_db: Database,
) -> None:
    """11 hours of 10,630 videos and 202,873 pictures on one lane, the videos first: priced at
    the pace the videos set, the pictures were said to take 12 to 96 hours with 4 to 10 left."""
    day = series.load("describe-videos-first.csv.gz")
    right, wide = _words(series.recorded(day), day)
    assert (round(right), round(wide, 1)) == (29, 3.3), "the recording is not what the screen said"
    said = await series.play(day, temp_db)
    right, wide = _words(said, day)
    # Priced at one pace for every kind, 30% of its minutes held the end and the median range
    # was 3.3 times wide; with another pass's first two hours beside it left in the fit, 72%.
    assert right >= 76, right
    assert wide <= 3.0, wide
    widest = sorted(_widths(said))[int(len(said) * 0.9)]
    assert widest <= 4.3, "its width is its kinds' prices' own miss, not the hours' pace"


async def _said_from_a_run_of(
    first: list[series.Job], left: list[series.Job], day: series.Day, database: Database
) -> tuple[int, int]:
    """What a run of `first`, once ended, says a pass over `left` will take: the words' window."""
    kinds = Counter(kind for *_rest, kind in left)
    job_type = first[0][2]
    clock = Clock()
    clock.now = tick = first[0][1]
    with pytest.MonkeyPatch.context() as patched:
        for module in (ledger, ledger_estimates, ledger_run):
            patched.setattr(module, "time", clock)
        await database.initialize_schema()
        families = {job_type: Family.SEMANTIC, "face_scan": Family.IDENTIFY}
        book = ledger.Ledger(database, families_of=families)
        book.started(job_type)
        for _at, end, _type, took, ok, kind in first:
            while tick + 15 <= end:
                clock.now = tick = tick + 15
                due = {one: 1 for since, to, one in day.beside if since <= tick < to}
                await book.settle({job_type: 1, **due}, settings={})
            clock.now = end
            book.finished(job_type, duration_ms=took * 1000, ok=ok, media_type=kind)
        for wait in (1.0, 200.0):
            clock.now += wait
            await book.settle({}, settings={})
        found = await book.estimate(
            Family.SEMANTIC, [job_type], left=len(left), at_once=day.workers, kinds=kinds
        )
    assert found is not None
    return time_left.window_of(found.quick_seconds, found.slow_seconds)


@pytest.mark.integration
@pytest.mark.parametrize("from_the_first", [True, False])
async def test_a_pass_is_priced_before_it_starts_by_what_each_kind_took_of_the_last(
    temp_db: Database, from_the_first: bool
) -> None:
    """The recorded pass cut in two after two hours, one part said from a run of the other. At
    their worker seconds over the workers, the first two hours were said to take under one, and
    the rest 1 to 16."""
    day = series.load("describe-videos-first.csv.gz")
    cut = day.jobs[0][1] + 2 * series.HOUR
    parts = [one for one in day.jobs if one[1] <= cut], [one for one in day.jobs if one[1] > cut]
    first, left = parts if from_the_first else parts[::-1]
    low, high = await _said_from_a_run_of(first, left, day, temp_db)
    took = left[-1][1] - left[0][1]
    assert low - time_left.TOLERANCE <= took <= high + time_left.TOLERANCE, (low, took, high)
    assert high <= 4 * low, (low, high)
