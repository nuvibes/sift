# SPDX-License-Identifier: AGPL-3.0-or-later
"""Time left priced as each family's own work at its own pace, the range, its words and its record."""

from __future__ import annotations

from dataclasses import replace

import pytest

from sift.kernel.jobs import time_left
from sift.kernel.jobs.time_left import ANY_KIND, Import, Said, Steady

PRICES = {
    ("probe", "image"): 2.0,
    ("probe", ANY_KIND): 2.0,
    ("thumbnail", "image"): 1.0,
    ("thumbnail", "video"): 4.0,
    ("thumbnail", ANY_KIND): 2.0,
}


def test_work_is_items_times_their_price_and_a_kind_nobody_counted_takes_its_types() -> None:
    assert time_left.work({("thumbnail", "image"): 10, ("thumbnail", "gif"): 5}, PRICES) == 20.0
    assert time_left.work({("preview", "video"): 1}, PRICES) is None
    assert time_left.work({}, PRICES) == 0.0


def _job(**changed: object) -> Import:
    asked: dict[str, object] = {
        "read": {("probe", "image"): 100},
        "passes": {("thumbnail", "image"): 100, ("thumbnail", "video"): 50},
        "prices": PRICES,
        "workers": 10,
        "read_pace": 2.0,
        **changed,
    }
    return Import(**asked)  # type: ignore[arg-type]


def test_the_priced_part_leaves_out_a_kind_nobody_priced_and_says_so() -> None:
    passes = {("thumbnail", "image"): 100, ("thumbnail", "video"): 50}
    assert time_left.priced_part(passes, PRICES) == (300.0, True)
    assert time_left.priced_part({**passes, ("preview", "video"): 1}, PRICES) == (300.0, False)
    assert time_left.priced_part({**passes, ("preview", "video"): 0}, PRICES) == (300.0, True)


def test_a_pass_goes_at_its_own_pace_and_then_at_its_share_of_the_reads_workers() -> None:
    # 100 worker seconds at a half a second: 200 s alone; the read ends at 100 s with 50 left,
    # which it then does at the half and the 2 the read hands it: 20 s more.
    assert time_left.after_the_read(100.0, 0.5, 100.0, 2.0) == 120.0
    assert time_left.after_the_read(40.0, 0.5, 100.0, 2.0) == 80.0
    assert time_left.after_the_read(100.0, 0.0, 100.0, 2.0) == 150.0
    assert time_left.after_the_read(100.0, 0.0, 100.0, 0.0) is None
    assert time_left.after_the_read(0.0, 0.0, 100.0, 2.0) == 0.0


def test_a_read_with_no_price_or_no_pace_says_nothing() -> None:
    assert time_left.read_seconds(_job(read={("walk", "image"): 1})) is None
    assert time_left.read_seconds(_job(read_pace=None)) is None


def test_a_read_bound_by_its_share_is_its_own_pace() -> None:
    # 200 worker seconds at 2 a second: 100 s; all the work over 10 workers: 50 s.
    assert time_left.read_seconds(_job(pool_bound=False)) == 100.0
    assert time_left.read_seconds(_job(read_pace=20.0, passes={("preview", "video"): 3})) == 10.0


def test_a_read_bound_by_the_pool_is_no_sooner_than_all_the_work_less_what_is_queued() -> None:
    assert time_left.read_seconds(_job(read_pace=20.0, queued={"thumbnail": 30})) == 44.0
    assert time_left.read_seconds(_job(read_pace=20.0)) == 50.0
    assert time_left.read_seconds(_job(read_pace=20.0, workers=0)) == 500.0


def test_a_rate_is_read_over_a_tenth_of_what_it_prices_within_the_minutes_held() -> None:
    assert time_left.rate_over(60.0) == time_left.RATE_OVER
    assert time_left.rate_over(20_000.0) == 2_000.0
    assert time_left.rate_over(360_000.0) == 60.0 * time_left.RATE_MINUTES_HELD
    long = _worked([(60.0, 120.0)] * 30 + [(60.0, 60.0)] * 10)
    newest, hour = long.rate(6000.0), long.rate(6000.0, over=2400.0)
    assert newest is not None and newest.per_second == pytest.approx(1.0)
    assert hour is not None and hour.per_second == pytest.approx(1.75)


def _worked(minutes: list[tuple[float, float]], *, at: float = 6000.0) -> time_left.Throughput:
    """A family's minutes, oldest first, each as (busy seconds, items), the newest ending at `at`."""
    throughput = time_left.Throughput()
    for back, (busy, items) in zip(range(len(minutes) - 1, -1, -1), minutes, strict=True):
        clock = at - 60.0 * back
        for _tick in range(int(busy // 15)):
            throughput.busy(clock, 15.0)
        throughput.done(clock, items, items * 1000)
    return throughput


def test_no_rate_before_two_minutes_of_work_due_and_twenty_items_finished() -> None:
    assert _worked([(60.0, 50.0)]).rate(6000.0) is None
    assert _worked([(60.0, 9.0), (60.0, 9.0)]).rate(6000.0) is None
    found = _worked([(60.0, 12.0), (60.0, 12.0)]).rate(6000.0)
    assert found is not None and found.per_second == pytest.approx(0.2)


def test_no_rate_while_the_newest_minute_runs_twice_as_fast_as_any_before() -> None:
    """A batch's pipeline filling: the newest minute 40 times the first, as a 6-minute import's
    first figure said 3 to 9 hours."""
    assert _worked([(60.0, 1.0), (60.0, 40.0)]).rate(6000.0) is None
    assert _worked([(60.0, 1.0), (60.0, 30.0), (60.0, 50.0)]).rate(6000.0) is not None


def test_the_rate_is_the_newest_ten_busy_minutes() -> None:
    steady = _worked([(60.0, 600.0)] * 5 + [(60.0, 60.0)] * 10).rate(6000.0)
    assert steady is not None
    assert (steady.per_second, steady.seconds) == (1.0, 600.0)
    by_bytes = _worked([(60.0, 60.0)] * 2).rate(6000.0, time_left.BYTES)
    assert by_bytes is not None and by_bytes.per_second == pytest.approx(1000.0)


def test_an_idle_gap_is_not_counted() -> None:
    gap = _worked([(60.0, 60.0), (0.0, 0.0), (60.0, 60.0)]).rate(6000.0)
    assert gap is not None and (gap.per_second, gap.seconds) == (1.0, 120.0)


def test_a_tick_counts_at_most_its_bound_and_old_minutes_age_out() -> None:
    throughput = time_left.Throughput()
    throughput.busy(0.0, 3600.0)
    throughput.done(0.0, 10)
    assert throughput.rate(0.0) is None
    old = _worked([(60.0, 60.0)], at=60.0)
    assert old.rate(60.0 * (time_left.RATE_MINUTES_HELD + 2)) is None
    old.clear()
    assert old.rate(60.0) is None


def test_a_pass_s_own_tasks_after_one_at_a_time_have_a_pace_of_their_own() -> None:
    """A catch-up's single worker says nothing of tasks that run on every one; and one such task
    among ordinary ones changes no pace."""
    throughput = time_left.Throughput()
    for minute in range(5):
        for _tick in range(4):
            throughput.busy(60.0 * minute, 15.0)
        throughput.done(60.0 * minute, 50, tasks=1, one_at_a_time=True)
    assert throughput.rate(240.0) is not None
    throughput.done(290.0, 1, tasks=1)
    assert throughput.rate(290.0) is None
    for minute in range(5, 8):
        for _tick in range(4):
            throughput.busy(60.0 * minute, 15.0)
        throughput.done(60.0 * minute, 600, tasks=600)
        throughput.done(60.0 * minute, 50, tasks=1, one_at_a_time=True)
    found = throughput.rate(420.0)
    assert found is not None and not throughput.one_at_a_time
    assert found.per_second == pytest.approx(650 / 60, rel=0.01)


def test_a_batch_after_an_idle_gap_has_a_pace_of_its_own() -> None:
    throughput = _worked([(60.0, 600.0)] * 3, at=600.0)
    throughput.busy(600.0 + time_left.BATCH_GAP_SECONDS + 1, 15.0)
    assert throughput.rate(600.0 + time_left.BATCH_GAP_SECONDS + 1) is None


def test_the_range_is_the_ratio_either_side() -> None:
    assert time_left.band(130.0) == pytest.approx((100.0, 169.0))


@pytest.mark.parametrize(
    ("quick", "slow", "window"),
    [
        (10, 50, (0, 60)),
        (100, 300, (0, 300)),
        (400, 1000, (300, 1200)),
        (1000, 2000, (900, 2100)),
        (2000, 3500, (1800, 3600)),
        # A low end of five minutes or more is never rounded to nothing.
        (400, 4000, (300, 7200)),
        (200, 4000, (0, 7200)),
        (8000, 20000, (7200, 21600)),
        (90000, 160000, (86400, 162000)),
        (200000, 300000, (172800, 345600)),
    ],
)
def test_the_window_is_rounded_out_as_the_words_are(
    quick: int, slow: int, window: tuple[int, int]
) -> None:
    assert time_left.window_of(quick, slow) == window


def test_a_shown_range_counts_down_and_moves_only_when_the_figure_stayed_off() -> None:
    steady = Steady()
    assert steady.show("scan", 0.0, 100.0, 200.0) == (100.0, 200.0)
    # Within the margin of what is shown by now: the shown range, counted down.
    assert steady.show("scan", 10.0, 95.0, 185.0) == (90.0, 190.0)
    # Off, but not for a minute yet.
    assert steady.show("scan", 20.0, 200.0, 400.0) == (80.0, 180.0)
    assert steady.show("scan", 30.0, 72.0, 170.0) == (70.0, 170.0)
    assert steady.show("scan", 40.0, 200.0, 400.0) == (60.0, 160.0)
    assert steady.show("scan", 100.0, 200.0, 400.0) == (200.0, 400.0)


def test_a_range_counted_down_never_says_less_than_the_figure_s_slow_end() -> None:
    steady = Steady()
    assert steady.show("generate", 0.0, 49.0, 64.0) == (49.0, 64.0)
    # Counted down to 58 the words would be "under a minute" over a figure reaching 65 s.
    quick, slow = steady.show("generate", 6.0, 50.0, 65.0)
    assert (quick, slow) == (50.0, 65.0)
    assert time_left.window_of(quick, slow) == (0, 300)
    # Under a minute only once the slow end with its swing is.
    assert time_left.window_of(*steady.show("generate", 40.0, 30.0, 50.0)) == (0, 60)


def test_a_figure_that_falls_moves_sooner_than_one_that_rises() -> None:
    steady = Steady()
    steady.show("scan", 0.0, 1000.0, 2000.0)
    # Lower, off for half a minute: it moves; higher, off as long: it holds.
    assert steady.show("scan", 10.0, 700.0, 1400.0) == (990.0, 1990.0)
    assert steady.show("scan", 40.0, 700.0, 1400.0) == (700.0, 1400.0)
    assert steady.show("scan", 50.0, 1000.0, 1450.0) == (690.0, 1390.0)
    assert steady.show("scan", 80.0, 1000.0, 1450.0) == (660.0, 1360.0)


def test_a_range_whose_words_no_longer_hold_its_figure_moves_at_once() -> None:
    """Shown at 980 s, then priced at 273 s: "About 10 to 25 minutes" would not hold its own
    figure, so the new range is shown now, not held for the half minute a falling figure waits."""
    steady = Steady()
    steady.show("identify", 0.0, 980 / 1.3, 980 * 1.3)
    assert steady.show("identify", 25.0, 273 / 1.3, 273 * 1.3) == (273 / 1.3, 273 * 1.3)
    assert time_left.holds(273 / 1.3, 273 * 1.3, 273)
    assert not time_left.holds(755.0, 1286.0, 273)


def test_a_range_moves_one_step_a_minute_while_the_work_left_holds() -> None:
    """3 to 9 hours, then a price four times higher on the same files left: it climbs a step at a
    time, a minute apart, never the whole way in one move."""
    steady = Steady()
    hour = 3600.0
    assert steady.show("generate", 0.0, 3 * hour, 9 * hour, 15_000) == (3 * hour, 9 * hour)
    assert steady.show("generate", 30.0, 12 * hour, 24 * hour, 14_990) == (
        3 * hour - 30,
        9 * hour - 30,
    )
    step = time_left.MOVE_MOST
    first = steady.show("generate", 61.0, 12 * hour, 24 * hour, 14_980)
    assert first == ((3 * hour - 61) * step, (9 * hour - 61) * step)
    assert steady.show("generate", 90.0, 12 * hour, 24 * hour, 14_970) == (
        first[0] - 29,
        first[1] - 29,
    )
    second = steady.show("generate", 122.0, 12 * hour, 24 * hour, 14_960)
    assert second == ((first[0] - 61) * step, (first[1] - 61) * step)
    # Within a step of the figure: the figure itself.
    assert steady.show("generate", 183.0, second[0] - 61, second[1] - 61, 14_950) == (
        second[0] - 61,
        second[1] - 61,
    )


def test_a_figure_more_than_a_step_outside_the_shown_range_moves_it_at_once() -> None:
    """Shown 30 to 60 minutes; the files say 12 to 18: the end is outside the words by more than
    a step, so the range moves now, not a step a minute; a figure within a step still waits."""
    steady = Steady()
    steady.show("identify", 0.0, 1800.0, 3600.0, 4000)
    assert steady.show("identify", 70.0, 720.0, 1080.0, 3990) == (720.0, 1080.0)
    steady.show("generate", 0.0, 1800.0, 3600.0, 4000)
    near = steady.show("generate", 30.0, 1500.0, 2600.0, 3990)
    assert near == (1770.0, 3570.0)


def test_a_pass_s_tasks_a_second_are_counted_apart_from_its_products() -> None:
    throughput = time_left.Throughput()
    for minute in range(5):
        for tick in range(4):
            throughput.busy(minute * 60.0 + 15 * tick + 14, 15.0)
        throughput.done(minute * 60.0 + 59, 20.0, 0.0, 0.0, 10.0)
    tasks = throughput.rate(299.0, time_left.TASKS, 600.0)
    items = throughput.rate(299.0, time_left.ITEMS, 600.0)
    assert tasks is not None and items is not None
    assert items.per_second == pytest.approx(2 * tasks.per_second)


def test_a_range_moves_at_once_when_the_work_left_itself_changed() -> None:
    steady = Steady()
    hour = 3600.0
    steady.show("generate", 0.0, 3 * hour, 9 * hour, 15_000)
    assert steady.show("generate", 5.0, 12 * hour, 24 * hour, 40_000) == (12 * hour, 24 * hour)
    # Nothing told of the work left: the rule of the words alone.
    steady.forget("generate")
    steady.show("generate", 0.0, 3 * hour, 9 * hour)
    assert steady.show("generate", 5.0, 12 * hour, 24 * hour) == (12 * hour, 24 * hour)


def test_a_step_never_shrinks_a_short_range_below_a_minute() -> None:
    assert time_left._step(10.0, 500.0) == time_left.UNDER_A_MINUTE * time_left.MOVE_MOST
    assert time_left._step(600.0, 100.0) == 600.0 / time_left.MOVE_MOST
    assert time_left._step(600.0, 700.0) == 700.0


def test_the_wait_for_a_rate_counts_down_never_rises_and_ends_in_one() -> None:
    throughput = time_left.Throughput()
    assert throughput.ready_in(0.0) is None, "nothing finished: nothing to say how long"
    throughput.busy(30.0, 15.0)
    throughput.busy(45.0, 15.0)
    throughput.done(45.0, 5)
    # 30 busy seconds and 5 items: 90 more seconds for the two minutes, at 6 a minute 30 for 20.
    assert throughput.ready_in(45.0) == pytest.approx(90.0)
    throughput.busy(60.0, 15.0)
    # Nothing finished in that quarter minute: a slower pace says longer, and is not believed.
    assert throughput.ready_in(60.0) == pytest.approx(75.0)
    for at in range(75, 135, 15):
        throughput.busy(float(at), 15.0)
    assert throughput.rate(120.0) is None
    assert throughput.ready_in(120.0) == pytest.approx(15.0)
    throughput.busy(135.0, 15.0)
    # Five items, not twenty, when the wait it said runs out: quoted all the same.
    assert throughput.rate(135.0) is not None
    assert throughput.ready_in(135.0) == 0.0
    throughput.clear()
    assert throughput.ready_in(135.0) is None


def test_a_read_from_a_share_is_priced_between_its_files_and_its_bytes() -> None:
    job = Import(
        read={("probe", "image"): 1000.0},
        passes={},
        prices={("probe", "image"): 1.0},
        workers=4,
        read_pace=1.0,
        pool_bound=False,
        read_bytes=1e9,
        bytes_pace=10e6,
        files_pace=2.5,
    )
    # 400 s by its files, 100 s by its bytes.
    assert time_left.read_seconds(job) == pytest.approx(200.0)
    assert time_left.read_seconds(replace(job, pool_bound=True)) == 1000.0
    assert time_left.read_seconds(replace(job, read_bytes=None)) == 1000.0


def test_what_is_left_at_the_reads_end_costs_what_it_does_with_no_read_beside_it() -> None:
    # 1,000 worker seconds at 1 a second beside a 400 s read, 600 left, then at 1 + 2.
    assert time_left.after_the_read(1000.0, 1.0, 400.0, 2.0) == pytest.approx(600.0)
    # The same items cost a fifth as much with no read beside them.
    assert time_left.after_the_read(1000.0, 1.0, 400.0, 2.0, 200.0) == pytest.approx(440.0)
    assert time_left.after_the_read(300.0, 1.0, 400.0, 2.0, 60.0) == pytest.approx(300.0)


def test_a_shown_range_that_ran_out_moves_immediately_and_a_forgotten_one_starts_again() -> None:
    steady = Steady()
    steady.show("scan", 0.0, 10.0, 20.0)
    assert steady.show("scan", 30.0, 50.0, 90.0) == (50.0, 90.0)
    steady.forget("scan")
    assert steady.show("scan", 31.0, 500.0, 900.0) == (500.0, 900.0)


def test_a_run_is_scored_in_its_words_with_a_minute_either_side_and_by_third() -> None:
    said = [
        Said(at=0, low=300, high=600, left=9),  # ends at 900: 300 s late, wrong
        Said(at=300, low=300, high=600, left=6),  # 600 left: right
        Said(at=600, low=0, high=240, left=3),  # 300 left: right within the minute
        Said(at=700, low=None, high=None, left=2, stalled=True),
        Said(at=800, low=None, high=None, left=1),
    ]
    assert time_left.score(said, 900) == {
        "minutes": 3,
        "right": 67,
        "thirds": [0, 100, 100],
        "stalled": 1,
    }
    assert time_left.score([], 900) is None
    stalled = [Said(at=0, low=None, high=None, left=1, stalled=True)]
    assert time_left.score(stalled, 60) == {
        "minutes": 0,
        "right": None,
        "thirds": [None, None, None],
        "stalled": 1,
    }


def test_one_item_costs_the_mean_of_its_types_prices_over_the_kinds_left() -> None:
    assert time_left.each_item(PRICES, ["thumbnail"], {"image": 0.5, "video": 0.5}) == 2.5
    assert time_left.each_item(PRICES, ["thumbnail", "probe"], {"image": 1.0}) == 1.5
    assert time_left.each_item(PRICES, ["thumbnail", "preview"], {"gif": 1.0}) == 2.0
    assert time_left.each_item(PRICES, ["thumbnail"], {}) == 2.0, "no kinds: the type's own"
    assert time_left.each_item(PRICES, ["preview"], {"video": 1.0}) is None


def test_the_measured_window_is_the_work_at_the_runs_rate_or_over_the_workers() -> None:
    assert time_left.measured(1600.0, 2.0, 8) == (615, 1040)
    assert time_left.measured(1600.0, None, 4) == (307, 520)
    assert time_left.measured(1600.0, None, 0) == (1230, 2080)


def test_a_held_range_counts_down_unchanged_until_it_runs_out() -> None:
    steady = Steady()
    assert steady.held("row", 0.0) is None, "nothing shown yet"
    steady.show("row", 100.0, 30.0, 60.0)
    assert steady.held("row", 140.0) == (0.0, 20.0)
    assert steady.held("row", 160.0) is None, "ran out"


def test_true_bounds_stay_in_words_that_still_hold_them_and_move_at_once_when_not() -> None:
    steady = Steady()
    assert steady.contain("generate", 0.0, 400.0, 1400.0) == (400.0, 1400.0)
    # Bounds inside "5 to 25 minutes" whose own words are the same: the words stay.
    assert steady.contain("generate", 120.0, 500.0, 1450.0) == (400.0, 1400.0)
    # Held from the last ask: a figure dropping out next counts down from there.
    assert steady.held("generate", 130.0) == (390.0, 1390.0)
    # A slow end past 25 minutes: the words move now.
    assert steady.contain("generate", 180.0, 600.0, 1700.0) == (600.0, 1700.0)
    assert steady.held("generate", 180.0) == (600.0, 1700.0)


def test_true_bounds_whose_words_are_narrower_inside_the_shown_ones_are_said() -> None:
    steady = Steady()
    assert steady.contain("generate", 0.0, 400.0, 1400.0) == (400.0, 1400.0)
    # "10 to 20 minutes" sits inside "5 to 25 minutes": still true, and closer.
    assert steady.contain("generate", 120.0, 600.0, 1100.0) == (600.0, 1100.0)
    # Narrower words that reach past the shown ones on one side are no narrowing: they move as
    # bounds outside the words always have.
    assert steady.contain("generate", 180.0, 450.0, 1100.0) == (450.0, 1100.0)


def test_the_worker_seconds_over_the_newest_minutes_are_read_without_opening_one() -> None:
    throughput = time_left.Throughput()
    assert throughput.worked_over(600.0, 600.0) == (0.0, 0.0)
    throughput.done(30.0, 1.0, 0.0, 12.0)
    throughput.done(400.0, 1.0, 0.0, 8.0)
    assert throughput.worked_over(420.0, 600.0) == (20.0, 420.0)
    assert throughput.worked_over(900.0, 600.0) == (8.0, 540.0)
    assert len(throughput._minutes) == 2


def test_the_newest_minute_is_read_whole_on_the_turn_of_a_minute() -> None:
    """At the turn of a minute nothing has finished in the new one: the minute before is still
    the newest evidence, or a pool busy all along reads as idle for one poll."""
    throughput = time_left.Throughput()
    throughput.done(70.0, 1.0, 0.0, 60.0)
    assert throughput.worked_over(120.0, 60.0) == (60.0, 60.0)
    assert throughput.worked_over(130.0, 60.0) == (60.0, 70.0)


def test_a_figure_s_miss_is_how_far_the_last_hour_s_figures_put_the_end_from_it() -> None:
    steady = Steady()
    # Said an hour's work at every minute of half an hour: the end moved back as fast as the clock.
    for minute in range(30):
        found = steady.missed("identify", 60.0 * minute, 3600.0, 100)
        assert (found == 1.0) is (minute < 10), "a figure under ten minutes old says nothing"
    # By this one the end is where the first put it: the later ones missed by up to the half hour.
    end = steady.missed("identify", 1800.0, 1800.0, 100)
    assert 1.0 < end < (1800.0 + 1200.0 + 3600.0) / 3600.0
    # Every figure twice what it comes to, and then every one half of it: as far off either way.
    for name, was in (("over", 7200.0), ("under", 1800.0)):
        steady.missed(name, 0.0, was, 100)
        assert steady.missed(name, 1200.0, 2400.0, 90) == pytest.approx(2.0)


def test_a_figure_an_hour_old_or_made_of_less_work_is_no_miss() -> None:
    steady = Steady()
    steady.missed("scan", 0.0, 1200.0, 100)
    assert steady.missed("scan", 1200.0, 3600.0, 100) == pytest.approx(4.0)
    assert steady.missed("scan", 1200.0, 3600.0, 101) == 1.0, "files arrived since"
    assert steady.missed("scan", time_left.MISSED_OVER + 1201.0, 60.0, 90) == 1.0
    steady.missed("generate", 0.0, 1200.0, 100)
    steady.forget("generate")
    assert steady.missed("generate", 1200.0, 3600.0, 100) == 1.0


FILE = time_left.task_of("generate_file", ["sprites", "previews"])
LIGHT = time_left.task_of("generate_file", ["thumbnails"])


def test_a_few_tasks_nobody_priced_take_the_dearest_and_more_leave_no_price() -> None:
    prices = {FILE: 4.0, LIGHT: 1.0}
    other = time_left.task_of("generate_file")
    assert time_left.each_task({FILE: 1, LIGHT: 3}, prices, 1) == 1.75
    assert time_left.each_task({LIGHT: 98, other: 2}, prices, 1) == 1.0
    assert time_left.each_task({LIGHT: 98, FILE: 2, other: 2}, prices, 1) == pytest.approx(
        114 / 102
    )
    assert time_left.each_task({LIGHT: 90, other: 10}, prices, 1) is None
    assert time_left.each_task({LIGHT: 90, other: 10}, prices, 10) == 1.0
    assert time_left.each_task({other: 1}, prices, 8) is None
    assert time_left.each_task({}, prices, 8) is None


def _pace(seconds: float, tasks: int, start: float = 0.0, workers: int = 4) -> time_left.TaskPace:
    pace = time_left.TaskPace()
    for n in range(tasks):
        pace.done(FILE, start + seconds * (1 + n // workers), seconds)
    return pace


def test_a_press_is_priced_by_its_own_tasks_once_a_round_of_them_has_ended() -> None:
    pace = _pace(2.0, 200)
    before = pace.seconds({FILE: 100}, 100, 4, since=1000.0)
    assert before is not None and before[0] == pytest.approx(50.0)
    for n in range(40):
        pace.done(FILE, 1010.0 + 10 * (n // 4), 10.0)
    own = pace.seconds({FILE: 100}, 100, 4, since=1000.0)
    assert own is not None and own[1] == 40
    assert own[0] == pytest.approx(250.0)
    # What it holds of another task is not this one's cost.
    assert pace.seconds({LIGHT: 100}, 100, 4, since=1000.0) is None
    assert time_left.TaskPace().seconds({FILE: 100}, 100, 4, since=0.0) is None


def test_a_type_made_another_way_forgets_its_own_tasks_only() -> None:
    pace = _pace(2.0, 40)
    other = time_left.task_of("preview")
    for n in range(40):
        pace.done(other, 1.0 + n // 4, 1.0)
    pace.forget("generate_file")
    assert pace.seconds({FILE: 9}, 9, 4, since=0.0) is None
    assert pace.seconds({other: 9}, 9, 4, since=0.0) is not None
    pace.forget()
    assert pace.seconds({other: 9}, 9, 4, since=0.0) is None


def test_how_many_went_at_once_leaves_a_pause_out() -> None:
    steady = [(float(1 + n // 4), 1.0) for n in range(80)]
    assert time_left.at_work(steady, 8) == pytest.approx(4.0)
    paused = steady + [(ended + 500.0, seconds) for ended, seconds in steady]
    assert time_left.at_work(paused, 8) == pytest.approx(4.0)
    assert time_left.at_work(steady, 2) == 2.0, "never more than there are workers"
    # Staggered, and too few to have a middle: the ones still going are allowed for.
    early = [(10.0 + n * 0.5, 10.0) for n in range(8)]
    assert time_left.at_work(early, 32) == pytest.approx(80 / 8.5)
    assert time_left.at_work([(1.0, 0.0)] * 3, 6) == 6.0


def test_a_model_only_some_items_ran_says_nothing_of_how_they_were_made() -> None:
    finder, reader = "words.finder@cpux1", "words.reader@cpux1"
    assert not time_left.made_another_way({finder}, {finder, reader})
    assert not time_left.made_another_way({finder, reader}, {finder})
    assert not time_left.made_another_way((), {finder})
    assert time_left.made_another_way({finder, reader}, {"words.reader@nvidiax8"})
    assert time_left.made_so_far({finder, reader}, {"words.reader@nvidiax8"}) == {
        finder,
        "words.reader@nvidiax8",
    }


def test_the_few_with_no_price_are_a_share_of_all_the_press_has_had() -> None:
    prices = {FILE: 4.0}
    assert time_left.each_task({FILE: 390, LIGHT: 10}, prices, 8) is None
    assert time_left.each_task({FILE: 390, LIGHT: 10}, prices, 8, 1_000) == 4.0
    # A kind the press has finished still prices the rest; more than a few never are.
    assert time_left.each_task({LIGHT: 10}, prices, 8, 1_000) == 4.0
    assert time_left.each_task({LIGHT: 30}, prices, 8, 1_000) is None
    assert time_left.each_task({LIGHT: 10}, {}, 8, 1_000) is None


def test_pictures_with_no_price_are_not_taken_at_what_the_videos_cost() -> None:
    every, video, image = ("scan", time_left.ANY_KIND), ("scan", "video"), ("scan", "image")
    prices = {every: 10.0, video: 10.0}
    left = {video: 5.0, image: 200.0}
    apart = time_left.pictures_apart(prices, left)
    assert apart == {video: 10.0}
    assert time_left.priced_part(left, apart) == (50.0, False)
    assert time_left.pictures_at_most(left, apart) == 2_000.0
    # A few keep the price there is: waiting for one of their own would wait for their end. So
    # does another kind of file, which nothing bounds.
    few = time_left.pictures_apart(prices, {video: 500.0, image: 4.0})
    assert few == {video: 10.0, image: 10.0}
    assert time_left.pictures_at_most({video: 500.0, image: 4.0}, few) is None
    gifs = {**left, ("scan", "gif"): 9.0}
    assert time_left.pictures_apart(prices, gifs) == {video: 10.0, ("scan", "gif"): 10.0}
    # Videos after pictures: nothing says what one costs, and they stay as they were.
    pictures = {every: 1.0, image: 1.0}
    assert time_left.pictures_apart(pictures, left) == pictures
    # Nor does anything say what a type nothing has finished costs.
    assert time_left.pictures_at_most({**left, ("other", "image"): 9.0}, apart) is None


def test_a_press_first_read_late_counts_the_tasks_still_timed_before_it() -> None:
    pace, press = time_left.TaskPace(), 1_700_000_000.0
    for at in range(50):
        pace.done(FILE, 100.0 + at, 4.0)
    assert pace._ended_since(["generate_file"], press, 120.0) == 30
    pace.done(FILE, 151.0, 4.0)
    assert pace._ended_since(["generate_file"], press, 120.0) == 31


def test_past_the_presses_kept_the_one_read_first_is_counted_afresh() -> None:
    pace, of = time_left.TaskPace(), ["generate_file"]
    for at in range(20):
        pace.done(FILE, 100.0 + at, 4.0)
    presses = [float(at) for at in range(time_left.PRESSES_COUNTED + 1)]
    assert [pace._ended_since(of, press, 0.0) for press in presses] == [20] * len(presses)
    for at in range(5):
        pace.done(FILE, 200.0 + at, 4.0)
    # What was counted when a kept press was first read still counts, however late it is asked.
    assert [pace._ended_since(of, press, 1000.0) for press in presses[1:]] == [25] * (
        len(presses) - 1
    )
    assert pace._ended_since(of, presses[0], 1000.0) == 0


VIDEO, PICTURE, PREVIEW = ("thumbnail", "video"), ("thumbnail", "image"), ("preview", "image")


def test_a_kind_the_minutes_would_price_below_nothing_keeps_its_live_price() -> None:
    """Minutes with more of both kinds that took half as long: fitted alone, a video would give
    time back."""
    prices = {VIDEO: 1.0, PICTURE: 0.05}
    minutes = [({VIDEO: 2, PICTURE: 600}, 60.0), ({VIDEO: 40, PICTURE: 1200}, 30.0)] * 90
    found = time_left.fitted_elapsed(minutes, prices)
    assert found is not None
    assert found.prices == pytest.approx(prices)
    # The newest ten minutes: 660 worker seconds at the live prices, in 450 seconds.
    assert found.elapsed == pytest.approx({VIDEO: 450 / 660, PICTURE: 0.05 * 450 / 660})


def test_a_type_the_newest_minutes_had_none_of_is_priced_by_the_ones_that_did() -> None:
    prices = {PICTURE: 0.05, PREVIEW: 0.5}
    mix = ((600, 300), (900, 150), (300, 450))
    early = [({PICTURE: p, PREVIEW: v}, p * 0.05 + v * 0.1) for p, v in mix * 50]
    late = [({PICTURE: 1200}, 60.0)] * time_left.FIT_HELD
    found = time_left.fitted_elapsed([*early, *late], prices)
    assert found is not None
    assert found.elapsed[PICTURE] == pytest.approx(0.05)
    assert found.elapsed[PREVIEW] == pytest.approx(0.1, rel=0.05), "a fifth of its live price"


@pytest.mark.parametrize("nearly_nothing", [0.001, 1e-9])
def test_an_item_that_took_next_to_nothing_leaves_the_other_prices_fitted(
    nearly_nothing: float,
) -> None:
    """One such item in the newest minutes, beside a video that costs thousands of times more."""
    prices = {VIDEO: 14.0, PICTURE: 0.9, PREVIEW: nearly_nothing}
    mix = ((30, 80), (25, 180), (10, 400), (2, 600), (20, 300))
    minutes = [({VIDEO: v, PICTURE: p, PREVIEW: 0}, v * 1.75 + p * 0.09) for v, p in mix * 36]
    fitted = time_left.fitted_elapsed(minutes, prices)
    assert fitted is not None and fitted.prices[VIDEO] > 15.0
    minutes[-2][0][PREVIEW] = 1
    found = time_left.fitted_elapsed(minutes, prices)
    assert found is not None
    assert found.prices == pytest.approx(fitted.prices, rel=0.001)


def test_pictures_with_no_price_over_every_kind_leave_the_prices_as_they_are() -> None:
    prices = {("describe", "video"): 2.0}
    left = {("describe", "video"): 1.0, ("describe", "image"): 5.0}
    assert time_left.pictures_apart(prices, left) == prices


def test_the_kinds_finished_are_counted_over_the_minutes_the_rate_is_read_over() -> None:
    done = time_left.Throughput()
    done.done(0.0, items=2, tasks=2, kind="video", frames=60)
    done.busy(60.0, 1.0)
    done.done(60.0, items=1, tasks=1, kind="image")
    assert done.kinds(60.0, 600.0) == {"image": 1.0, "video": 2.0}
    assert done.kinds(60.0, 600.0, frames=True) == {"image": 1.0, "video": 60.0}
    assert done.kinds(60.0, 0.5) == {"image": 1.0}, "the newest minute alone fills the time asked"
