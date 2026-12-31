# SPDX-License-Identifier: AGPL-3.0-or-later
"""Working out what the machine can do, and what that means for the settings.

The unit of work is injected, so these measure something instant and deterministic rather than
really running a video encoder. What is being checked is the shape of the walk between levels and
the reading of the curve, which is where every decision is: whether ffmpeg works is not this
module's question and there is a conformance step in the image for it.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.media import FFmpegError
from sift.slices.performance import (
    rates,
    selftest,
    selftest_advice,
    selftest_photos,
    selftest_reads,
    selftest_time,
    uncached,
)
from sift.slices.performance.budget import Budget
from sift.slices.performance.selftest import (
    Level,
    Measurement,
    StorageCurve,
    StorageToMeasure,
    recommend,
)


def a_level(at_once: int, per_second: float, *, responsive: bool = True) -> Level:
    """A level with a chosen throughput. `finished` is the count and `seconds` makes the rate."""
    return Level(
        at_once=at_once,
        seconds=at_once / per_second,
        finished=at_once,
        worst_lag_seconds=0.0 if responsive else 1.0,
        worst_wait_seconds=0.0,
    )


# --- reading the curve ---------------------------------------------------------------------------


def test_a_machine_that_keeps_scaling_is_recommended_the_widest_level() -> None:
    measurement = Measurement(
        cores=16,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0)),
    )

    assert measurement.best is not None
    assert measurement.best.at_once == 4


def test_scaling_stops_where_more_at_once_stops_finishing_more() -> None:
    """Four at the same time did no more work than two, so two is the answer."""
    measurement = Measurement(
        cores=16,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 2.05), a_level(8, 2.1)),
    )

    assert measurement.best is not None
    assert measurement.best.at_once == 2


def test_the_answer_is_the_smallest_level_within_five_percent_of_the_best() -> None:
    """The whole curve decides, not one step against the next: a flat step before a real climb
    does not stop the walk, and a level within the margin of the best is as good as the best."""
    climbs_late = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 1.02), a_level(4, 4.0)))
    near = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 1.9), a_level(4, 1.98)))

    assert climbs_late.best is not None and climbs_late.best.at_once == 4
    assert near.best is not None and near.best.at_once == 2


def test_a_level_that_made_the_app_unresponsive_is_never_the_answer() -> None:
    """It finished the most work and it is still wrong: what was measured is a machine that stopped
    answering, and nobody wants a library indexed at the cost of not being able to use it."""
    measurement = Measurement(
        cores=16,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 9.0, responsive=False)),
    )

    assert measurement.best is not None
    assert measurement.best.at_once == 2


def test_a_measurement_that_failed_has_no_best_level() -> None:
    assert Measurement(cores=8, failed="the video encoder could not be run").best is None


# --- what it recommends ---------------------------------------------------------------------------


def test_a_failed_measurement_recommends_nothing() -> None:
    """Half an answer from a test that did not run is worse than no answer, because it looks like
    one, and the two call for opposite things from whoever reads it."""
    failed = Measurement(cores=8, failed="the video encoder could not be run")

    assert recommend(failed, current={}) == []


def test_the_preview_cap_is_the_measured_level_itself() -> None:
    """Encoding is what was measured, and building previews is the encoding. No derivation between
    the number that was watched and the number that is suggested."""
    measurement = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0)))

    suggested = {one.key: one.suggested for one in recommend(measurement, current={})}

    assert suggested[selftest.GENERATION_LIMIT_KEY] == 4


def test_the_job_count_is_above_the_preview_cap_and_never_above_the_cores() -> None:
    """A job is not always encoding, so more jobs than encodes is right. More jobs than cores is
    not: past that they only take turns, and the disk is the thing that suffers."""
    measurement = Measurement(cores=6, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0)))

    suggested = {one.key: one.suggested for one in recommend(measurement, current={})}

    assert suggested[selftest.GENERATION_LIMIT_KEY] < suggested[selftest.WORKER_COUNT_KEY]
    assert suggested[selftest.WORKER_COUNT_KEY] <= 6


def test_the_preview_cap_is_never_above_the_job_count_it_is_recommended_beside() -> None:
    """The preview cap is never recommended above the job count.

    Building a preview is a job and the cap is a per-type limit inside the worker pool, so a cap
    above the worker count can never bind. A machine that keeps improving to the top of the ladder
    measures a level equal to its thread count while the job count keeps one thread back.
    """
    # Sixteen threads, still improving at sixteen at the same time: the shape of a run on an eight-core
    # machine with two threads a core.
    measurement = Measurement(
        cores=16,
        levels=(
            a_level(1, 1.0),
            a_level(2, 2.0),
            a_level(4, 4.0),
            a_level(8, 8.0),
            a_level(16, 16.0),
        ),
    )

    suggested = {one.key: one.suggested for one in recommend(measurement, current={})}

    assert suggested[selftest.WORKER_COUNT_KEY] == 15
    assert suggested[selftest.GENERATION_LIMIT_KEY] <= suggested[selftest.WORKER_COUNT_KEY]


def test_a_run_that_reached_the_top_of_the_ladder_says_so_rather_than_claiming_a_peak() -> None:
    """The words have to follow the difference between a peak and a floor.

    The ladder stops at one encode per thread, so a machine that keeps improving all the way up
    finishes with the widest rung it was ever offered and nothing above it was ever run. Saying
    "more than that finished no more work" there would be a claim about levels never measured.
    """
    ceiling = Measurement(
        cores=8,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0), a_level(8, 8.0)),
    )
    # Four at the same time did no more work than two, so the curve turned BEFORE the last rung run, which
    # is a peak that was measured rather than a ladder that ran out.
    turned = Measurement(
        cores=16,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 2.1)),
    )

    assert ceiling.at_ceiling is True
    assert turned.at_ceiling is False

    words = " ".join(one.reason for one in recommend(ceiling, current={}))
    assert "the most the test tries" in words
    assert "finished no more work" not in words

    words = " ".join(one.reason for one in recommend(turned, current={}))
    assert "finished no more work" in words


def _tasks_reason(measurement: Measurement) -> str:
    found = recommend(measurement, current={})
    return next(one.reason for one in found if one.key == selftest.WORKER_COUNT_KEY)


def test_the_reason_says_the_ladder_stopped_because_more_finished_no_more_work() -> None:
    reason = _tasks_reason(
        Measurement(cores=24, levels=(a_level(1, 0.2), a_level(2, 0.345), a_level(4, 0.35)))
    )

    assert reason.startswith(
        "Measured: the computer running Sift encoded 2 clips at the same time without falling behind, and "
        "running more than that finished no more work, within 5%."
    )
    assert "fell behind" not in reason


def test_the_reason_says_the_ladder_stopped_because_sift_fell_behind_not_for_no_more_work() -> None:
    stalled = replace(a_level(4, 0.45), fell_behind=1)
    reason = _tasks_reason(
        Measurement(cores=24, levels=(a_level(1, 0.2), a_level(2, 0.345), stalled))
    )

    assert reason.startswith(
        "Measured: the computer running Sift encoded 2 clips at the same time without falling behind. At 4 "
        "clips at the same time it finished 30% more work, but Sift fell behind."
    )
    assert "no more work" not in reason
    assert "chosen" not in reason, "4 is the task count suggested beside it"
    assert "so 4 is the 2 clips measured plus 2 for the tasks that aren't" in reason


@pytest.mark.parametrize(
    ("cores", "at_once", "said"),
    [
        (
            24,
            2,
            "so 4 is the 2 clips measured plus 2 for the tasks that aren't, a judgment "
            "rather than something the test measured.",
        ),
        (
            5,
            2,
            "so 4 is the 2 clips measured plus 2 for the tasks that aren't, a judgment "
            "rather than something the test measured, and no more, because one of the 5 threads "
            "this device reports is kept for everything that isn't a task.",
        ),
        (9, 8, "8 adds nothing for the tasks that aren't encoding, because one of the 9 threads"),
        (8, 8, "7 is lower than that on purpose: one of the 8 threads"),
    ],
)
def test_the_tasks_reason_says_why_the_number_is_what_it_is(
    cores: int, at_once: int, said: str
) -> None:
    levels = tuple(a_level(n, n * 0.2) for n in (1, 2, 4, 8) if n <= at_once)
    stalled = replace(a_level(at_once * 2, at_once * 0.3), fell_behind=1)
    reason = _tasks_reason(Measurement(cores=cores, levels=(*levels, stalled)))

    assert said in reason
    assert "chosen" not in reason


def test_the_reasons_on_screen_never_use_two_hyphens() -> None:
    """Read on the Performance pane, so never two hyphens for a dash: both shapes of run, as
    the sentences are split between a ladder that ran out and a peak under the task count."""
    ceiling = Measurement(
        cores=8,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0), a_level(8, 8.0)),
    )
    turned = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 2.1)))

    for measurement in (ceiling, turned):
        words = " ".join(one.reason for one in recommend(measurement, current={}))
        assert " -- " not in words
        assert "--" not in words


def test_the_numbers_are_called_threads_because_that_is_what_they_are() -> None:
    """`cpu_count` is logical processors, which the Performance screen labels "Threads" above
    these words, so these say threads too. Six threads, so the thread kept back is said."""
    measurement = Measurement(cores=6, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0)))

    words = " ".join(one.reason for one in recommend(measurement, current={}))

    assert "cores" not in words
    assert "threads" in words


def test_the_advice_says_device_and_task_as_the_screen_around_it_does() -> None:
    """The Performance screen says "this device" and "Tasks at the same time", and these sentences are drawn
    under it, so they use the same words. Both shapes of the curve, and both the margin and the
    preview cap."""
    turned = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 2.1)))
    ceiling = Measurement(
        cores=8, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0), a_level(8, 8.0))
    )
    assert ceiling.at_ceiling is True

    for measurement in (turned, ceiling):
        for one in recommend(measurement, current={}):
            said = f"{one.label} {one.reason}"
            assert "machine" not in said, said
            assert " job" not in said and "Job" not in said, said
            assert " -- " not in said, said


#: Throughput by width, peaking at the top, in the middle, at the first and falling behind at 16.
SHAPES: dict[str, Callable[[int], tuple[float, bool]]] = {
    "keeps scaling": lambda at: (float(at), True),
    "peaks at 4": lambda at: (4.0 - abs(at - 4) / 8, True),
    "flat": lambda _at: (1.0, True),
    "falls behind at 16": lambda at: (float(at), at < 16),
}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_time_left_counts_down_to_the_fixed_end_and_never_climbs() -> None:
    """The time left is the run's own clock to its fixed end: it falls by what passes, whatever
    each stage takes, and a run with no end says nothing."""
    clock = Clock()
    budget = Budget(300.0, {"a": 60, "b": 40, "c": 200}, clock=clock)
    assert selftest_time.seconds_left(budget) == 300.0
    assert selftest_time.seconds_left(Budget()) is None
    said = []
    for name, took in (("a", 100.0), ("b", 5.0), ("c", 150.0)):
        budget.stage(name)
        clock.now += took
        said.append(selftest_time.seconds_left(budget))
    assert said == [200.0, 195.0, 45.0]
    assert selftest_time.stage_lengths(budget, kind="whole") == {
        "whole.a": 100.0,
        "whole.b": 5.0,
        "whole.c": 150.0,
    }
    clock.now += 500
    assert selftest_time.seconds_left(budget) == 0.0, "never below none"


def test_every_recommendation_names_a_setting_that_exists() -> None:
    """The failure this is for is a recommendation nobody can apply: a key that looks right, has a
    label and a reason beside it, and matches nothing on any screen."""
    import sift.slices.faces
    import sift.slices.performance  # noqa: F401
    from sift.kernel.settings_registry import get_registered

    measurement = Measurement(cores=8, levels=(a_level(1, 1.0), a_level(2, 2.0)))

    for one in recommend(measurement, current={}):
        assert get_registered(one.key) is not None, one.key


def test_a_recommendation_says_whether_a_person_set_another_number() -> None:
    """The measured number and Automatic are both quiet; only another number stands beside it."""
    measurement = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0)))
    already = {one.key: one.suggested for one in recommend(measurement, current={})}

    again = recommend(measurement, current=already)

    assert not any(one.differs for one in again)
    assert not any(one.differs for one in recommend(measurement, current={}))
    other = {key: value + 1 for key, value in already.items()}
    assert all(one.differs for one in recommend(measurement, current=other))


# --- taking the measurement ------------------------------------------------------------------------


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


async def skip_decode(*_args: object, **_kwargs: object) -> selftest.Decode | None:
    """A decoder measurement that measures nothing, for the tests about the encode ladder."""
    return None


async def test_a_machine_with_no_working_encoder_says_so_rather_than_looking_slow(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two are opposite conclusions ("leave the settings alone" and "turn everything down")
    and a measurement of zero would be read as the second."""

    async def no_encoder(*args: object, **kwargs: object) -> Path:
        raise FFmpegError("ffmpeg: not found")

    monkeypatch.setattr(selftest, "build_clip", no_encoder)

    measured = await selftest.measure(
        workspace=tmp_path,
        settings=settings,
        cores=8,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
    )

    assert measured.failed is not None
    assert measured.levels == ()


async def test_each_level_is_judged_on_what_it_did_rather_than_on_the_history(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The readings are worst-since-start, so a machine that was already struggling before the test
    began would otherwise have every level blamed for it and every answer be "turn it all down"."""

    async def build(into: Path, _settings: Settings) -> Path:
        return into / "source.mp4"

    async def encode(*_args: object) -> bool:
        return True

    monkeypatch.setattr(selftest, "build_clip", build)

    measured = await selftest.measure(
        workspace=tmp_path,
        settings=settings,
        cores=64,
        worst_lag=lambda: 9.0,  # already terrible, and never getting worse
        worst_wait=lambda: 0.0,
        levels=(1, 2),
        encode=encode,
        repeats=1,
        measure_decoder=skip_decode,
    )

    assert all(level.responsive for level in measured.levels)


def test_the_job_count_is_a_margin_over_what_was_measured_not_a_multiple() -> None:
    """The job count is a margin over the measured level, never a multiple of it: a doubled level
    would be one the test never ran."""
    measurement = Measurement(
        cores=24,
        levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0), a_level(8, 8.0)),
    )

    suggested = {one.key: one.suggested for one in recommend(measurement, current={})}

    assert suggested[selftest.GENERATION_LIMIT_KEY] == 8
    assert suggested[selftest.WORKER_COUNT_KEY] == 12  # 8 measured, plus half of it as margin


def test_the_job_count_always_leaves_a_core_for_everything_that_is_not_a_job() -> None:
    """The same rule the automatic answer already follows. A machine given every core to jobs is one
    whose interface stops answering while it indexes."""
    measurement = Measurement(cores=4, levels=(a_level(1, 1.0), a_level(2, 2.0), a_level(4, 4.0)))

    suggested = {one.key: one.suggested for one in recommend(measurement, current={})}

    assert suggested[selftest.WORKER_COUNT_KEY] <= 3


def test_the_measurement_is_long_enough_to_be_one() -> None:
    """A clip much shorter than this makes a level mostly process start-up and the curve noise.

    Each encode gets two threads rather than the whole machine, so the clip is real work.
    """
    assert selftest.CLIP_SECONDS >= 5


def test_widening_a_level_uses_more_of_the_machine() -> None:
    """The property the whole measurement rests on.

    Uncapped, one encode already fills a large machine and the curve flattens immediately, into a
    recommendation far below what the machine can do. Capped at cores-over-level, every level
    uses the whole machine, so throughput is near flat by construction and it would recommend 1.
    Only a fixed share per encode makes "how many at the same time" the thing that varies.
    """
    assert selftest.cores_in_use(1) < selftest.cores_in_use(4) < selftest.cores_in_use(16)


def test_the_walk_stops_once_the_machine_is_thoroughly_oversubscribed() -> None:
    """Past roughly twice the machine the curve has already flattened, and every further level is
    slower for the same answer, on the machines least able to spare the time."""
    assert selftest.cores_in_use(16) > 4 * 2  # a 4-core box would stop well before level 16


# --- the two commands, against the ffmpeg that is really there ----------------------------------
#
# Everything above measures the walk between levels with the unit of work injected, which is the
# right shape for the decisions. These two are the opposite half: the exact argument lists, run for
# real, because an argument ffmpeg rejects is a self-test that reports a machine which cannot encode
# rather than a command that was wrong. Shortened to something that finishes instantly: what is
# being checked is that the commands are accepted and produce a file, not how fast the machine is.


@pytest.mark.integration
async def test_the_clip_every_level_encodes_is_really_built(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(selftest, "CLIP_SECONDS", 1)
    monkeypatch.setattr(selftest, "CLIP_WIDTH", 160)
    monkeypatch.setattr(selftest, "CLIP_HEIGHT", 120)

    clip = await selftest.build_clip(tmp_path, settings)

    assert clip.exists() and clip.stat().st_size > 0


@pytest.mark.integration
async def test_one_unit_of_the_work_really_encodes(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both thread caps go in, which is the part that reads as correct and can silently not be.

    ffmpeg has more than one thread pool: the flag before the input caps decoding and the filter
    graph, and the one in the output position caps the encoder, which is the pool doing the work
    being measured. A build that refused either would report an unresponsive machine.
    """
    monkeypatch.setattr(selftest, "CLIP_SECONDS", 1)
    monkeypatch.setattr(selftest, "CLIP_WIDTH", 160)
    monkeypatch.setattr(selftest, "CLIP_HEIGHT", 120)
    clip = await selftest.build_clip(tmp_path, settings)

    assert await selftest._encode_once(clip, tmp_path, 0, settings, threads=2) is True
    assert (tmp_path / "encoded-0.mp4").stat().st_size > 0

    # And with no cap at all, which is the other side of the branch and the state a levels walk
    # uses when nothing has said how many threads one encode may have.
    assert await selftest._encode_once(clip, tmp_path, 1, settings) is True


@pytest.mark.integration
async def test_an_encode_that_fails_is_an_answer_rather_than_a_crash(
    tmp_path: Path, settings: Settings
) -> None:
    """A level is allowed to contain work that did not finish: that is what the count is for. An
    exception here would abandon the whole measurement over one unit of it."""
    missing = tmp_path / "there-is-no-such-clip.mp4"

    assert await selftest._encode_once(missing, tmp_path, 0, settings) is False


def test_a_level_that_took_no_time_reports_no_throughput() -> None:
    """Dividing by it is the obvious hazard; reporting an infinite rate is the interesting one:
    it would win every comparison and be recommended."""
    assert a_level_of(seconds=0.0, finished=4).throughput == 0.0
    assert a_level_of(seconds=-1.0, finished=4).throughput == 0.0


def a_level_of(*, seconds: float, finished: int) -> Level:
    return Level(
        at_once=1,
        seconds=seconds,
        finished=finished,
        worst_lag_seconds=0.0,
        worst_wait_seconds=0.0,
    )


# --- the storage half ------------------------------------------------------------------------------


def a_storage_level(at_once: int, mb_per_second: float) -> selftest.StorageLevel:
    return selftest.StorageLevel(
        at_once=at_once, seconds=1.0, bytes_read=int(mb_per_second * 1_000_000)
    )


def a_share(*levels: selftest.StorageLevel, remote: bool = True) -> selftest.StorageCurve:
    return selftest.StorageCurve(
        storage="\\\\nas\\photos\\", label="Photos", remote=remote, levels=tuple(levels)
    )


def test_a_level_that_took_no_time_has_no_rate() -> None:
    """A clock that did not move is not an infinite share."""
    assert selftest.StorageLevel(at_once=1, seconds=0.0, bytes_read=1).megabytes_per_second == 0


def test_the_share_recommendation_says_when_nothing_wider_was_tried() -> None:
    """A share whose widest level tried was still its fastest has not been seen to collapse."""
    share = a_share(a_storage_level(1, 45), a_storage_level(2, 80))
    found = selftest.recommend_share_reads([share], current={})
    assert found is not None and found.suggested == selftest_advice.AS_MEASURED
    assert "\\\\nas\\photos: 2 files at the same time" in found.reason
    assert "no higher number was tried" in found.reason


def test_a_share_that_keeps_delivering_more_is_read_to_its_widest_level() -> None:
    curve = a_share(a_storage_level(1, 40), a_storage_level(2, 75), a_storage_level(4, 120))
    assert curve.best is not None and curve.best.at_once == 4


def test_a_share_that_collapses_is_read_at_the_level_before_the_collapse() -> None:
    """The measurement this exists for: twelve readers delivered half of what two did."""
    curve = a_share(a_storage_level(1, 45), a_storage_level(2, 80), a_storage_level(4, 42))
    assert curve.best is not None and curve.best.at_once == 2


def test_a_share_that_stops_improving_is_not_pushed_wider() -> None:
    curve = a_share(a_storage_level(1, 80), a_storage_level(2, 84), a_storage_level(4, 86))
    assert curve.best is not None and curve.best.at_once == 2


def test_a_share_that_climbs_within_the_margin_is_read_as_wide_as_it_loses_nothing() -> None:
    """The fewest readers near the best rate are 2, and 8 read no worse: 8 are used, said so."""
    share = a_share(
        a_storage_level(1, 20),
        a_storage_level(2, 23),
        a_storage_level(4, 23.5),
        a_storage_level(8, 23.8),
    )
    assert share.best is not None and share.best.at_once == 2
    assert share.used is not None and share.used.at_once == 8
    found = selftest.recommend_share_reads([share], current={})
    assert found is not None
    assert "8 at the same time read no measurably slower than 2" in found.reason
    assert "no higher number was tried" in found.reason
    assert "delivered less" not in found.reason
    assert (
        "1 at the same time 20 MB/s, 2 at the same time 23 MB/s, 4 at the same time 24 MB/s, 8 at the same time 24 MB/s"
        in found.reason
    )
    alone = selftest.recommend_share_reads([a_share(a_storage_level(1, 20))], current={})
    assert alone is not None and "1 file at the same time" in alone.reason


def test_a_share_with_no_readings_has_no_readers_to_use() -> None:
    share = a_share()
    assert share.best is None and share.used is None and share.limit is None


def test_a_share_that_really_fell_over_still_says_it_delivered_less() -> None:
    """Four readers delivered half of what two did."""
    share = a_share(a_storage_level(1, 45), a_storage_level(2, 80), a_storage_level(4, 42))
    found = selftest.recommend_share_reads([share], current={})
    assert found is not None
    assert "delivered less, not more" in found.reason
    assert "\\\\nas\\photos: 2 files at the same time" in found.reason


def test_a_share_that_could_not_be_measured_has_no_best_level() -> None:
    curve = selftest.StorageCurve(storage="x", label="x", remote=True, failed="too few files")
    assert curve.best is None


def test_each_share_keeps_its_own_number_and_a_set_number_is_advised_back_to_automatic() -> None:
    """Each share is read at its own measured number, so one typed for all is the thing to undo."""
    strong = a_share(a_storage_level(1, 50), a_storage_level(2, 95), a_storage_level(4, 170))
    weak = selftest.StorageCurve(
        storage="\\\\old\\share\\",
        label="Old NAS",
        remote=True,
        levels=(a_storage_level(1, 30), a_storage_level(2, 50), a_storage_level(4, 20)),
    )
    found = selftest.recommend_share_reads([strong, weak], current={selftest.SHARE_READS_KEY: 4})
    assert found is not None
    assert found.key == selftest.SHARE_READS_KEY
    assert (found.current, found.suggested) == (4, selftest_advice.AS_MEASURED)
    assert found.differs
    assert "nas\\photos: 4 files at the same time" in found.reason
    assert "\\\\old\\share: 2 files at the same time" in found.reason


def test_a_local_disk_recommends_nothing_about_shares() -> None:
    local = a_share(a_storage_level(1, 500), a_storage_level(2, 900), remote=False)
    assert selftest.recommend_share_reads([local], current={}) is None


def test_a_share_that_could_not_be_measured_recommends_nothing_rather_than_a_guess() -> None:
    failed = selftest.StorageCurve(storage="x", label="x", remote=True, failed="too few files")
    assert selftest.recommend_share_reads([failed], current={}) is None


def test_the_share_recommendation_rides_with_the_encoding_ones() -> None:
    measurement = Measurement(
        cores=16,
        levels=(a_level(1, 1.0), a_level(2, 2.0)),
        storages=(a_share(a_storage_level(1, 45), a_storage_level(2, 80), a_storage_level(4, 42)),),
    )
    keys = [one.key for one in recommend(measurement, current={})]
    assert keys == [
        selftest.WORKER_COUNT_KEY,
        selftest.GENERATION_LIMIT_KEY,
        selftest.SHARE_READS_KEY,
    ]


async def test_a_storage_with_too_few_large_files_says_so() -> None:
    one = selftest.StorageToMeasure(storage="s", label="Photos", remote=True, roots=(Path("."),))
    curve = await selftest.measure_storage(one, files=[Path("only-one")])
    assert curve.failed is not None and curve.levels == ()


def test_the_sample_takes_files_worth_seeking_into_within_a_bounded_walk(tmp_path: Path) -> None:
    small = tmp_path / "small.bin"
    small.write_bytes(b"x" * 1024)
    big = tmp_path / "deep" / "big.bin"
    big.parent.mkdir()
    big.write_bytes(b"x" * (selftest.SAMPLE_FLOOR_BYTES + 1))
    assert selftest.sample_files([tmp_path]) == [big]


def test_the_sample_walk_stops_at_its_limit_and_steps_over_what_it_cannot_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bounded on entries looked at, not files found; a folder that went away between being
    listed and being opened, an entry that cannot be read, and one that is neither a file nor a
    folder are all stepped over rather than ending the walk."""
    import os
    from types import SimpleNamespace

    for name in ("a.bin", "b.bin", "c.bin"):
        (tmp_path / name).write_bytes(b"x" * (selftest.SAMPLE_FLOOR_BYTES + 1))
    monkeypatch.setattr(selftest, "SAMPLE_WALK_LIMIT", 2)
    assert len(selftest.sample_files([tmp_path])) == 2, "the limit counts entries looked at"

    monkeypatch.setattr(selftest, "SAMPLE_WALK_LIMIT", 4000)
    real_scandir = os.scandir

    def unreadable(*, follow_symlinks: bool = True) -> object:
        raise PermissionError("no")

    class Listing:
        def __init__(self, entries: list[object]) -> None:
            self._entries = entries

        def __enter__(self) -> list[object]:
            return self._entries

        def __exit__(self, *_: object) -> None:
            return None

    def listing(path: str | os.PathLike[str]) -> Listing:
        with real_scandir(path) as real:
            entries: list[object] = list(real)
        entries.append(
            SimpleNamespace(
                path=str(tmp_path / "pipe"),
                is_dir=lambda follow_symlinks=True: False,
                is_file=lambda follow_symlinks=True: False,
            )
        )
        entries.append(
            SimpleNamespace(
                path=str(tmp_path / "locked.bin"),
                is_dir=lambda follow_symlinks=True: False,
                is_file=lambda follow_symlinks=True: True,
                stat=unreadable,
            )
        )
        return Listing(entries)

    monkeypatch.setattr(os, "scandir", listing)
    found = selftest.sample_files([tmp_path / "vanished", tmp_path])
    assert sorted(one.name for one in found) == ["a.bin", "b.bin", "c.bin"]


async def test_a_level_reads_every_file_at_spread_places_and_steps_over_one_that_is_gone(
    tmp_path: Path,
) -> None:
    """The real reader: each file is opened once, seeked `SEEKS_PER_FILE` times at places spread
    across it, and the bytes that came back are the level's. A file gone since the sample was
    taken is logged and left out rather than failing the level.

    Two readers together, deliberately: a total added to across an await would keep one file's
    bytes and lose the other's when two readers finish together, and one reader cannot show that."""
    files = [tmp_path / f"{index}.bin" for index in range(3)]
    for one in files:
        one.write_bytes(b"x" * (2 * selftest.BYTES_PER_SEEK + 4096))

    level = await selftest._read_level([*files, tmp_path / "gone.bin"], at_once=2, salt=1)

    assert level.at_once == 2
    assert level.seeks == 3 * selftest.SEEKS_PER_FILE
    assert level.bytes_read == 3 * selftest._seek_and_read(files[0], salt=1)
    assert 0 < level.bytes_read <= 3 * selftest.SEEKS_PER_FILE * selftest.BYTES_PER_SEEK


async def test_a_level_wider_than_the_sample_is_not_tried() -> None:
    """Eight readers over three files would be readers with nothing to read."""
    asked: list[int] = []

    async def read_level(files: list[Path], *, at_once: int, salt: int) -> selftest.StorageLevel:
        asked.append(at_once)
        return a_storage_level(at_once, 50 * at_once)

    one = selftest.StorageToMeasure(storage="s", label="Photos", remote=True, roots=(Path("."),))
    curve = await selftest.measure_storage(
        one,
        levels=(1, 8),
        read_level=read_level,
        files=[Path(f"f{i}") for i in range(3)],
        repeats=1,
    )

    assert asked == [1]
    assert [level.at_once for level in curve.levels] == [1]


async def test_each_storage_measured_is_reported_as_it_lands(
    tmp_path: Path, settings: Settings
) -> None:
    """The screen draws the storages as each is measured, not after the last."""
    seen: list[Measurement] = []

    async def one_storage(
        one: selftest.StorageToMeasure, *, repeats: int, deadline: object, kept: object
    ) -> selftest.StorageCurve:
        return selftest.StorageCurve(storage=one.storage, label=one.label, remote=one.remote)

    async def instant(*_args: object, **_kwargs: object) -> bool:
        return True

    await selftest.measure(
        workspace=tmp_path,
        settings=settings,
        cores=4,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
        levels=(1,),
        encode=instant,
        repeats=1,
        measure_decoder=skip_decode,
        storages=[
            selftest.StorageToMeasure(storage="\\\\nas\\a\\", label="A", remote=True, roots=()),
            selftest.StorageToMeasure(storage="\\\\nas\\b\\", label="B", remote=True, roots=()),
        ],
        measure_one_storage=one_storage,
        report=seen.append,
    )

    assert [len(one.storages) for one in seen][-2:] == [1, 2]


async def test_every_storage_is_measured_a_local_disk_too(
    tmp_path: Path, settings: Settings
) -> None:
    measured: list[str] = []

    async def one_storage(
        one: selftest.StorageToMeasure, *, repeats: int, deadline: object, kept: object
    ) -> selftest.StorageCurve:
        measured.append(one.storage)
        return selftest.StorageCurve(storage=one.storage, label=one.label, remote=one.remote)

    async def instant(*_args: object, **_kwargs: object) -> bool:
        return True

    await selftest.measure(
        workspace=tmp_path,
        settings=settings,
        cores=4,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
        levels=(1,),
        encode=instant,
        repeats=1,
        measure_decoder=skip_decode,
        storages=[
            selftest.StorageToMeasure(storage="C:\\", label="Local", remote=False, roots=()),
            selftest.StorageToMeasure(storage="\\\\nas\\a\\", label="NAS", remote=True, roots=()),
        ],
        measure_one_storage=one_storage,
    )
    assert measured == ["C:\\", "\\\\nas\\a\\"]


# --- three runs, the middle one kept ------------------------------------------------------------


def test_the_middle_of_a_few_readings_is_the_median() -> None:
    assert selftest.middle([3.0, 1.0, 2.0]) == 2.0
    assert selftest.middle([5.0, 1.0]) == 1.0, "the lower of two, never a made-up mean"
    assert selftest.middle([7.0]) == 7.0


def test_a_storage_level_prices_one_seek_for_one_reader() -> None:
    """Two readers side by side for four seconds, twenty-four seeks between them: each reader
    made twelve in four seconds, a third of a second each."""
    level = selftest.StorageLevel(at_once=2, seconds=4.0, bytes_read=24 << 20, seeks=24)
    assert level.seconds_per_seek == pytest.approx(1 / 3)
    assert selftest.StorageLevel(at_once=2, seconds=4.0, bytes_read=0).seconds_per_seek == 0.0


# --- the decoder ---------------------------------------------------------------------------------


async def test_a_decoder_that_cannot_run_is_no_rate_rather_than_a_slow_one(
    tmp_path: Path, settings: Settings
) -> None:
    async def decode(_source: Path, _settings: Settings) -> float:
        raise FFmpegError("no decoder")

    assert await selftest.measure_decode(tmp_path / "clip.mp4", settings, decode=decode) is None


async def test_the_decoder_is_measured_after_the_ladder_and_reported(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    reported: list[selftest.Decode | None] = []

    async def build(into: Path, _settings: Settings) -> Path:
        return into / "source.mp4"

    async def encode(*_args: object) -> bool:
        order.append("encode")
        return True

    async def decoder(_source: Path, _settings: Settings, *, repeats: int) -> selftest.Decode:
        order.append("decode")
        assert repeats == 1
        return selftest.Decode(frames_per_second=300.0, seek_seconds=0.05)

    monkeypatch.setattr(selftest, "build_clip", build)

    measured = await selftest.measure(
        workspace=tmp_path,
        settings=settings,
        cores=8,
        worst_lag=lambda: 0.0,
        worst_wait=lambda: 0.0,
        levels=(1,),
        encode=encode,
        repeats=1,
        measure_decoder=decoder,
        report=lambda so_far: reported.append(so_far.decode),
    )

    assert order == ["encode", "decode"]
    assert measured.decode == selftest.Decode(frames_per_second=300.0, seek_seconds=0.05)
    assert reported[-1] == measured.decode


@pytest.mark.integration
async def test_the_decoder_and_a_seek_are_really_run(tmp_path: Path, settings: Settings) -> None:
    """On the real tool: the clip is built, decoded, and seeked into, and the numbers are rates."""
    source = await selftest.build_clip(tmp_path, settings)
    found = await selftest.measure_decode(source, settings, repeats=1)
    assert found is not None
    assert found.frames_per_second > 0
    assert found.seek_seconds > 0


# --- the curve's rule, the finer step and the spread ---------------------------------------------


def his_storage_level(at_once: int, mb_per_second: float, per_seek: float) -> selftest.StorageLevel:
    """A level read with real seeks, so its seconds per seek is the figure given."""
    seconds = 4.0
    seeks = round(seconds * at_once / per_seek)
    return selftest.StorageLevel(
        at_once=at_once, seconds=seconds, bytes_read=int(mb_per_second * seconds * 1e6), seeks=seeks
    )


def test_the_rule_on_two_kept_runs_and_one_kept_share() -> None:
    """Two runs of one device, idle and busy, and the share it read, as they were logged; the
    old ratio of 1.15 gave 8 and 16 previews and 4 readers."""
    idle = Measurement(
        cores=24,
        levels=tuple(
            a_level(n, rate)
            for n, rate in ((1, 0.316), (2, 0.605), (4, 1.084), (8, 1.598), (16, 1.681))
        ),
    )
    busy = Measurement(
        cores=24,
        levels=tuple(
            a_level(n, rate)
            for n, rate in ((1, 0.266), (2, 0.51), (4, 0.859), (8, 1.353), (16, 1.639))
        ),
    )
    share = a_share(
        his_storage_level(1, 15.2, 0.0691),
        his_storage_level(2, 18.6, 0.1127),
        his_storage_level(4, 22.3, 0.188),
        his_storage_level(8, 25.6, 0.3276),
    )

    def said(measurement: Measurement) -> tuple[int, int]:
        found = {one.key: one.suggested for one in recommend(measurement, current={})}
        return found[selftest.GENERATION_LIMIT_KEY], found[selftest.WORKER_COUNT_KEY]

    assert said(idle) == (8, 12), "1.598 is 4.9% under 1.681, inside the margin"
    assert said(busy) == (16, 23), "1.353 is 17% under 1.639"
    assert share.best is not None and share.best.at_once == 4
    assert share.too_slow is not None and share.too_slow.at_once == 8
    reason = selftest.recommend_share_reads([share], current={})
    assert reason is not None and "each jump inside a file took 0.33 s" in reason.reason


def test_a_level_whose_seeks_pass_the_bound_is_never_the_answer_unless_it_is_the_first() -> None:
    quick_then_slow = a_share(his_storage_level(1, 10, 0.05), his_storage_level(2, 30, 0.3))
    slow_alone = a_share(his_storage_level(1, 10, 0.4))
    assert quick_then_slow.best is not None and quick_then_slow.best.at_once == 1
    assert slow_alone.best is not None and slow_alone.best.at_once == 1


def test_the_midpoint_is_between_the_best_doubling_and_its_better_neighbour() -> None:
    def at(*pairs: tuple[int, float]) -> list[selftest.StorageLevel]:
        return [a_storage_level(n, rate) for n, rate in pairs]

    def mid(levels: list[selftest.StorageLevel]) -> int | None:
        return selftest.midpoint(levels, key=lambda level: level.megabytes_per_second)

    assert mid(at((1, 10), (2, 18), (4, 22), (8, 20))) == 6
    assert mid(at((1, 10), (2, 18), (4, 22), (8, 12))) == 3
    assert mid(at((1, 10), (2, 18))) is None, "nothing whole lies between one and two"
    assert mid(at((1, 10), (2, 18), (3, 19), (4, 22))) is None, "already tried"
    assert mid(at((4, 10))) is None


def test_the_spread_says_how_sure_the_number_is() -> None:
    sure = selftest.sureness(19.0, 19.8, 19.5, "MB/s")
    unsure = selftest.sureness(15.0, 21.0, 19.5, "MB/s")
    assert "19 to 19.8 MB/s, 4% apart, inside the 5%" in sure
    assert "31% apart: wider than the 5%" in unsure
    assert selftest.sureness(None, None, 19.5, "MB/s") == ""
    assert selftest.sureness(19.5, 19.5, 19.5, "MB/s") == "", "one take has no spread to say"
    measurement = Measurement(cores=16, levels=(replace(a_level(1, 1.0), low=0.9, high=1.1),))
    assert all("ranged from 0.9 to 1.1" in one.reason for one in recommend(measurement, current={}))


def a_reader(
    rates: dict[int, float], per_seek: dict[int, float] | None = None
) -> Callable[..., Any]:
    async def read_level(files: list[Path], *, at_once: int, salt: int) -> selftest.StorageLevel:
        return his_storage_level(at_once, rates[at_once], (per_seek or {}).get(at_once, 0.01))

    return read_level


def test_a_run_says_where_encoding_stopped_keeping_up() -> None:
    measurement = Measurement(cores=16, levels=(a_level(1, 1.0), a_level(2, 3.0, responsive=False)))
    assert measurement.not_measured() == [
        "Encoding more than 2 at the same time wasn't tried, because at 2 Sift stopped keeping up."
    ]
    assert Measurement(cores=16, levels=(a_level(1, 1.0),)).not_measured() == []


async def test_a_local_disk_is_not_measured_where_the_cache_cannot_be_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(uncached, "AVAILABLE", False)
    one = selftest.StorageToMeasure(storage="C:\\", label="Local", remote=False, roots=())
    curve = await selftest.measure_storage(one, files=[Path("a"), Path("b")])
    assert curve.failed == selftest.NO_UNCACHED and curve.lasting and curve.levels == ()


@pytest.mark.skipif(sys.platform != "win32", reason="the unbuffered open is the Windows one")
def test_an_uncached_read_reads_the_disk_unbuffered(tmp_path: Path) -> None:
    """An unbuffered handle refuses a place off the sector boundary; a buffered one would not."""
    path = tmp_path / "big.bin"
    path.write_bytes(bytes(range(256)) * (3 << 14))
    assert uncached.read(path, [0, 1 << 20], 1 << 20) == 2 << 20
    assert selftest._seek_and_read(path, salt=1, uncached=True) > 0
    with pytest.raises(OSError):
        uncached.read(path, [1], uncached.ALIGN)
    with pytest.raises(OSError):
        uncached.read(tmp_path / "missing.bin", [0], uncached.ALIGN)


def test_a_reading_kept_before_the_spread_existed_still_loads() -> None:
    kept = json.dumps(
        {
            "cores": 8,
            "levels": [
                {
                    "at_once": 1,
                    "seconds": 1.0,
                    "finished": 1,
                    "worst_lag_seconds": 0.0,
                    "worst_wait_seconds": 0.0,
                }
            ],
            "storages": [
                {
                    "storage": "s",
                    "label": "Photos",
                    "remote": True,
                    "levels": [{"at_once": 1, "seconds": 1.0, "bytes_read": 10, "seeks": 6}],
                }
            ],
        }
    )
    loaded = rates.measurement_from_json(kept)
    assert loaded is not None
    assert loaded.levels[0].low is None and loaded.storages[0].unmeasured is None
    assert rates.storage_rates(loaded)["s"].at_once == 1
    assert rates.measurement_from_json(rates.measurement_to_json(loaded)) == loaded


async def test_a_kept_share_number_is_judged_again_by_todays_rule(tmp_path: Path) -> None:
    """A number kept under the old ratio is read back as the curve now says, so the lanes and the
    screen agree."""
    from sift.slices.performance.tests.test_runner import a_store

    curve = a_share(his_storage_level(1, 15.2, 0.07), his_storage_level(2, 22.0, 0.11))
    kept = rates.MachineRates(
        profile="p",
        measured_at=1,
        decode_fps=None,
        seek_seconds=None,
        storages={curve.storage: rates.StorageRate(1, 15.2, 0.07)},
        measurement=Measurement(cores=8, storages=(curve,)),
    )
    store = await a_store(tmp_path)
    await store.save(kept)

    loaded = await store.load("p")
    assert loaded is not None and loaded.reads_at_once() == {curve.storage: 2}


def test_a_storage_is_named_once_and_shortly_in_every_sentence_about_it() -> None:
    folders = ", ".join(f"Folder {n}" for n in range(17))
    level = replace(a_storage_level(1, 50.0), busy=True)
    disk = selftest.StorageCurve(storage="C:\\", label=folders, remote=False, levels=(level,))
    share = selftest.StorageCurve(
        storage="\\\\nas\\Media\\", label="Clips, Trips", remote=True, levels=(level,)
    )

    said = " ".join(Measurement(cores=8, storages=(disk, share)).not_measured())
    reason = selftest.recommend_share_reads((share,), current={})

    assert "On drive C:, reading 1 at the same time" in said and "Folder" not in said
    assert reason is not None and reason.reason.startswith("Measured on \\\\nas\\Media: ")
    assert "Clips" not in reason.reason
    assert selftest.storage_name("/") == "the system disk"


def test_a_number_every_share_measured_is_not_advised_back_to_automatic() -> None:
    """Automatic would read each share at the number already set, so nothing would change today."""
    four = a_share(a_storage_level(2, 95), a_storage_level(4, 170), a_storage_level(8, 120))
    found = selftest.recommend_share_reads([four], current={selftest.SHARE_READS_KEY: 4})
    assert found is not None
    assert (found.current, found.suggested) == (4, 4)
    assert not found.differs
    assert found.reason.endswith(selftest_advice.SAME_AS_MEASURED)

    weak = selftest.StorageCurve(
        storage="\\\\old\\share\\",
        label="Old NAS",
        remote=True,
        levels=(a_storage_level(1, 30), a_storage_level(2, 50), a_storage_level(4, 20)),
    )
    found = selftest.recommend_share_reads([four, weak], current={selftest.SHARE_READS_KEY: 4})
    assert found is not None and found.suggested == selftest_advice.AS_MEASURED
    assert found.reason.endswith(selftest_advice.ONE_FOR_EVERY_SHARE)


def test_the_walk_keeps_a_spread_of_small_files_and_times_its_listing(tmp_path: Path) -> None:
    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * (selftest.SAMPLE_FLOOR_BYTES + 1))
    (tmp_path / "tiny.bin").write_bytes(b"x")
    for index in range(6):
        (tmp_path / f"p{index}.jpg").write_bytes(b"x" * selftest.SMALL_FLOOR_BYTES)

    walked = selftest.walk_sample([tmp_path], small_wanted=3)

    assert walked.large == [big]
    assert len(walked.small) == 3 and len(set(walked.small)) == 3
    assert walked.entries == 8
    assert walked.listed_per_second is not None and walked.listed_per_second > 0
    assert selftest.Walked([], [], 0, 0.0).listed_per_second is None


async def test_a_share_of_pictures_alone_still_gives_its_small_files_and_its_listing(
    tmp_path: Path,
) -> None:
    """No file large enough to seek into: the seek ladder says so, the small files are read
    whole, every byte of them, and the walk's listing rate is kept."""
    sizes = [selftest.SMALL_FLOOR_BYTES + 10 * index for index in range(3)]
    for index, size in enumerate(sizes):
        (tmp_path / f"p{index}.jpg").write_bytes(b"x" * size)
    one = selftest.StorageToMeasure(storage="s", label="x", remote=True, roots=(tmp_path,))

    curve = await selftest.measure_storage(one)

    assert curve.failed == selftest.TOO_FEW_LARGE and curve.lasting and curve.levels == ()
    assert curve.small is not None and curve.small.at_once == 1
    assert curve.small.seeks == 3 and curve.small.bytes_read == sum(sizes)
    assert curve.small.files_per_second > 0
    assert curve.listed_per_second is not None


async def test_small_files_with_no_time_left_are_not_read() -> None:
    from sift.slices.performance.budget import Deadline

    async def read_level(*_args: object, **_kwargs: object) -> selftest.StorageLevel:
        raise AssertionError("read past the deadline")

    one = selftest.StorageToMeasure(storage="s", label="x", remote=True, roots=(Path("."),))
    assert (
        await selftest_photos.small_read([Path("p0")], 2, read_level, one, Deadline("small", 0.0))
        is None
    )


def test_a_storage_never_measured_has_no_ceiling() -> None:
    assert a_share().ceiling is None
    assert a_share(a_storage_level(1, 20), a_storage_level(2, 23)).ceiling == 23.0


async def test_a_whole_read_counts_every_byte_once_a_file_from_the_disk_past_its_cache(
    tmp_path: Path,
) -> None:
    files = [tmp_path / f"{index}.jpg" for index in range(2)]
    files[0].write_bytes(b"x" * (selftest.BYTES_PER_SEEK + 5))
    files[1].write_bytes(b"y" * 70_000)
    for cached in (False, True):
        level = await selftest._read_level(
            files, at_once=2, salt=0, uncached=not cached and uncached.AVAILABLE, whole=True
        )
        assert level.seeks == 2
        assert level.bytes_read == selftest.BYTES_PER_SEEK + 5 + 70_000


def test_the_small_files_and_the_listing_are_kept_with_the_rates() -> None:
    curve = replace(
        a_share(a_storage_level(1, 20)),
        small=selftest.StorageLevel(at_once=1, seconds=2.0, bytes_read=8_000_000, seeks=10),
        listed_per_second=1650.0,
    )
    kept = rates.measurement_from_json(
        rates.measurement_to_json(Measurement(cores=4, storages=(curve,)))
    )
    assert kept is not None and kept.storages[0].small == curve.small
    assert kept.storages[0].listed_per_second == 1650.0
    assert kept.storages[0].small is not None and kept.storages[0].small.files_per_second == 5.0


# --- the widths read in turns ---------------------------------------------------------------------


class Shaped:
    """Encodes on a simulated device: a batch of `w` side by side takes `w / rate(w)` seconds on
    `clock`, and Sift falls behind under the widths `behind` names."""

    def __init__(
        self,
        rate: Callable[[int], float],
        behind: Callable[[int], bool] = lambda _w: False,
        busy_from: Sequence[bool] = (),
    ) -> None:
        self.clock = Clock()
        self.rate = rate
        self.behind = behind
        self.batch: list[int] = []
        self.widths: list[int] = []
        self.frames: list[int] = []
        self.lag = 0.0
        self.busy = iter(busy_from)

    async def encode(
        self, _s: Path, _i: Path, index: int, _st: Settings, _t: int, frames: int = 0
    ) -> bool:
        """A batch of `frames` each: the time a whole clip would take, in proportion."""
        import asyncio

        self.batch.append(index)
        if index != 0:
            return True
        await asyncio.sleep(0)
        width = len(self.batch)
        self.batch.clear()
        self.widths.append(width)
        self.frames.append(frames)
        part = frames / selftest.CLIP_FRAMES if frames else 1.0
        self.clock.now += width / self.rate(width) * part
        if self.behind(width):
            self.lag += 1.0
        return True

    def is_busy(self) -> bool:
        return next(self.busy, False)


async def measured_by(
    shaped: Shaped,
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    **knobs: Any,
) -> Measurement:
    async def build(into: Path, _settings: Settings) -> Path:
        return into / "source.mp4"

    async def wait(seconds: float) -> None:
        shaped.clock.now += seconds

    monkeypatch.setattr(selftest, "build_clip", build)
    return await selftest.measure(
        **{
            "workspace": tmp_path,
            "settings": settings,
            "cores": 64,
            "worst_lag": lambda: shaped.lag,
            "worst_wait": lambda: 0.0,
            "encode": shaped.encode,
            "measure_decoder": skip_decode,
            "clock": shaped.clock,
            "busy": shaped.is_busy,
            "sleep": wait,
            **knobs,
        }
    )


def test_the_planned_widths_are_the_ones_this_machine_can_reach() -> None:
    assert selftest.planned_levels(24) == (1, 2, 4, 6, 8, 12, 16)
    assert selftest.planned_levels(4) == (1, 2, 4)
    assert selftest.planned_levels(1) == (1,)
    assert selftest_time.planned_rounds(24) == 7
    assert selftest_time.planned_rounds(2) == 2


@pytest.mark.parametrize(
    ("shape", "chosen"),
    [
        ("keeps scaling", 16),
        ("peaks at 4", 4),
        ("flat", 1),
        ("falls behind at 16", 12),
    ],
)
async def test_the_widths_are_read_in_turns_and_the_rule_chooses(
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    shape: str,
    chosen: int,
) -> None:
    rate = lambda width: SHAPES[shape](width)[0]  # noqa: E731
    shaped = Shaped(rate, behind=lambda width: not SHAPES[shape](width)[1])
    published: list[int] = []
    measured = await measured_by(
        shaped,
        tmp_path,
        settings,
        monkeypatch,
        report=lambda one: published.append(len(one.levels)),
    )
    assert measured.chosen == chosen and measured.sure, measured.why
    assert measured.best is not None and measured.best.at_once == chosen
    assert max(published) <= selftest_time.planned_rounds(64)
    if shape == "falls behind at 16":
        (behind,) = [one for one in measured.levels if not one.responsive]
        assert behind.at_once == 16
        assert shaped.widths.count(16) == 1, "not read again once Sift fell behind under it"


async def test_rounds_go_forward_then_back_so_drift_falls_on_every_width(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    shaped = Shaped(float)
    await measured_by(shaped, tmp_path, settings, monkeypatch, levels=(1, 2, 4), cores=64)
    assert shaped.widths[:6] == [1, 2, 4, 4, 2, 1]


async def test_a_width_beyond_the_machine_is_not_run(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    shaped = Shaped(float)
    measured = await measured_by(
        shaped, tmp_path, settings, monkeypatch, cores=2, levels=(1, 2, 4, 8)
    )
    assert set(shaped.widths) == {1, 2}
    assert [one.at_once for one in measured.levels] == [1, 2]


async def test_a_width_where_sift_fell_behind_is_not_counted_nor_any_wider(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    shaped = Shaped(float, behind=lambda width: width >= 4)
    measured = await measured_by(shaped, tmp_path, settings, monkeypatch, levels=(1, 2, 4, 8))
    assert measured.chosen == 2
    assert [(one.at_once, one.responsive) for one in measured.levels][-1] == (4, False)
    assert 8 not in shaped.widths
    assert all(one.responsive for one in measured.levels if one.at_once <= 2)


async def test_a_reading_while_other_programs_were_busy_is_thrown_away_and_taken_again(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Before the first reading, quiet; after it, busy: that reading is not counted.
    shaped = Shaped(float, busy_from=[False, True])
    measured = await measured_by(shaped, tmp_path, settings, monkeypatch, levels=(1, 2))
    assert measured.chosen == 2
    assert any(one.busy for one in measured.levels)
    assert measured.not_measured()[-1].endswith(f"was {selftest.BUSY}.")


async def test_busy_all_the_time_keeps_the_careful_number_and_says_it_could_not_tell(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    shaped = Shaped(float, busy_from=[True] * 10_000)
    measured = await measured_by(shaped, tmp_path, settings, monkeypatch, levels=(1, 2, 4, 8))
    assert (measured.chosen, measured.sure, measured.why) == (
        selftest.CAREFUL_ENCODES,
        False,
        "busy",
    )
    assert shaped.widths == [], "nothing read while other programs were busy"
    assert recommend(measured, current={}) == [], "nothing measured, nothing advised"


async def test_a_kept_choice_stays_where_the_readings_cannot_tell(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = Measurement(cores=64, chosen=4, why="clear")
    shaped = Shaped(float, busy_from=[True] * 10_000)
    measured = await measured_by(
        shaped, tmp_path, settings, monkeypatch, levels=(1, 2, 4, 8), kept=kept
    )
    assert (measured.chosen, measured.sure) == (4, False)


async def test_a_stopped_run_carries_on_without_measuring_the_encodes_again(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = Measurement(cores=64, levels=(a_level(1, 1.0),), chosen=1, why="clear")
    shaped = Shaped(float)
    measured = await measured_by(shaped, tmp_path, settings, monkeypatch, done=done)
    assert shaped.widths == [] and measured.chosen == 1


async def test_a_stopped_run_with_no_usable_reading_is_measured_again_never_carried_on(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    curve = StorageCurve(storage="D:\\", label="Disk", remote=False, why="busy", sure=False)
    done = Measurement(cores=64, chosen=2, why="busy", sure=False, storages=(curve,))
    on = StorageToMeasure(storage="D:\\", label="Disk", remote=False, roots=())
    read: list[str] = []

    async def reads(one: StorageToMeasure, **_kwargs: object) -> StorageCurve:
        read.append(one.storage)
        return curve

    shaped = Shaped(float)
    measured = await measured_by(
        shaped,
        tmp_path,
        settings,
        monkeypatch,
        done=done,
        storages=(on,),
        measure_one_storage=reads,
    )
    assert shaped.widths and measured.best is not None
    assert read == ["D:\\"]


async def test_what_is_known_is_published_as_each_reading_lands(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    reported: list[list[int]] = []
    shaped = Shaped(float)
    await measured_by(
        shaped,
        tmp_path,
        settings,
        monkeypatch,
        levels=(1, 2, 4),
        report=lambda so_far: reported.append([one.at_once for one in so_far.levels]),
    )
    assert reported[0] == [1]
    assert reported[-1] == [1, 2, 4]


async def test_the_decoder_is_the_middle_of_its_readings(
    tmp_path: Path, settings: Settings
) -> None:
    decodes = iter((2.0, 2.0, 1.0, 4.0, 2.0, 2.0, 2.0))
    runs = iter((1.0, 3.0, 2.0, 2.0, 2.0, 2.0, 2.0))

    async def decode(_source: Path, _settings: Settings) -> float:
        return next(decodes)

    async def seek(_source: Path, ats: Sequence[float], _settings: Settings) -> float:
        assert len(ats) == len(selftest.SEEK_MOMENTS)
        return next(runs)

    found = await selftest.measure_decode(
        tmp_path / "clip.mp4", settings, decode=decode, seek=seek, busy=lambda: False
    )
    assert found is not None
    assert found.frames_per_second == pytest.approx(selftest.CLIP_SECONDS * selftest.CLIP_RATE / 2)
    assert found.seek_seconds == pytest.approx(2.0 / len(selftest.SEEK_MOMENTS))


# --- storages read in turns ----------------------------------------------------------------------


class Reader:
    """A storage's readings: `rates[w]` MB/s at `w` readers, `per_seek[w]` seconds a seek."""

    def __init__(self, rates: dict[int, float], per_seek: dict[int, float] | None = None) -> None:
        self.rates = rates
        self.per_seek = per_seek or {}
        self.asked: list[tuple[int, int, int]] = []
        self.whole: list[tuple[int, int]] = []

    async def __call__(
        self, files: list[Path], *, at_once: int, salt: int, whole: bool = False
    ) -> selftest.StorageLevel:
        if whole:
            self.whole.append((at_once, len(files)))
        else:
            self.asked.append((at_once, len(files), salt))
        return his_storage_level(at_once, self.rates[at_once], self.per_seek.get(at_once, 0.01))


def a_store(remote: bool = True) -> selftest.StorageToMeasure:
    return selftest.StorageToMeasure(storage="s", label="Photos", remote=remote, roots=(Path("."),))


async def test_a_storage_is_read_in_turns_and_its_readers_chosen_by_the_rule() -> None:
    reader = Reader({1: 40.0, 2: 75.0, 4: 30.0, 8: 10.0, 16: 5.0})
    curve = await selftest.measure_storage(
        a_store(), read_level=reader, files=[Path(f"f{i}") for i in range(40)]
    )
    assert curve.chosen == 2 and curve.sure and curve.best is not None
    assert curve.best.megabytes_per_second == 75.0
    assert {width for width, _, _ in reader.asked} == {1, 2, 4, 8, 16}
    assert all(count == width for width, count, _ in reader.asked), "a file for each reader"
    salts = [salt for _, _, salt in reader.asked]
    assert len(set(salts)) == len(salts), "no reading reads the places another read"


async def test_wider_readers_are_tried_where_the_widest_of_the_first_won() -> None:
    reader = Reader({n: float(n) for n in selftest.STORAGE_LEVELS})
    curve = await selftest.measure_storage(
        a_store(), read_level=reader, files=[Path(f"f{i}") for i in range(selftest.SAMPLE_FILES)]
    )
    assert curve.chosen == max(selftest.STORAGE_LEVELS)
    assert curve.levels[-1].at_once == max(selftest.STORAGE_LEVELS)


async def test_a_width_whose_seeks_pass_the_bound_is_not_counted_nor_any_wider() -> None:
    reader = Reader({n: float(n) for n in (1, 2, 4, 8, 16)}, {4: 0.3})
    curve = await selftest.measure_storage(
        a_store(), read_level=reader, files=[Path(f"f{i}") for i in range(40)]
    )
    assert curve.chosen == 2
    assert {width for width, _, _ in reader.asked} <= {1, 2, 4, 16}
    slow = curve.too_slow
    assert slow is not None and slow.at_once == 4
    reason = selftest.recommend_share_reads((curve,), current={})
    assert reason is not None and "each jump inside a file took 0.30 s" in reason.reason


async def test_one_reading_with_slow_seeks_costs_a_fast_drive_no_reader() -> None:
    """A stall while two readers were read left a fast drive at one reader until measured again."""

    class Stalls(Reader):
        async def __call__(
            self, files: list[Path], *, at_once: int, salt: int, whole: bool = False
        ) -> selftest.StorageLevel:
            first = not whole and at_once not in {width for width, _, _ in self.asked}
            level = await super().__call__(files, at_once=at_once, salt=salt, whole=whole)
            return his_storage_level(at_once, 5.0, 0.4) if first and at_once == 2 else level

    curve = await selftest.measure_storage(
        a_store(),
        levels=(1, 2, 4),
        read_level=Stalls({1: 40.0, 2: 80.0, 4: 160.0}),
        files=[Path(f"f{i}") for i in range(40)],
    )
    assert curve.chosen == 4 and curve.too_slow is None
    assert [round(one.megabytes_per_second) for one in curve.levels] == [40, 80, 160]


async def test_a_storage_reading_while_busy_is_thrown_away_and_taken_again() -> None:
    reader = Reader({1: 10.0, 2: 20.0})
    answers = iter([False, True])
    curve = await selftest.measure_storage(
        a_store(),
        levels=(1, 2),
        read_level=reader,
        files=[Path(f"f{i}") for i in range(20)],
        busy=lambda: next(answers, False),
    )
    assert curve.chosen == 2
    assert any(one.busy for one in curve.levels)


async def test_a_disk_and_on_windows_a_share_are_read_past_the_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[bool] = []

    async def read_level(
        files: list[Path], *, at_once: int, salt: int, uncached: bool, whole: bool = False
    ) -> selftest.StorageLevel:
        asked.append(uncached)
        return a_storage_level(at_once, 10.0)

    monkeypatch.setattr(selftest, "_read_level", read_level)
    files = [Path(f"f{i}") for i in range(4)]
    for remote in (False, True):
        one = selftest.StorageToMeasure(storage="s", label="x", remote=remote, roots=())
        await selftest.measure_storage(one, levels=(1,), files=files)
        assert set(asked) == {True if not remote else selftest.UNCACHED_ON_SHARES}
        asked.clear()


async def test_small_files_are_read_whole_at_the_readers_chosen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = Reader({1: 40.0, 2: 75.0, 4: 30.0, 8: 20.0, 16: 20.0})
    large = [Path(f"f{i}") for i in range(20)]
    small = [Path(f"p{i}") for i in range(5)]
    monkeypatch.setattr(
        selftest, "walk_sample", lambda roots: selftest.Walked(large, small, 25, 0.5)
    )
    curve = await selftest.measure_storage(a_store(), read_level=reader)
    assert curve.chosen == 2
    assert reader.whole == [(2, 5)]
    assert curve.small is not None and curve.small.at_once == 2
    assert curve.listed_per_second == 50.0
    assert curve.ceiling == 75.0


def test_the_places_of_one_file_never_repeat_from_one_salt_to_the_next() -> None:
    size = 200 << 20
    seen = [tuple(selftest._places(size, salt)) for salt in range(500)]
    assert len(set(seen)) == len(seen)


def test_an_encode_batch_is_sized_in_frames_to_last_about_a_unit_here() -> None:
    """The first batch takes a fixed few frames; each after is sized from what a frame took at
    that width, or at the nearest narrower one with the extra encodes sharing the cores, and kept
    between the fewest and a whole clip."""
    run = selftest._EncodeRun(
        run_one=lambda *_a: None,  # type: ignore[arg-type]
        source=Path("s"),
        workspace=Path("w"),
        settings=None,  # type: ignore[arg-type]
        readings=None,  # type: ignore[arg-type]
        clock=lambda: 0.0,
        cores=8,
        say=lambda _m: None,
    )
    assert run.frames_for(1) == selftest.ENCODE_FIRST_FRAMES
    run.frame_seconds[1] = 0.01
    assert run.frames_for(1) == round(selftest.ENCODE_UNIT_SECONDS / 0.01)
    shared = 0.01 * 16 * selftest.THREADS_PER_ENCODE / 8
    assert run.frames_for(16) == round(selftest.ENCODE_UNIT_SECONDS / shared)
    run.frame_seconds[1] = 10.0
    assert run.frames_for(1) == selftest.ENCODE_FEWEST_FRAMES
    run.frame_seconds[1] = 1e-6
    assert run.frames_for(1) == selftest.CLIP_FRAMES


async def test_a_slow_device_reads_the_same_widths_on_short_batches(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A device twenty times slower: every batch is a few frames, not a whole clip, so a reading
    lasts about the same time here as on a fast one, and the choice holds."""
    shaped = Shaped(lambda width: SHAPES["peaks at 4"](width)[0] / 20)
    measured = await measured_by(shaped, tmp_path, settings, monkeypatch, levels=(1, 2, 4, 8))
    assert measured.chosen == 4 and measured.sure, measured.why
    assert shaped.frames[0] == selftest.ENCODE_FIRST_FRAMES
    assert all(0 < one < selftest.CLIP_FRAMES for one in shaped.frames)


def test_only_a_local_drive_measured_worse_wider_is_capped() -> None:
    """A spinning disk reads less with four readers than with two: capped at two. A drive that
    only stops gaining is not capped, and a share's number is the share's own rule."""

    def drive(*speeds: float, key: str = "D:\\", remote: bool = False) -> selftest.StorageCurve:
        levels = tuple(a_storage_level(at, mb) for at, mb in zip((1, 2, 4), speeds, strict=True))
        return selftest.StorageCurve(storage=key, label=key, remote=remote, levels=levels)

    spinning = drive(90, 120, 60)
    flat = drive(900, 1000, 1000, key="E:\\")
    share = drive(40, 60, 30, key="\\\\nas\\a\\", remote=True)
    assert spinning.worse_wider and not flat.worse_wider
    kept = rates.MachineRates(
        profile="p",
        measured_at=1,
        decode_fps=None,
        seek_seconds=None,
        measurement=Measurement(cores=8, storages=(spinning, flat, share)),
    )
    assert kept.local_limits() == {"D:\\": 2}


def test_the_card_reads_no_wider_than_this_device_has_threads() -> None:
    from sift.slices.performance import measure_encoder

    assert measure_encoder.planned_previews(16, (1, 2, 4, 8)) == (1, 2, 4, 8)
    assert measure_encoder.planned_previews(4, (1, 2, 4, 8)) == (1, 2, 4)
    assert measure_encoder.planned_previews(0, (2, 4)) == (2,), "never none"


# --- the sample mirrors the library -------------------------------------------------------------


def _seen(name: str, size: int, folder: str = "f") -> selftest_reads.Seen:

    return selftest_reads.Seen(Path(folder) / name, size, Path(name).suffix, folder)


def test_a_lopsided_folder_gives_no_lopsided_sample(tmp_path: Path) -> None:
    """A folder of five hundred phone photos beside a few folders of PNG, WebP and HEIC: the walk
    takes a bounded part of any one folder, and the sample holds every format, from every folder."""

    dump = tmp_path / "phone"
    dump.mkdir()
    for index in range(500):
        (dump / f"IMG_{index:04d}.jpg").write_bytes(b"x" * 900)
    for folder, suffix in (("art", ".png"), ("web", ".webp"), ("iphone", ".heic")):
        (tmp_path / folder).mkdir()
        for index in range(12):
            (tmp_path / folder / f"{index}{suffix}").write_bytes(b"x" * (300 + 40 * index))
    seen, looked = selftest_reads.walk_folders([tmp_path], per_folder=40)
    assert looked <= 4 + 40 + 3 * 12
    sample = selftest_reads.mirrored(seen, 16)
    suffixes = [path.suffix for path in sample]
    assert {".jpg", ".png", ".webp", ".heic"} <= set(suffixes)
    assert suffixes.count(".jpg") <= len(sample) // 2, suffixes
    assert len({path.parent.name for path in sample}) == 4


def test_the_sample_keeps_the_library_s_mix_and_sizes_in_their_shares() -> None:

    files = [_seen(f"a{n}.jpg", 3_000_000, f"y{n % 5}") for n in range(60)]
    files += [_seen(f"b{n}.jpg", 200_000, f"y{n % 5}") for n in range(20)]
    files += [_seen(f"c{n}.png", 3_000_000) for n in range(15)]
    files += [_seen(f"d{n}.heic", 2_000_000) for n in range(5)]
    sample = selftest_reads.mirrored(files, 20)
    assert len(sample) == 20 and len(set(sample)) == 20
    big = [path for path in sample if path.name.startswith("a")]
    small = [path for path in sample if path.name.startswith("b")]
    assert len(big) > len(small) >= 3, "each size in its share, not one size"
    assert sum(path.suffix == ".png" for path in sample) >= 2
    assert any(path.suffix == ".heic" for path in sample)
    folders = [path.parent.name for path in big]
    assert len(set(folders)) == 5, "from every folder"
    assert (
        max(folders.count(name) for name in set(folders))
        - min(folders.count(name) for name in set(folders))
        <= 1
    ), "taken from each folder in turn"
    assert selftest_reads.mirrored(files[:3], 10) == selftest_reads.mirrored(files[:3], 3)
    assert selftest_reads.mirrored([], 5) == []


def test_more_kinds_than_room_takes_the_commonest_kinds() -> None:

    files = [
        _seen(f"{n}.{kind}", 1000)
        for kind, n_of in (("jpg", 9), ("png", 5), ("gif", 1))
        for n in range(n_of)
    ]
    sample = selftest_reads.mirrored(files, 2)
    assert sorted(path.suffix for path in sample) == [".jpg", ".png"]


def test_the_walk_stops_on_its_time_on_a_slow_share(tmp_path: Path) -> None:

    for folder in range(5):
        (tmp_path / str(folder)).mkdir()
        (tmp_path / str(folder) / "a.jpg").write_bytes(b"x")
    ticks = iter(range(100))
    seen, _ = selftest_reads.walk_folders([tmp_path], seconds=2.5, clock=lambda: next(ticks))
    assert len(seen) < 5, "a listing past its seconds is not started"


# --- photos inside archives ---------------------------------------------------------------------


def _zip_of(path: Path, photos: int, *, size: int = 2048) -> Path:
    import zipfile

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as made:
        for index in range(photos):
            made.writestr(f"shoot/{index:03d}.jpg", bytes([index % 251]) * size)
        made.writestr("readme.txt", "x")
    return path


def test_photos_inside_archives_are_sampled_in_their_share_and_read_as_the_passes_read_them(
    tmp_path: Path,
) -> None:
    """Two archives of forty photos beside ten loose ones: about eight in nine of the photos are
    inside archives, and the sample holds them in that share, from both archives."""
    loose = tmp_path / "loose"
    loose.mkdir()
    for index in range(10):
        (loose / f"{index}.jpg").write_bytes(b"x" * selftest.SMALL_FLOOR_BYTES)
    _zip_of(tmp_path / "2019.zip", 40)
    (tmp_path / "later").mkdir()
    _zip_of(tmp_path / "later" / "2020.zip", 40)

    walked = selftest.walk_sample([tmp_path], small_wanted=18)

    inside = [one for one in walked.small if isinstance(one, selftest_reads.InArchive)]
    assert walked.archived_share is not None and 0.85 < walked.archived_share < 0.92
    assert len(walked.small) == 18 and len(inside) == 16
    assert {one.archive.name for one in inside} == {"2019.zip", "2020.zip"}
    assert selftest_reads.read_photo(inside[0], salt=0) == inside[0].size == 2048


def test_no_archive_leaves_the_photos_as_they_were_and_says_nothing(tmp_path: Path) -> None:
    for index in range(4):
        (tmp_path / f"{index}.jpg").write_bytes(b"x" * selftest.SMALL_FLOOR_BYTES)
    walked = selftest.walk_sample([tmp_path], small_wanted=3)
    assert walked.archived_share is None and len(walked.small) == 3
    curve = selftest.StorageCurve(storage="D:\\", label="D", remote=False)
    assert curve.archives_said() == []


def test_an_archive_sift_refuses_is_passed_over_and_a_broken_pull_is_a_failed_read(
    tmp_path: Path,
) -> None:
    (tmp_path / "broken.zip").write_bytes(b"not a zip at all")
    good = _zip_of(tmp_path / "good.zip", 3)
    loose, inside, each = selftest_reads.photos_in_archives(
        [
            selftest_reads.Seen(tmp_path / "broken.zip", 16, ".zip", str(tmp_path)),
            selftest_reads.Seen(good, good.stat().st_size, ".zip", str(tmp_path)),
        ]
    )
    assert each == 3 and len(loose) == 3 and len(inside) == 3
    missing = selftest_reads.InArchive(good, "shoot/none.jpg", 10)
    with pytest.raises(OSError):
        selftest_reads.read_photo(missing, salt=0)


async def test_the_chosen_readers_are_checked_on_photos_inside_archives(tmp_path: Path) -> None:
    """Half the archived photos at the chosen width and half at half of it; the result says
    whether the chosen number serves them too."""
    from sift.slices.performance.budget import Deadline

    read: list[tuple[int, int]] = []

    async def run_level(files: list[object], *, at_once: int, **_: object) -> selftest.StorageLevel:
        read.append((len(files), at_once))
        seconds = 1.0 if at_once == 8 else 2.0
        return selftest.StorageLevel(
            at_once=at_once, seconds=seconds, bytes_read=1, seeks=len(files)
        )

    photos = [selftest_reads.InArchive(tmp_path / "a.zip", f"{n}.jpg", 1) for n in range(10)]
    held = await selftest_photos.archives_hold(photos, 8, run_level, Deadline("storage", 1e9))
    assert read == [(5, 8), (5, 4)]
    assert held == (8, 5.0, 4, 2.5)
    curve = selftest.StorageCurve(
        storage="\\\\nas\\photos\\", label="NAS", remote=True, archived_share=0.61, archives_at=held
    )
    said = curve.archives_said()
    assert "61%" in said[0] and said[1].endswith("so 8 suits those photos too.")
    worse = replace(curve, archives_at=(8, 2.0, 4, 3.0))
    assert "fewer would suit those photos better" in worse.archives_said()[1]
