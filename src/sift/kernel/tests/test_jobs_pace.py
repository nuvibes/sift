# SPDX-License-Identifier: AGPL-3.0-or-later
"""The division by measured pace, at the shapes one busy hour of a large import measured."""

from __future__ import annotations

import random
from collections.abc import Mapping
from itertools import pairwise
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import budget
from sift.kernel.budget import MODEL, STORAGE, WRITER, Pace, Placed
from sift.kernel.jobs import pace
from sift.kernel.jobs.rollup import KindSoFar, SoFar
from sift.testing.logs import uncached_log

pytestmark = pytest.mark.unit

WORKERS = 18
MANY = 1000
IDENTIFY, SCAN, THUMBNAIL, PROBE = "identify_file", "scan", "thumbnail", "probe"
BESIDE, SPRITE = "semantic_describe_beside", "sprite"

#: The hour, by kind: the jobs finished, the seconds its jobs took in all, and those they waited
#: for the writer, a storage's lane and a preparation process.
HOUR = {
    IDENTIFY: (509, 2914, 790, 270, 0),
    BESIDE: (9600, 7182, 2585, 0, 0),
    THUMBNAIL: (1298, 2458, 1390, 2, 0),
    "fingerprint_file": (1248, 3830, 962, 44, 0),
    PROBE: (1179, 1729, 1027, 6, 0),
    SCAN: (1034, 5054, 1876, 1607, 0),
    SPRITE: (429, 4743, 507, 314, 0),
    "preview": (428, 1714, 313, 0, 0),
}
SHARES = {**dict.fromkeys(HOUR, 9), SCAN: 4}
ORDINARY = {kind: MANY for kind in HOUR if kind != BESIDE}


def _minute(at: int, hour: Mapping[str, tuple[int, ...]] = HOUR, *, peak: int = 18) -> SoFar:
    """A sixtieth of the hour, as the minute stands when it ends."""
    return SoFar(
        began=at * 60.0,
        seconds=60.0,
        kinds={
            kind: KindSoFar(
                finished=round(finished / 60),
                wall_ms=wall * 1000 // 60,
                peak_running=peak,
                writer_wait_ms=writer * 1000 // 60,
                storage_wait_ms=storage * 1000 // 60,
                step_wait_ms=step * 1000 // 60,
                model_wait_ms=0,
            )
            for kind, (finished, wall, writer, storage, step) in hour.items()
        },
    )


def _settled(hour: Mapping[str, tuple[int, ...]] = HOUR, *, reads: int = 400) -> dict[str, Pace]:
    """The figures in use once they have followed `hour` for long enough."""
    paces = pace.Paces()
    for at in range(4):
        paces.heard(_minute(at, hour), WORKERS)
    used: dict[str, Pace] = {}
    for _ in range(reads):
        used = paces.heard(_minute(4, hour), WORKERS)
    return used


def _divided(paces: Mapping[str, Pace], **asked: Any) -> dict[str, Placed]:
    return budget.divide(
        **{
            "workers": WORKERS,
            "entitlements": SHARES,
            "busy": ORDINARY,
            "background": {BESIDE: MANY},
            "waited_on": {THUMBNAIL},
            "paces": paces,
            **asked,
        }
    )


def test_at_the_measured_hour_the_storage_bound_scan_gives_way_to_the_rest() -> None:
    before, after = _divided({}), _divided(_settled())

    assert after[SCAN].reason == STORAGE
    assert after[SCAN].places <= before[SCAN].places
    assert after[BESIDE].taken == 1
    # Of the file's kinds the slow ones gain, each held by its own waiting.
    assert after[IDENTIFY].places > 2 and after[SPRITE].places > before[SPRITE].places
    assert sum(one.taken for one in after.values()) == WORKERS
    # With only one other kind waiting, the scan's room goes to it.
    two = {"fingerprint_file": MANY, SCAN: MANY}
    held, freed = _divided({}, busy=two), _divided(_settled(), busy=two)
    assert freed["fingerprint_file"].taken > held["fingerprint_file"].taken
    assert freed[SCAN].taken < held[SCAN].taken


@pytest.mark.parametrize("bound", [THUMBNAIL, SCAN, PROBE])
def test_a_kind_bound_by_a_full_lane_is_given_no_more_workers(bound: str) -> None:
    finished, wall, writer, _, step = HOUR[bound]
    after = _divided(_settled({**HOUR, bound: (finished, wall, writer // 4, wall * 6 // 10, step)}))

    assert after[bound].taken < max(2, _divided({})[bound].taken)
    assert after[bound].reason == STORAGE


def _asked_by(places: int, *, alone: float, each_process: float) -> tuple[int, int]:
    """A kind whose every job needs one of a few preparation processes, `places` running for a
    minute: its jobs' time and their wait, in milliseconds. A place more past what the processes
    serve is only a longer queue."""
    served = alone / each_process
    wait = max(0.0, places / served - 1) * alone
    return places * 60_000, round(places * 60_000 * wait / (alone + wait))


def test_identify_gains_places_until_its_wait_for_the_model_says_stop() -> None:
    """The loop closed: the places given are what runs in the next minute."""
    paces = pace.Paces()
    both = {IDENTIFY: MANY, PROBE: MANY}
    # Few processes serve six jobs together; the other kind only waits for its storage.
    history: list[int] = []
    identify, probe = 2, 16
    for at in range(60):
        wall, step = _asked_by(identify, alone=3.0, each_process=0.5)
        kinds = {
            # A tenth of its time in a storage's lane however many of it run: other kinds' doing.
            IDENTIFY: KindSoFar(20 * identify, wall, identify, 0, wall // 10, step, 0),
            PROBE: KindSoFar(20 * probe, probe * 60_000, probe, 0, probe * 45_000, 0, 0),
        }
        for tick in range(3, 61, 3):
            waits = paces.heard(SoFar(at * 60.0, float(tick), kinds), WORKERS)
            placed = _divided(waits, busy=both, background={})
        identify, probe = placed[IDENTIFY].places, placed[PROBE].places
        history.append(identify)

    assert history[0] == 9, "nothing measured: half each"
    assert max(history) > 9
    # Then its own queue at the processes holds it, and it stays put.
    assert len(set(history[-20:])) == 1 and 9 < history[-1] < 18
    assert placed[IDENTIFY].reason == MODEL


def _beside_one_that_waits_for_nothing(reading: float, *, filed: bool = True) -> list[Placed]:
    """The loop closed: Identify's jobs take three seconds with one model read for `reading` of
    them, in turn, and the other kind's take one. Identify's place at the end of each minute."""
    paces = pace.Paces()
    other = "fingerprint_file"
    both = {IDENTIFY: MANY, other: MANY}
    identify, beside = 9, 9
    history: list[Placed] = []
    for at in range(60):
        took = max(3.0, identify * reading)
        waited = round(identify * 60_000 * (took - 3.0) / took) if filed else 0
        kinds = {
            IDENTIFY: KindSoFar(
                round(identify * 60 / took), identify * 60_000, identify, 0, 0, 0, waited
            ),
            other: KindSoFar(60 * beside, beside * 60_000, beside, 0, 0, 0, 0),
        }
        for tick in range(3, 61, 3):
            used = paces.heard(SoFar(at * 60.0, float(tick), kinds), WORKERS)
            placed = _divided(used, busy=both, background={})
        identify, beside = placed[IDENTIFY].places, placed[other].places
        history.append(placed[IDENTIFY])
    return history


def test_a_kind_that_waits_for_the_model_stops_gaining_places() -> None:
    """Three jobs keep the model busy, so every place past them only waits."""
    seen = _beside_one_that_waits_for_nothing(1.0)
    unseen = _beside_one_that_waits_for_nothing(1.0, filed=False)

    assert {(one.places, one.reason) for one in seen[-40:]} == {(8, MODEL)}
    assert unseen[-1].places == 15, "its waiting read as work, it was sent nearly every worker"


def test_a_kind_with_no_wait_for_the_model_is_divided_as_before() -> None:
    counted = _beside_one_that_waits_for_nothing(0.0)

    assert counted == _beside_one_that_waits_for_nothing(0.0, filed=False)
    assert (counted[-1].places, counted[-1].reason) == (12, budget.PACE)


def test_the_waits_for_a_model_and_for_its_preparation_are_one_reason() -> None:
    kinds = {IDENTIFY: KindSoFar(10, 60_000, 1, 0, 20_000, 15_000, 10_000)}
    measured = pace._measured([SoFar(at * 60.0, 60.0, kinds) for at in range(3)])

    assert measured[IDENTIFY].on == MODEL
    assert measured[IDENTIFY].each == pytest.approx(0.75 / 0.25)


def test_nothing_measured_is_the_shares_until_three_minutes_are_over() -> None:
    paces = pace.Paces()
    for at in range(pace.MEASURED_MINUTES):
        for tick in range(3, 61, 3):
            at_tick = SoFar(at * 60.0, float(tick), _minute(at).kinds)
            assert paces.heard(at_tick, WORKERS) == {}
    assert paces.heard(_minute(pace.MEASURED_MINUTES), WORKERS).keys() == HOUR.keys()


def test_a_kind_seen_in_too_few_minutes_is_left_on_its_share() -> None:
    paces = pace.Paces()
    without = {kind: figures for kind, figures in HOUR.items() if kind != SCAN}
    for at in range(5):
        used = paces.heard(_minute(at, HOUR if at < 2 else without), WORKERS)

    assert SCAN not in used and IDENTIFY in used


def test_figures_older_than_the_window_are_dropped_and_the_kinds_go_back_to_their_share() -> None:
    paces = pace.Paces()
    for at in range(6):
        paces.heard(_minute(at), WORKERS)
    steps = [paces.heard(_minute(at), WORKERS) for at in range(100, 104)]
    assert 0 < steps[-1][SCAN].each < steps[0][SCAN].each or SCAN not in steps[-1]
    for at in range(104, 400):
        paces.heard(SoFar(at * 60.0, 60.0, {}), WORKERS)

    assert paces.heard(SoFar(24_000.0, 1.0, {}), WORKERS) == {}


def _noisy(at: int, rng: random.Random) -> SoFar:
    calm = _minute(at)
    return SoFar(
        calm.began,
        calm.seconds,
        {
            kind: KindSoFar(
                round(one.finished * rng.uniform(0.9, 1.1)),
                round(one.wall_ms * rng.uniform(0.85, 1.15)),
                one.peak_running,
                round(one.writer_wait_ms * rng.uniform(0.7, 1.3)),
                round(one.storage_wait_ms * rng.uniform(0.7, 1.3)),
                one.step_wait_ms,
                one.model_wait_ms,
            )
            for kind, one in calm.kinds.items()
        },
    )


@pytest.mark.parametrize("seed", range(5))
def test_noise_about_a_steady_pace_leaves_the_division_still(seed: int) -> None:
    """Three hours after the first: a rare extreme may move one place, once, never to and fro."""
    rng = random.Random(seed)
    paces = pace.Paces()
    seen: list[dict[str, int]] = []
    for at in range(240):
        noisy = _noisy(at, rng)
        for _ in range(8):
            waits = paces.heard(noisy, WORKERS)
            seen.append({kind: one.places for kind, one in _divided(waits).items()})

    settled = seen[60 * 8 :]
    changes = [
        {kind: after[kind] - before[kind] for kind in after if after[kind] != before[kind]}
        for before, after in pairwise(settled)
        if after != before
    ]
    assert len(changes) <= 1
    assert all(abs(by) == 1 for change in changes for by in change.values())


def test_moving_figures_move_a_kind_by_two_places_a_re_read_at_most() -> None:
    rng = random.Random(7)
    for _ in range(300):
        workers = rng.choice([2, 5, 18, 40])
        shares = {kind: rng.choice([1, 4, 9]) for kind in HOUR}
        rows = {kind: rng.choice([0, 2, MANY]) for kind in HOUR}
        used, wanted = (
            {
                kind: Pace(rng.choice([0.25, 1.0, 4.0]), rng.choice([0.0, 0.05, 0.6, 9.0]), WRITER)
                for kind in HOUR
            }
            for _ in range(2)
        )
        before = budget.divide(workers=workers, entitlements=shares, busy=rows, paces=used)
        for _ in range(12):
            for kind, figure in wanted.items():
                moved = pace._followed(used[kind], figure, workers)
                assert moved is not None
                used[kind] = moved
            after = budget.divide(workers=workers, entitlements=shares, busy=rows, paces=used)
            for kind in HOUR:
                moved_by = abs(after[kind].places - before[kind].places)
                assert moved_by <= pace.PLACES_A_READ, (workers, kind)
            before = after


def test_figures_inside_the_margin_are_left_where_they_are() -> None:
    every = WORKERS + 1
    near = (2.0 * 1.24 - 1) / every
    past = (2.0 * 1.26 - 1) / every
    used = Pace(1.0, 1 / every, STORAGE)

    assert pace._followed(used, Pace(1.0, near, MODEL), WORKERS) == Pace(1.0, used.each, MODEL)
    moved = pace._followed(used, Pace(1.0, past, MODEL), WORKERS)
    assert moved is not None and used.each < moved.each < past


def test_of_the_writer_s_wait_only_a_kind_s_own_part_is_its_own() -> None:
    """Two kinds, one running nine and one running one, each waiting half its time."""
    kinds = {
        SPRITE: KindSoFar(9, 540_000, 9, 270_000, 0, 0, 0),
        PROBE: KindSoFar(1, 60_000, 1, 30_000, 0, 0, 0),
    }
    measured = pace._measured([SoFar(at * 60.0, 60.0, kinds) for at in range(3)])

    # Nine tenths of a half is 0.45 of its time, over the 0.55 it takes alone, over nine running.
    assert measured[SPRITE].each == pytest.approx(0.45 / 0.55 / 9)
    assert measured[PROBE].each == pytest.approx(0.05 / 0.95)
    assert {one.on for one in measured.values()} == {WRITER}


def test_a_kind_s_cost_is_its_own_time_in_a_finished_job_over_the_middle_kind_s() -> None:
    """Waiting is left out, or the kind that waits the most would be sent the most workers. Kinds
    far from the middle count no further than the spread, and one with nothing finished is at it."""
    kinds = {
        PROBE: KindSoFar(10, 60_000, 1, 0, 30_000, 0, 0),
        THUMBNAIL: KindSoFar(10, 60_000, 1, 0, 0, 0, 0),
        SPRITE: KindSoFar(10, 90_000, 2, 0, 0, 0, 0),
        SCAN: KindSoFar(1, 600_000, 10, 0, 0, 0, 0),
        BESIDE: KindSoFar(1000, 60_000, 1, 0, 0, 0, 0),
        IDENTIFY: KindSoFar(0, 60_000, 1, 0, 0, 0, 0),
    }
    measured = pace._measured([SoFar(at * 60.0, 60.0, kinds) for at in range(3)])

    # Half of the read's six seconds is waiting; the thumbnail's six are the middle.
    costs = {kind: round(one.cost, 2) for kind, one in measured.items()}
    assert costs == {PROBE: 0.5, THUMBNAIL: 1, SPRITE: 1.5, SCAN: 4, BESIDE: 0.25, IDENTIFY: 1}


def test_a_long_job_filed_in_the_minute_it_ends_reads_as_the_one_it_was() -> None:
    kinds = {SCAN: KindSoFar(1, 600_000, 1, 0, 300_000, 0, 0)}
    measured = pace._measured([SoFar(at * 60.0, 60.0, kinds) for at in range(3)])

    assert measured[SCAN].each == pytest.approx(1.0) and measured[SCAN].on == STORAGE


def test_a_kind_that_only_waited_keeps_a_finite_figure() -> None:
    kinds = {SCAN: KindSoFar(1, 60_000, 1, 0, 60_000, 0, 0)}
    measured = pace._measured([SoFar(at * 60.0, 60.0, kinds) for at in range(3)])

    assert measured[SCAN].each == pytest.approx(9.0)


def test_the_division_in_force_is_kept_and_said_when_a_kind_s_places_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uncached_log(monkeypatch, pace)
    monkeypatch.setattr(pace, "_in_force", {})
    assert pace.in_force() == {}

    first = _divided({}, background={})
    with capture_logs() as logs:
        pace.put_in_force(first, workers=WORKERS)
        pace.put_in_force(first, workers=WORKERS)
    (line,) = logs
    assert (line["event"], line["workers"]) == ("jobs.division", WORKERS)
    assert line["changed"][SCAN] == {
        "places": first[SCAN].places,
        "was": None,
        "reason": budget.SHARE,
    }
    assert BESIDE not in line["changed"], "a kind with no rows is not said"

    with capture_logs() as logs:
        pace.put_in_force(_divided({}, busy={SCAN: MANY}, background={}), workers=WORKERS)
    assert logs[0]["changed"] == {
        SCAN: {"places": WORKERS, "was": first[SCAN].places, "reason": budget.WORKERS}
    }
    assert pace.in_force()[SCAN].places == WORKERS
