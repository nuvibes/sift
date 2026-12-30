# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many files Sift reads together from a storage, from curves read off real ones: the widest
number that reads no worse than the best, and a limit on a local drive only where wider costs it
its pace."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from sift.slices.performance import choosing, measure_together, rates, selftest
from sift.slices.performance.rates import MachineRates
from sift.slices.performance.router import _storage_view
from sift.slices.performance.selftest import Measurement, StorageCurve, StorageLevel
from sift.slices.performance.selftest_advice import Recommendation
from sift.slices.performance.selftest_figures import KEEPS_PACE, reads_worse
from sift.slices.performance.selftest_reads import BYTES_PER_SEEK
from sift.slices.performance.tests.test_runner import a_store
from sift.slices.performance.tests.test_selftest import Reader


def _read(
    at_once: int, rate: float, low: float | None = None, high: float | None = None
) -> StorageLevel:
    """A level as the benchmark keeps one: every seek a megabyte, the readers sharing the rate."""
    seeks = at_once * 60
    nbytes = seeks * BYTES_PER_SEEK
    seconds = nbytes / 1_000_000 / rate
    return StorageLevel(at_once, seconds, nbytes, seeks, low=low, high=high, rate=rate)


def _curve(
    storage: str, chosen: int, why: str, *levels: StorageLevel, remote: bool = False
) -> StorageCurve:
    sure = why != choosing.TOO_CLOSE
    return StorageCurve(
        storage, storage, remote, levels=levels, chosen=chosen, why=why, sure=sure, rounds=3
    )


NAS = "\\\\nas\\photos\\"
#: Flat: one reader fills it, and at 8 each of them waits past a quarter second a seek.
SHARE = _curve(
    NAS,
    1,
    choosing.SMALLER,
    _read(1, 35, 30, 39),
    _read(2, 31, 30, 32),
    _read(4, 32, 27, 38),
    _read(8, 31),
    _read(16, 31),
    remote=True,
)
NVME = _curve(
    "C:\\",
    16,
    choosing.CLEAR,
    _read(1, 2002),
    _read(2, 3111),
    _read(4, 3776),
    _read(8, 4992, 4749, 5235),
    _read(16, 5259, 5227, 5290),
)
#: Best at 2, worse at 8, and at 16 a spread too wide to tell from the best.
USB = _curve(
    "E:\\",
    2,
    choosing.TOO_CLOSE,
    _read(1, 573, 491, 654),
    _read(2, 780, 714, 847),
    _read(4, 638, 555, 720),
    _read(8, 627, 597, 657),
    _read(16, 688, 620, 755),
)
#: Each reader past two costs every reader a seek.
SPINNING = _curve(
    "H:\\",
    2,
    choosing.CLEAR,
    _read(1, 90, 86, 94),
    _read(2, 120, 114, 126),
    _read(4, 60, 55, 65),
    _read(8, 45, 40, 50),
)
EVERY = Measurement(cores=24, storages=(SHARE, NVME, USB, SPINNING))


@pytest.mark.parametrize(
    ("curve", "used", "limit"),
    [(SHARE, 4, 4), (NVME, 16, None), (USB, 4, None), (SPINNING, 2, 2)],
    ids=["share", "nvme", "usb", "spinning"],
)
def test_each_storage_gets_the_widest_number_that_reads_no_worse(
    curve: StorageCurve, used: int, limit: int | None
) -> None:
    assert curve.used is not None and curve.used.at_once == used
    assert curve.limit == limit


def test_the_share_stops_at_the_seek_bound_and_not_at_its_rate() -> None:
    slow = SHARE.too_slow
    assert slow is not None and slow.at_once == 8 and not reads_worse(slow, SHARE.levels[0])


def test_a_width_past_a_worse_one_is_not_used() -> None:
    """A limit of 16 lets 8 run, and 8 measured worse."""
    best, eight, sixteen = USB.levels[1], USB.levels[3], USB.levels[4]
    assert reads_worse(eight, best) and not reads_worse(sixteen, best)
    assert USB.used is not None and USB.used.at_once == 4


def test_a_spread_too_wide_to_tell_does_not_excuse_half_the_rate() -> None:
    best = _read(2, 100, 95, 105)
    assert reads_worse(_read(4, 50, -200, 300), best)
    assert not reads_worse(_read(4, 80, 60, 100), best)


def test_a_loss_under_the_margin_is_not_worse_however_tight_the_spread() -> None:
    best = _read(2, 100, 99.9, 100.1)
    assert not reads_worse(_read(4, 97, 96.9, 97.1), best)
    assert reads_worse(_read(4, 90, 89.9, 90.1), best)


def test_a_local_drive_is_limited_only_past_the_pace_it_must_keep() -> None:
    def at_four(rate: float) -> StorageCurve:
        return replace(SPINNING, levels=(_read(2, 100, 99, 101), _read(4, rate, rate, rate)))

    assert at_four(100 * KEEPS_PACE + 1).limit is None
    assert at_four(100 * KEEPS_PACE - 1).limit == 2


def test_the_search_s_number_stands_and_is_kept(tmp_path: Path) -> None:
    moved = replace(EVERY, storages=(replace(SHARE, searched=2),))
    text = rates.measurement_to_json(moved)
    assert rates.measurement_from_json(text) == moved
    assert rates.storage_rates(moved)[NAS].at_once == 2
    found = selftest.recommend_share_reads(moved.storages, current={})
    assert found is not None and "this number got more done" in found.reason


def test_the_combined_run_reads_each_storage_at_the_number_used() -> None:
    advice = [Recommendation(selftest.WORKER_COUNT_KEY, "Tasks", 0, 8, "")]
    plan = measure_together.plan_for(advice, card=None, models=(), storages=(SHARE,), current={})
    assert plan is not None and [one.at_once for one in plan.reads] == [4]


async def test_photos_are_measured_at_the_number_used(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = Reader({1: 40.0, 2: 40.0, 4: 40.0, 8: 10.0, 16: 5.0})
    large, small = [Path(f"f{i}") for i in range(20)], [Path(f"p{i}") for i in range(5)]
    monkeypatch.setattr(
        selftest, "walk_sample", lambda roots: selftest.Walked(large, small, 25, 0.5)
    )
    one = selftest.StorageToMeasure(storage="s", label="x", remote=True, roots=())
    curve = await selftest.measure_storage(one, read_level=reader)
    assert curve.chosen == 1 and curve.used is not None and curve.used.at_once == 4
    assert reader.whole == [(4, 5)]


async def test_a_measurement_kept_by_an_earlier_version_gets_the_rule_as_it_loads(
    tmp_path: Path,
) -> None:
    """Rows written with the old numbers and no `searched`: no benchmark runs again."""
    store = await a_store(tmp_path)
    old = {
        curve.storage: rates.StorageRate(curve.chosen or 0, 1.0, 1.0) for curve in EVERY.storages
    }
    await store.save(MachineRates("p", 1, None, None, storages=old, measurement=EVERY))
    row = await store._db.fetch_one("SELECT measurement FROM machine_rates")
    assert row is not None
    kept = json.loads(str(row["measurement"]))
    for curve in kept["storages"]:
        del curve["searched"]
    await store._db.execute("UPDATE machine_rates SET measurement = ?", (json.dumps(kept),))

    loaded = await rates.RatesStore(store._db).load("p")

    assert loaded is not None
    assert loaded.reads_at_once() == {NAS: 4, "C:\\": 16, "E:\\": 4, "H:\\": 2}
    assert loaded.local_limits() == {"H:\\": 2}


def test_a_seek_and_a_whole_read_stay_priced_at_the_best_rate() -> None:
    """At the wider number a seek costs four times as much, and the rate, shared by all, does not."""
    [rate] = rates.storage_rates(replace(EVERY, storages=(SHARE,))).values()
    assert rate.at_once == 4 and rate.megabytes_per_second == 35
    assert rate.seek_seconds == SHARE.levels[0].seconds_per_seek


def test_the_share_s_reason_says_why_it_is_past_the_quickest() -> None:
    found = selftest.recommend_share_reads((SHARE,), current={})
    assert found is not None
    assert "4 files at the same time (1 at the same time 35 MB/s" in found.reason
    assert "at 8 each jump inside a file took 0.27 s" in found.reason
    assert "4 at the same time read no measurably slower than 1" in found.reason
    assert "uses the smaller" not in found.reason
    unsure = replace(SHARE, why=choosing.TOO_CLOSE, sure=False)
    found = selftest.recommend_share_reads((unsure,), current={selftest.SHARE_READS_KEY: 4})
    assert found is not None and "couldn't tell for sure" in found.reason
    assert not found.changes_anything, "4 is the number it uses"


def test_the_screen_is_sent_the_quickest_and_the_limit_apart() -> None:
    sent = [_storage_view(curve, {}) for curve in EVERY.storages]
    assert [one.best_at_once for one in sent] == [1, 16, 2, 2]
    assert [one.reads_at_once for one in sent] == [4, None, None, 2]
