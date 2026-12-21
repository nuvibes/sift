# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pass's kinds priced by what each takes of its time: fitted to its run's own minutes, so a kind
that keeps fewer workers busy is not priced at the pace another kind set."""

from __future__ import annotations

import statistics

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import time_left
from sift.slices.media_jobs.tests import series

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


def _words(said: list[series.Said], day: series.Day) -> tuple[float, float]:
    """The share of minutes whose words held the real end, in percent, and their median width."""
    end = max(end for _at, end, _type, _took, ok, _kind in day.jobs if ok)
    held, widths = 0, []
    for one in said:
        if one.family != "semantic" or one.quick is None or one.slow is None or one.at >= end:
            continue
        low, high = time_left.window_of(one.quick, one.slow)
        held += low - time_left.TOLERANCE <= end - one.at <= high + time_left.TOLERANCE
        widths.append(high / max(low, 60))
    return 100 * held / len(widths), statistics.median(widths)


@pytest.mark.integration
async def test_a_pass_whose_videos_come_first_is_priced_by_what_each_kind_takes(
    temp_db: Database,
) -> None:
    """11 hours of 10,630 videos and 202,873 pictures on one lane, the videos first: priced at
    the pace the videos set, the pictures were said to take 12 to 96 hours with 4 to 10 left."""
    day = series.load("describe-videos-first.csv.gz")
    right, wide = _words(series.recorded(day), day)
    assert (round(right), round(wide, 1)) == (29, 3.3), "the recording is not what the screen said"
    right, wide = _words(await series.play(day, temp_db), day)
    # Priced at one pace for every kind, 30% of its minutes held the end and the median range
    # was 3.3 times wide.
    assert right >= 70, right
    assert wide <= 3.1, wide
