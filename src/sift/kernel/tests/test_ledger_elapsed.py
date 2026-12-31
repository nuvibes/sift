# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run's minutes say a file of each kind takes of it: kept for the next run's price, and
fitted while it goes, without the minutes another pass's work went beside it."""

from __future__ import annotations

import json
import time
from collections import Counter
from types import SimpleNamespace

import pytest

# The `ran` event lands in the workbench's table.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Database
from sift.kernel.jobs import time_left
from sift.kernel.jobs.families import Family, products_of
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.ledger_counts import FileCount
from sift.kernel.jobs.ledger_run import STEPPED, Run
from sift.kernel.jobs.pacing import FEWEST_ITEMS, RUN_TO_RUN
from sift.kernel.jobs.run_records import TOOK

VIDEO, IMAGE = ("thumbnail", "video"), ("thumbnail", "image")
FAMILIES = {"thumbnail": Family.GENERATE, "face_scan": Family.IDENTIFY}
#: Worker seconds an item: they say a video costs twenty pictures, and it takes thirty's time.
PRICES = {VIDEO: 1.0, IMAGE: 0.05}
#: Videos and pictures a minute, a video taking 1.5 s of it and a picture 0.05 s.
MIX = ((30, 300), (10, 900), (36, 120), (20, 600), (4, 1080), (24, 480))


@pytest.fixture
async def ledger(temp_db: Database) -> Ledger:
    await temp_db.initialize_schema()
    return Ledger(temp_db, families_of=FAMILIES)


def _opened(
    ledger: Ledger, minutes: int, *, slowed: range = range(0), paused: range = range(0)
) -> Run:
    """An open run of these whole minutes: those `slowed` with another pass's work beside them, at
    a third of the pace, and those `paused` with work due and nothing worked."""
    run = ledger.started("thumbnail")
    run.began = time.monotonic() - 60.0 * minutes - 1
    for index in range(minutes):
        videos, pictures = MIX[index % len(MIX)]
        if index in paused:
            run.minutes.append((index, Counter(), [0.0, 60.0, 0.0, 0.0]))
            continue
        if index in slowed:
            videos, pictures = videos // 3, pictures // 3
        done = Counter({VIDEO: videos, IMAGE: pictures})
        run.minutes.append((index, done, [0.0, 60.0, 60.0 if index in slowed else 0.0, 1.0]))
        for (_type, kind), n in done.items():
            counted = run.files.setdefault(kind, FileCount())
            counted.n += n
            counted.ms += n * PRICES[("thumbnail", kind)] * 1000
    # The minute still going.
    run.minutes.append((minutes, Counter(), [0.0, 1.0, 0.0, 0.0]))
    return run


def _as_made(video: float, picture: float) -> bool:
    """Whether these are what a video and a picture take, not the 1.2 s and 0.06 s that their
    worker seconds at the run's pace would say."""
    return video == pytest.approx(1.5, rel=0.1) and picture == pytest.approx(0.05, rel=0.1)


def test_a_run_says_what_a_file_of_each_kind_took_of_it(ledger: Ledger) -> None:
    took = _opened(ledger, 180).took_each()
    assert _as_made(took["video"], took["image"]), took


def test_minutes_beside_another_pass_or_paused_are_not_what_a_file_took(ledger: Ledger) -> None:
    took = _opened(ledger, 240, slowed=range(40), paused=range(50, 80)).took_each()
    assert _as_made(took["video"], took["image"]), took


def test_a_run_with_too_few_minutes_alone_is_read_whole_and_a_short_one_not_at_all(
    ledger: Ledger,
) -> None:
    run = _opened(ledger, 30, slowed=range(20))
    assert run.took_each()["video"] > 1.5, "slowed for most of it, and nothing better to say"
    del ledger._open[Family.GENERATE]
    assert _opened(ledger, 9).took_each() == {}


def test_a_job_marks_every_minute_it_was_worked_in(ledger: Ledger) -> None:
    run = _opened(ledger, 6, paused=range(6))
    ledger.finished("thumbnail", duration_ms=150_000, ok=True, media_type="video")
    assert [one[2][3] for one in run.minutes] == [0, 0, 0, 1, 1, 1, 1]


async def test_only_seconds_another_long_pass_had_work_due_are_beside(ledger: Ledger) -> None:
    run = ledger.started("thumbnail")
    for due in ({"thumbnail": 1}, {"thumbnail": 1, "face_scan": 1}, {"thumbnail": 1, "backup": 1}):
        ledger._ticked = time.monotonic() - 10
        await ledger.settle(due, settings={})
    _index, _done, seconds = run.minutes[-1]
    assert seconds[1] == pytest.approx(30, abs=1)
    assert seconds[2] == pytest.approx(10, abs=1)


def test_a_pass_by_itself_again_is_not_priced_by_its_minutes_beside_another(
    ledger: Ledger,
) -> None:
    _opened(ledger, 180, slowed=range(60))
    found = ledger.fitted(Family.GENERATE, PRICES, 9000.0)
    assert found is not None
    assert _as_made(found.elapsed[VIDEO], found.elapsed[IMAGE]), found
    # The other still going: its minutes are what this one goes at now.
    del ledger._open[Family.GENERATE]
    _opened(ledger, 100, slowed=range(40, 100))
    found = ledger.fitted(Family.GENERATE, PRICES)
    assert found is not None and found.elapsed[IMAGE] > 0.1


def test_hours_of_other_mixes_at_one_pace_are_alike(ledger: Ledger) -> None:
    assert ledger.hours_explained(Family.GENERATE, "thumbnail", PRICES, 6) == []
    _opened(ledger, 240, slowed=range(120))
    hours = ledger.hours_explained(Family.GENERATE, "thumbnail", PRICES, 6)
    # Back to where the other pass ended: the pace moved there for that.
    assert hours == pytest.approx([1.0, 1.0], rel=0.05)
    assert ledger.hours_explained(Family.GENERATE, "another", PRICES, 6) == []


async def _kept(database: Database, files: dict[str, dict[str, int]], started: int) -> None:
    items = sum(one["n"] for one in files.values())
    await database.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_done,"
        " worker_ms, files) VALUES (?, 'generate', ?, ?, ?, ?, ?, ?)",
        (f"run-{started}", started, started + 900, started + 900, items, 1, json.dumps(files)),
    )


async def test_a_pass_is_priced_from_the_newest_run_big_enough_to_say(
    ledger: Ledger, temp_db: Database
) -> None:
    def files(n: int, took: int) -> dict[str, dict[str, int]]:
        return {"image": {"n": n, "bytes": 0, "ms": 1000 * n, TOOK: took}}

    async def said(at_once: int, kinds: dict[str, float]) -> tuple[int, int] | None:
        found = await ledger.estimate(
            Family.GENERATE, ["thumbnail"], left=100, at_once=at_once, kinds=kinds
        )
        return None if found is None else (found.quick_seconds, found.slow_seconds)

    await _kept(temp_db, files(200, 2_000_000), 1000)
    await _kept(temp_db, files(FEWEST_ITEMS, 9_000_000), 2000)
    await _kept(temp_db, files(FEWEST_ITEMS - 1, 7_000_000), 3000)
    two = (int(200 / RUN_TO_RUN), int(200 * RUN_TO_RUN))
    nine = (int(900 / RUN_TO_RUN), int(900 * RUN_TO_RUN))
    for _read in ("the runs", "the kept prices"):
        assert await said(20, {"image": 1}) == two, "too few files to fill twenty workers"
        assert await said(10, {"image": 1}) == nine
        assert await said(20, {"image": 1, "video": 1}) is None, "nothing priced a video"
        await ledger.settle({}, settings={})
    # Never sooner than its work over the workers there are now.
    assert await said(1, {"image": 1}) == nine
    await _kept(temp_db, files(200, 1000), 4000)
    await ledger._keep_prices(Family.GENERATE)
    assert await said(10, {"image": 1}) == (int(10 / RUN_TO_RUN), int(10 * RUN_TO_RUN))


async def test_a_run_ending_keeps_what_its_files_took(ledger: Ledger, temp_db: Database) -> None:
    run = _opened(ledger, 180)
    run.stopped = True
    await ledger.settle({}, settings={})
    kept = await ledger.get(run.id)
    assert kept is not None
    assert kept.files["video"][TOOK] == pytest.approx(1_500_000, rel=0.1)
    assert set(kept.files["image"]) == {"n", "bytes", "ms", TOOK}
    # A run too short to say keeps the figures it always has.
    short = _opened(ledger, 5)
    short.stopped = True
    await ledger.settle({}, settings={})
    kept = await ledger.get(short.id)
    assert kept is not None and set(kept.files["image"]) == {"n", "bytes", "ms"}


def test_a_minute_nothing_was_done_in_is_no_hour(ledger: Ledger) -> None:
    _opened(ledger, 60, paused=range(60))
    assert ledger.fitted(Family.GENERATE, PRICES) is None
    assert time_left.FIT_HELD <= time_left.FIT_FEWEST


def test_the_hours_end_where_the_run_began(ledger: Ledger) -> None:
    _opened(ledger, 120)
    hours = ledger.hours_explained(Family.GENERATE, "thumbnail", PRICES, 6)
    assert hours == pytest.approx([1.0, 1.0], rel=0.05)


def test_the_hours_end_at_one_paused_or_spent_on_another_type(ledger: Ledger) -> None:
    assert ledger._done(Family.GENERATE, 3600.0) is None, "no run"
    run = _opened(ledger, 180, paused=range(120, 180))
    assert ledger.hours_explained(Family.GENERATE, "thumbnail", PRICES, 6) == []
    for minute in list(run.minutes)[120:]:
        minute[2][STEPPED] = 0.0
        minute[1].clear()
        minute[1]["preview", "video"] = 20
    prices = {**PRICES, ("preview", "video"): 3.0}
    assert ledger.hours_explained(Family.GENERATE, "thumbnail", prices, 6) == []
    assert len(ledger.hours_explained(Family.GENERATE, "preview", prices, 6)) == 1


def test_a_pass_beside_another_says_how_much_faster_it_goes_by_itself(ledger: Ledger) -> None:
    assert ledger.quicker_alone(Family.GENERATE, PRICES) is None, "no run"
    _opened(ledger, 100, slowed=range(40, 100))
    assert ledger.quicker_alone(Family.GENERATE, PRICES) == pytest.approx(3.0, rel=0.1)
    del ledger._open[Family.GENERATE]
    _opened(ledger, 100, slowed=range(60))
    assert ledger.quicker_alone(Family.GENERATE, PRICES) is None, "by itself again"
    # Beside it from its first minute: nothing says what its files take alone.
    del ledger._open[Family.GENERATE]
    _opened(ledger, 40, slowed=range(40))
    assert ledger.quicker_alone(Family.GENERATE, PRICES) is None


def test_only_a_type_with_every_kind_priced_and_minutes_enough_is_timed(ledger: Ledger) -> None:
    def seconds(left: dict[tuple[str, str], float]) -> dict[str, float]:
        return ledger.type_seconds(Family.GENERATE, left, PRICES, 600.0)

    left = {VIDEO: 10.0, IMAGE: 100.0, ("preview", "video"): 5.0}
    run = _opened(ledger, 9)
    assert seconds(left) == {}, "nine minutes say too little"
    del ledger._open[run.family]
    _opened(ledger, 180)
    assert seconds(left) == {"thumbnail": pytest.approx(20.0, rel=0.1)}, "no preview was made"
    assert seconds({**left, ("thumbnail", "gif"): 1.0}) == {}, "nothing priced a gif"


def test_a_type_is_timed_by_what_it_did_over_the_whole_span_asked_for(ledger: Ledger) -> None:
    """Fifty minutes at one pace, then ten at half of it: the hour says neither pace, and the
    newest minutes alone say the slower."""
    run = _opened(ledger, 60)
    for index, minute in enumerate(list(run.minutes)[:60]):
        minute[1].clear()
        minute[1][IMAGE] = 1200 if index < 50 else 600

    def over(seconds: float) -> float:
        return ledger.type_seconds(Family.GENERATE, {IMAGE: 1000.0}, PRICES, seconds)["thumbnail"]

    assert over(3600.0) == pytest.approx(1000 * 3600 / (50 * 1200 + 10 * 600), rel=0.02)
    assert over(600.0) == pytest.approx(1000 * 600 / (10 * 600), rel=0.02)


async def test_a_pass_whose_products_another_makes_reads_that_ones_run(ledger: Ledger) -> None:
    run = ledger.started("thumbnail")
    assert ledger.run_making(Family.IDENTIFY) is None
    run.spans[products_of(Family.IDENTIFY)[0]] = (1, 2)
    assert ledger.run_making(Family.IDENTIFY) is run


async def test_the_kinds_a_pass_finished_are_none_before_it_has_run(ledger: Ledger) -> None:
    assert ledger.kinds_done(Family.GENERATE) == {}
    ledger._throughput[Family.GENERATE] = one = time_left.Throughput()
    one.done(time.monotonic(), items=1, tasks=1, kind="video")
    assert ledger.kinds_done(Family.GENERATE) == {"video": 1.0}


async def test_a_press_with_a_kind_nothing_has_priced_says_no_time_left(ledger: Ledger) -> None:
    priced = time_left.task_of("thumbnail", ["previews"])
    never = time_left.task_of("thumbnail", ["sprites"])
    for _ in range(time_left.FEWEST_PRICED):
        ledger._tasks.done(priced, time.monotonic(), 1.0)
    assert await ledger._of_tasks({priced: 5, never: 500}, 505, 1, time.time()) is None


async def test_a_run_a_press_ended_while_it_was_read_is_not_settled_again(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = ledger.started("thumbnail")
    settled: list[Run] = []

    async def ended_meanwhile(_read: object) -> None:
        ledger._open.pop(Family.GENERATE, None)

    async def settle(one: Run, *_rest: object) -> None:
        settled.append(one)

    monkeypatch.setattr(run, "done", SimpleNamespace(ask=ended_meanwhile))
    monkeypatch.setattr(ledger, "_settle_run", settle)
    await ledger.settle({"thumbnail": 1}, settings={})
    assert settled == []
