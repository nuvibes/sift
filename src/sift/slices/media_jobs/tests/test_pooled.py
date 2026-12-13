# SPDX-License-Identifier: AGPL-3.0-or-later
"""The read and each pass after it at its own measured pace, a pass taking its share of the read's
workers once the read ends, "Measuring." before either, a floor while a walk counts or a kind is
unpriced, held steady, a stopped row said, each kept."""

from __future__ import annotations

import importlib
import time
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

import sift.kernel.jobs.ledger as ledger_module

# The `ran` event lands in the workbench's table.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Database
from sift.kernel.jobs import time_left
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.time_left import ANY_KIND, MEASURING, RATIO, Steady
from sift.slices.media_jobs import pooled
from sift.slices.media_jobs.activity_wire import FamilyOfWork, KindOfWork, PartOfWork
from sift.slices.media_jobs.pooled import STALLED, priced_together
from sift.testing.logs import uncached_log

FAMILIES = {"probe": Family.SCAN, "thumbnail": Family.GENERATE}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pooled, "_STEADY", Steady())
    # The said lines are read through `capture_logs`, which misses a logger an earlier test used.
    uncached_log(monkeypatch, ledger_module)


async def _book(temp_db: Database, **paces: float) -> Ledger:
    """Ten pictures read at 2 s and ten made at 1 s, then ten minutes of work due for each family
    named, at that many worker seconds a second."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=FAMILIES)
    for job_type, ms in (("probe", 2000), ("thumbnail", 1000)):
        book.started(job_type)
        for _ in range(10):
            book.finished(job_type, duration_ms=ms, ok=True, media_type="image")
    book._throughput.clear()
    clock = time.monotonic()
    for name, pace in paces.items():
        throughput = book.throughput(Family(name))
        for minute in range(10):
            at = clock - 60.0 * (9 - minute)
            for _tick in range(4):
                throughput.busy(at, 15.0)
            throughput.done(at, 10, 0, 60 * pace)
    return book


def _row(label: str, types: list[str], waiting: int, **more: Any) -> FamilyOfWork:
    return FamilyOfWork(label=label, types=types, waiting=waiting, task=None, **more)


def _answer(**generate: Any) -> dict[str, FamilyOfWork]:
    return {
        "scan": _row("Scan", ["probe", "scan"], 100, outstanding=4, running=4),
        "generate": _row(
            "Generate", ["thumbnail"], 100, **{"outstanding": 4, "running": 4, **generate}
        ),
    }


WORK = {
    "probe": KindOfWork(done=10, outstanding=4, failed=0, waiting=100),
    "thumbnail": KindOfWork(done=10, outstanding=4, failed=0, waiting=100),
    "scan": KindOfWork(done=0, outstanding=1, failed=0),
}
KINDS = {"probe": {"image": 100.0}, "thumbnail": {"image": 100.0}}
NO_READ = {**WORK, "probe": KindOfWork(done=10, outstanding=0, failed=0, waiting=0)}


async def _priced_together(
    answer: dict[str, FamilyOfWork], *args: Any, **kwargs: Any
) -> dict[str, FamilyOfWork]:
    """Priced as the page prices it, and said as the page says it once every rule has run."""
    figures: dict[str, pooled.Priced] = {}
    priced = await priced_together(answer, *args, **{**kwargs, "figures": figures})
    await pooled.say(priced, args[2], figures)
    return priced


async def _said(temp_db: Database) -> list[tuple[object, ...]]:
    rows = await temp_db.fetch_all(
        "SELECT quick, slow, left, stalled FROM said_times ORDER BY slow"
    )
    return [tuple(row) for row in rows]


async def test_the_read_and_each_pass_after_it_go_at_their_own_measured_pace(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    answer = await _priced_together(_answer(), WORK, KINDS, book, 4, False)

    # 200 worker seconds of reading at 2 a second: 100 s. 100 of pictures at a half: 50 done when
    # the read ends, the other 50 at the half and the 1.5 workers neither uses: 125 s.
    assert (answer["scan"].quick_seconds, answer["scan"].slow_seconds) == (76, 130)
    assert (answer["generate"].quick_seconds, answer["generate"].slow_seconds) == (96, 162)
    assert await _said(temp_db) == [(76, 130, 100, 0), (96, 162, 100, 0)]


async def test_each_row_logs_the_figures_its_time_was_priced_from(temp_db: Database) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    with capture_logs() as logs:
        await _priced_together(_answer(done=3), WORK, KINDS, book, 4, False)
    said = {one["family"]: one for one in logs if one["event"] == "ledger.said"}
    # The read: 200 worker seconds at its 2. The pictures: 100 at their half, and of the 4 workers
    # the 1.5 neither uses go to them when it ends, all of it theirs.
    assert (said["scan"]["pace"], said["scan"]["work"], said["scan"]["freed"]) == (2.0, 200, None)
    generate = said["generate"]
    assert (generate["pace"], generate["work"], generate["freed"]) == (0.5, 100, 1.5)
    assert (generate["quick"], generate["slow"], generate["done"]) == (96, 162, 3)


async def test_what_is_said_and_scored_is_the_time_on_screen_after_the_reads_floor(
    temp_db: Database,
) -> None:
    from sift.slices.media_jobs.activity_families import not_before_the_read

    book = await _book(temp_db, scan=2.0, generate=20.0)
    figures: dict[str, pooled.Priced] = {}
    priced = await priced_together(_answer(), WORK, KINDS, book, 4, False, figures=figures)
    own = (priced["generate"].quick_seconds, priced["generate"].slow_seconds)
    shown = not_before_the_read(dict(priced))
    scan = (shown["scan"].quick_seconds, shown["scan"].slow_seconds)
    assert own < scan == (shown["generate"].quick_seconds, shown["generate"].slow_seconds)
    with capture_logs() as logs:
        await pooled.say(shown, book, figures)
    said = {
        one["family"]: (one["quick"], one["slow"]) for one in logs if one["event"] == "ledger.said"
    }
    assert said == {"scan": scan, "generate": scan}
    assert [row[:2] for row in await _said(temp_db)] == [scan, scan]


async def test_a_least_and_a_row_measuring_are_logged_and_not_scored(temp_db: Database) -> None:
    book = await _book(temp_db)
    with capture_logs() as logs:
        await _priced_together(_answer(), WORK, KINDS, book, 4, True)
    said = [one for one in logs if one["event"] == "ledger.said"]
    assert {(one["family"], one["quick"], one["at_least"]) for one in said} == {
        ("scan", None, False),
        ("generate", None, False),
    }
    assert await _said(temp_db) == []
    floors = await _book(temp_db, scan=2.0, generate=0.5)
    with capture_logs() as logs:
        await _priced_together(_answer(), WORK, KINDS, floors, 4, False, counting=True)
    assert {(one["family"], one["quick"]) for one in logs if one["event"] == "ledger.said"} == {
        ("scan", None),
        ("generate", None),
    }
    assert await _said(temp_db) == []


async def test_a_pass_with_no_pace_of_its_own_yet_is_measuring_not_priced_at_the_reads(
    temp_db: Database,
) -> None:
    # A read on a share goes at a tenth of a worker: priced at that, 100 worker seconds of
    # pictures would say hours.
    book = await _book(temp_db, scan=0.1)
    with capture_logs() as logs:
        answer = await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    generate = answer["generate"]
    assert (generate.quick_seconds, generate.slow_seconds) == (None, None)
    assert generate.time_unknown == MEASURING
    said = {one["family"]: one for one in logs if one["event"] == "ledger.said"}
    # The read's own 2,000 s go on the pass's line, the input it will be priced against.
    assert (said["generate"]["read"], said["generate"]["work"]) == (2000, 100)
    assert (said["scan"]["seconds"], said["scan"]["read"]) == (2000, 2000)
    assert await _said(temp_db) == [(1538, 2600, 100, 0)]


async def test_a_kind_nobody_priced_keeps_the_pass_calculating(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    work = {**WORK, "preview": KindOfWork(done=0, outstanding=1, failed=0, waiting=5)}
    answer = _answer()
    answer["generate"] = answer["generate"].model_copy(update={"types": ["thumbnail", "preview"]})
    priced = await _priced_together(answer, work, KINDS, book, 4, False)
    generate = priced["generate"]
    assert (generate.quick_seconds, generate.time_unknown) == (None, MEASURING)
    # The least the priced part takes is no range: it is not said, nor scored.
    assert await _said(temp_db) == [(76, 130, 100, 0)]


async def test_while_a_walk_counts_every_row_is_calculating(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    answer = await _priced_together(_answer(), WORK, KINDS, book, 4, False, counting=True)
    floors = {
        key: (row.quick_seconds, row.slow_seconds, row.time_unknown) for key, row in answer.items()
    }
    assert floors == {"scan": (None, None, MEASURING), "generate": (None, None, MEASURING)}
    assert await _said(temp_db) == []


async def test_before_the_read_has_a_pace_every_row_says_measuring(temp_db: Database) -> None:
    book = await _book(temp_db)
    answer = await _priced_together(
        _answer(quick_seconds=5, slow_seconds=9), WORK, KINDS, book, 4, True
    )
    for key in ("scan", "generate"):
        row = answer[key]
        assert (row.quick_seconds, row.slow_seconds, row.time_unknown) == (None, None, MEASURING)
    assert await _said(temp_db) == []


async def test_a_pass_with_no_read_ahead_goes_at_its_own_measured_pace_less_its_tasks_files(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, generate=0.5)
    answer = {"generate": _row("Generate", ["thumbnail"], 100, outstanding=4, running=4)}
    # 100 worker seconds at the half a worker it has been getting: 200 s, not 100 / 4.
    priced = await _priced_together(dict(answer), NO_READ, KINDS, book, 4, True)
    assert (priced["generate"].quick_seconds, priced["generate"].slow_seconds) == (153, 260)
    # Half of them waiting for their task's own run: not this pass's work.
    pooled._STEADY.forget(Family.GENERATE)
    halved = await _priced_together(
        dict(answer), NO_READ, KINDS, book, 4, True, standing={"generate": 50}
    )
    assert (halved["generate"].quick_seconds, halved["generate"].slow_seconds) == (76, 130)


async def test_a_row_the_presses_alone_describe_keeps_its_own(temp_db: Database) -> None:
    book = await _book(temp_db, scan=2.0)
    answer = await _priced_together(
        _answer(slow_seconds=9), WORK, KINDS, book, 4, False, {"generate"}
    )
    assert answer["generate"].slow_seconds == 9


async def test_a_sub_task_switched_off_leaves_the_pass_priced_by_what_runs(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, generate=0.5)
    off = PartOfWork(type="audio_fingerprint", caption="files", done=0, total=259, on=False)
    answer = {
        "generate": _row(
            "Generate",
            ["thumbnail", "audio_fingerprint"],
            100,
            outstanding=4,
            running=4,
            parts=[off],
        )
    }
    work = {
        "audio_fingerprint": KindOfWork(done=0, outstanding=0, failed=0, waiting=259),
        **NO_READ,
    }
    priced = await _priced_together(answer, work, KINDS, book, 4, True)
    assert priced["generate"].slow_seconds == 260


async def test_a_row_that_has_stopped_says_so(temp_db: Database) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    run = book.open_run(Family.SCAN)
    assert run is not None and run.last_done is not None
    run.last_done -= 200
    answer = _answer()
    answer["scan"] = answer["scan"].model_copy(update={"running": 0})

    answer = await _priced_together(answer, WORK, KINDS, book, 4, False)

    assert (answer["scan"].quick_seconds, answer["scan"].time_unknown) == (None, STALLED)
    # The read stopped: a pass is its own work at its own pace, with no floor from the read.
    assert await _said(temp_db) == [(None, None, 100, 1), (153, 260, 100, 0)]
    book._throughput.pop(Family.GENERATE)
    pooled._STEADY.forget(Family.GENERATE)
    stalled = _answer()
    stalled["scan"] = stalled["scan"].model_copy(update={"running": 0})
    alone = await _priced_together(stalled, WORK, KINDS, book, 4, False)
    assert alone["generate"].time_unknown == MEASURING


@pytest.mark.parametrize(
    "unpriced",
    [
        {"time_unknown": "659 wait for their task."},
        {"reason": "Waiting for quiet hours."},
        {"waiting": 0},
    ],
)
async def test_a_row_with_its_own_sentence_or_nothing_left_keeps_its_own(
    temp_db: Database, unpriced: dict[str, Any]
) -> None:
    book = await _book(temp_db, scan=2.0)
    answer = _answer(quick_seconds=5, slow_seconds=9)
    answer["generate"] = answer["generate"].model_copy(update=unpriced)
    answer = await _priced_together(answer, WORK, KINDS, book, 4, False)
    assert (answer["generate"].quick_seconds, answer["generate"].slow_seconds) == (5, 9)


async def test_the_shown_range_holds_until_the_figure_has_stayed_off_for_a_minute(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0)
    first = await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    halved = {**WORK, "probe": KindOfWork(done=10, outstanding=4, failed=0, waiting=50)}
    again = await _priced_together(_answer(), halved, KINDS, book, 4, False)
    shown, before = again["scan"].slow_seconds, first["scan"].slow_seconds
    assert shown is not None and before is not None and before - 1 <= shown <= before


ROUTER = importlib.import_module("sift.slices.media_jobs.activity_families")


def test_the_read_is_a_shares_only_while_its_own_reads_waited_most_of_a_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads = ROUTER.ShareWaits(ROUTER._READ_WAITS._waits)
    reads.busiest({"nas": {"remote": True, "urgent_wait_seconds": 0.0}}, 0.0)
    others = {"remote": True, "urgent_wait_seconds": 10.0, "ordinary_wait_seconds": 50.0}
    assert reads.busiest({"nas": others}, 60.0) is None, "the other work's waits are not the read's"
    assert reads.busiest({"nas": {**others, "urgent_wait_seconds": 40.0}}, 70.0) == "nas"

    monkeypatch.setattr(ROUTER.lanes, "installed", lambda: None)
    assert ROUTER._pool_bound()
    monkeypatch.setattr(ROUTER.lanes, "installed", lambda: SimpleNamespace(readings=dict))
    monkeypatch.setattr(ROUTER._READ_WAITS, "busiest", lambda *_: "nas")
    assert not ROUTER._pool_bound()
    monkeypatch.setattr(ROUTER._READ_WAITS, "busiest", lambda *_: None)
    assert ROUTER._pool_bound()


def test_a_pass_whose_files_wait_for_its_carrier_is_priced_at_the_carriers_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run over the library makes a file's faces and its watermark in one carrier's job, and
    counts the file once for each: two waiting items cost one carrier's item between them."""
    monkeypatch.setattr(pooled, "registered_product_carriers", lambda: frozenset({"identify_file"}))
    row = _row("Identify", ["identify_file", "face_scan", "watermark_read"], 10)
    work = {
        "face_scan": KindOfWork(done=0, outstanding=0, failed=0, waiting=5),
        "watermark_read": KindOfWork(done=0, outstanding=0, failed=0, waiting=5),
    }
    prices = {("identify_file", "image"): 1.5, ("identify_file", ANY_KIND): 1.5}
    found = pooled._carried_prices(prices, {Family.IDENTIFY: row}, work)
    assert found[("face_scan", "image")] == found[("watermark_read", ANY_KIND)] == 0.75
    # A type with a price of its own keeps it.
    own = {**prices, ("face_scan", ANY_KIND): 4.0}
    assert ("face_scan", "image") not in pooled._carried_prices(own, {Family.IDENTIFY: row}, work)


async def test_a_pass_still_measuring_says_how_long_until_it_has_a_time(temp_db: Database) -> None:
    # A quarter minute's work and 5 items: 105 s more for two minutes, at that pace 45 for 20.
    book = await _book(temp_db, scan=0.1)
    throughput = book.throughput(Family.GENERATE)
    throughput.busy(time.monotonic(), 15.0)
    throughput.done(time.monotonic(), 5, 0, 15.0)
    answer = await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    generate = answer["generate"]
    assert (generate.time_unknown, generate.calculating_seconds) == (MEASURING, 105)


async def test_a_count_older_than_a_runs_end_holds_the_shown_range_and_is_not_scored(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    # Half the work gone from an old count would say less: the range shown stands until it lands.
    with capture_logs() as logs:
        held = await _priced_together(_answer(), NO_READ, KINDS, book, 4, False, recount=3.0)
    assert (held["generate"].quick_seconds, held["generate"].slow_seconds) == (96, 162)
    assert held["generate"].time_unknown is None
    assert not [one for one in logs if one["event"] == "ledger.said"]
    # With no range shown yet: Calculating until the count lands.
    pooled._STEADY.forget(Family.GENERATE)
    fresh = await _priced_together(_answer(), WORK, KINDS, book, 4, False, recount=2.5)
    assert (fresh["generate"].time_unknown, fresh["generate"].calculating_seconds) == (MEASURING, 3)


def _counts(**hours: tuple[dict[str, int], float] | None) -> SimpleNamespace:
    """A ledger whose types' files finished are these, by the hour back they end at."""

    def done_by_type(
        _family: Family, _within: float, ending: float = 0.0
    ) -> tuple[dict[str, int], float] | None:
        return hours.get(f"h{round(ending / 3600)}")

    return SimpleNamespace(done_by_type=done_by_type)


def test_a_pass_with_workers_to_spare_ends_with_its_slowest_type_at_its_own_pace() -> None:
    book = _counts(h0=({"face_scan": 10, "watermark_read": 100}, 600.0))
    left = {"face_scan": 100.0, "watermark_read": 100.0, "sprite": 5.0}
    # The faces at ten files in ten minutes take 6,000 s; a type that finished none is not timed.
    assert pooled._slowest(book, Family.IDENTIFY, left, 60.0) == (6000.0, "face_scan")  # type: ignore[arg-type]
    short = _counts(h0=({"face_scan": 10}, 300.0))
    assert pooled._slowest(short, Family.IDENTIFY, left, 60.0) == (0.0, None)  # type: ignore[arg-type]
    assert pooled._slowest(_counts(), Family.IDENTIFY, left, 60.0) == (0.0, None)  # type: ignore[arg-type]


def test_a_types_range_reaches_as_far_as_its_pace_moved_hour_to_hour() -> None:
    hour = 3600.0
    swung = _counts(h0=({"t": 300}, hour), h1=({"t": 200}, hour), h2=({"t": 200}, hour))
    assert pooled._swing(swung, Family.IDENTIFY, "t") == pytest.approx(1.5)  # type: ignore[arg-type]
    steady = _counts(h0=({"t": 300}, hour), h1=({"t": 290}, hour))
    assert pooled._swing(steady, Family.IDENTIFY, "t") == RATIO  # type: ignore[arg-type]
    wild = _counts(h0=({"t": 400}, hour), h1=({"t": 100}, hour))
    assert pooled._swing(wild, Family.IDENTIFY, "t") == pooled.SWING_MOST  # type: ignore[arg-type]


def test_the_pool_has_workers_to_spare_only_beyond_what_the_read_keeps_busy() -> None:
    rows = {
        Family.SCAN: _row("Scan", ["probe"], 10, running=2),
        Family.IDENTIFY: _row("Identify", ["face_scan"], 10, running=2),
    }
    assert pooled._spare(rows, 23)
    assert not pooled._spare(rows, 5), "one idle worker, and the read keeps two busy"
    assert not pooled._spare(rows, 4)


def test_the_work_left_of_a_carried_run_is_priced_over_the_minutes_its_pace_is() -> None:
    """3,600 products on 1,800 files, the newest items priced dear (2 worker seconds each, 7,200
    in all) while over the pace's own minutes the run finished 5.4 files a second at 6 worker
    seconds a second: the files at that rate, 333 s, not 7,200 / 6 = 1,200 s."""
    calls: list[tuple[int, float]] = []

    def rate(family: Family, of: int, over: float) -> SimpleNamespace:
        calls.append((of, over))
        return SimpleNamespace(per_second=5.4)

    ledger: Any = SimpleNamespace(rate=rate)
    worked = pooled._same_window(ledger, Family.IDENTIFY, 7200.0, 6.0, 1800.0)
    assert worked / 6.0 == pytest.approx(1800 / 5.4)
    # The files' rate read over the span the pace of this much work is read over.
    assert calls == [(time_left.ITEMS, time_left.rate_over(1200.0))]
    assert pooled._same_window(ledger, Family.IDENTIFY, 7200.0, 6.0, None) == 7200.0
    nothing: Any = SimpleNamespace(rate=lambda *_args: None)
    assert pooled._same_window(nothing, Family.IDENTIFY, 7200.0, 6.0, 1800.0) == 7200.0


def test_only_a_going_carriers_files_of_one_kind_are_counted_as_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = FamilyOfWork(
        label="Identify", types=["face_scan", "identify_file"], outstanding=5, task="identify"
    )
    own = {("face_scan", "image"): 1800.0, ("watermark_read", "image"): 1700.0}
    going = {"identify_file": KindOfWork(done=0, outstanding=5, failed=0)}
    monkeypatch.setattr(pooled, "registered_product_carriers", lambda: {"identify_file"})
    assert pooled._tasks_left(own, row, going) == 1800.0
    assert pooled._tasks_left(own, row, {}) is None, "no carrier going: items keep prices"
    mixed = {**own, ("face_scan", "video"): 10.0}
    assert pooled._tasks_left(mixed, row, going) is None, "two kinds keep prices by kind"
