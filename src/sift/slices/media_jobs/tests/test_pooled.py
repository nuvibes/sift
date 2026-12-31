# SPDX-License-Identifier: AGPL-3.0-or-later
"""The read and each pass after it at its own measured pace, a pass taking its share of the read's
workers once the read ends, "Measuring." before either, a floor while a walk counts or a kind is
unpriced, held steady, a stopped row said, each kept."""

from __future__ import annotations

import importlib
import time
from collections import Counter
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
from sift.slices.media_jobs.activity_wire import KindOfWork, PartOfWork
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.pooled import STALLED, priced_together
from sift.slices.media_jobs.work_coming import less_standing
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
        await _priced_together(_answer(), WORK, KINDS, floors, 4, False, counting=FAMILIES.values())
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
    # Nothing of its own has finished: it waits for its first files, with no clock.
    assert generate.time_unknown == pooled.FIRST_FILES
    said = {one["family"]: one for one in logs if one["event"] == "ledger.said"}
    # The read's own 2,000 s go on the pass's line, the input it will be priced against.
    assert (said["generate"]["read"], said["generate"]["work"]) == (2000, 100)
    assert (said["scan"]["seconds"], said["scan"]["read"]) == (2000, 2000)
    assert await _said(temp_db) == [(1538, 2600, 100, 0)]


async def test_a_kind_nobody_priced_keeps_the_pass_calculating(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    work = {**WORK, "preview": KindOfWork(done=0, outstanding=1, failed=0, waiting=50)}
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
    answer = await _priced_together(
        _answer(), WORK, KINDS, book, 4, False, counting=FAMILIES.values()
    )
    floors = {
        key: (row.quick_seconds, row.slow_seconds, row.time_unknown) for key, row in answer.items()
    }
    assert floors == {"scan": (None, None, MEASURING), "generate": (None, None, MEASURING)}
    assert await _said(temp_db) == []


async def test_a_folder_read_before_and_listed_again_leaves_a_pass_the_range_it_had(
    temp_db: Database,
) -> None:
    book = await _book(temp_db, scan=2.0, generate=0.5)
    at_rest = await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    for one in (Family.SCAN, Family.GENERATE):
        pooled._STEADY.forget(one)

    listing = await _priced_together(_answer(), WORK, KINDS, book, 4, False, counting=[Family.SCAN])

    said = listing["generate"]
    assert said.quick_seconds is not None and said.time_unknown is None
    assert said.quick_seconds == at_rest["generate"].quick_seconds
    assert (listing["scan"].quick_seconds, listing["scan"].time_unknown) == (None, MEASURING)


async def test_before_the_read_has_a_pace_every_row_says_measuring(temp_db: Database) -> None:
    book = await _book(temp_db)
    answer = await _priced_together(
        _answer(quick_seconds=5, slow_seconds=9), WORK, KINDS, book, 4, True
    )
    for key in ("scan", "generate"):
        row = answer[key]
        assert (row.quick_seconds, row.slow_seconds, row.time_unknown) == (
            None,
            None,
            pooled.FIRST_FILES,
        )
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
    work, kinds = less_standing(NO_READ, KINDS, {"thumbnail": 50}, {"thumbnail": {"image": 50.0}})
    halved = await _priced_together(dict(answer), work, kinds, book, 4, True)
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
    assert alone["generate"].time_unknown == pooled.FIRST_FILES


async def test_a_pass_with_nothing_to_do_or_behind_others_is_no_stall(temp_db: Database) -> None:
    """A rescan that found nothing has no files waiting: it is not said, nor scored, to stall. A
    pass whose turn others' tasks hold keeps its range; alone, the same gap is a stall."""
    book = await _book(temp_db, scan=2.0, generate=0.5)
    for family in (Family.SCAN, Family.GENERATE):
        run = book.open_run(family)
        assert run is not None and run.last_done is not None
        run.last_done -= 200
    answer = _answer()
    answer["scan"] = answer["scan"].model_copy(update={"running": 0, "waiting": 0})
    answer["generate"] = answer["generate"].model_copy(update={"running": 0})
    answer["identify"] = _row("Identify", ["facing"], 50, outstanding=6, running=6)
    answer = await _priced_together(answer, WORK, KINDS, book, 6, False)
    assert answer["scan"].time_unknown != STALLED
    assert answer["generate"].time_unknown != STALLED
    alone = _answer()
    alone["generate"] = alone["generate"].model_copy(update={"running": 0})
    alone["scan"] = alone["scan"].model_copy(update={"running": 0, "waiting": 0})
    alone = await _priced_together(alone, WORK, KINDS, book, 6, False)
    assert alone["generate"].time_unknown == STALLED


@pytest.mark.parametrize(
    "unpriced",
    [
        {"time_unknown": "659 wait until their own task runs."},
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


ROUTER = importlib.import_module("sift.slices.media_jobs.share_pace")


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
    # Not while the carrier has work going, which is what makes the files waiting.
    going = {**work, "identify_file": KindOfWork(done=0, outstanding=2, failed=0)}
    found = pooled._carried_prices(own, {Family.IDENTIFY: row}, going)
    assert found[("face_scan", "image")] == found[("watermark_read", "image")] == 0.75


def test_a_run_costs_a_carriers_item_for_each_file_of_the_type_most_files_lack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hundred files lack their faces and a quarter of them the watermark read too: the run
    reads a hundred files, so the two types together cost a hundred of its items."""
    monkeypatch.setattr(pooled, "registered_product_carriers", lambda: frozenset({"identify_file"}))
    row = _row("Identify", ["identify_file", "face_scan", "watermark_read"], 125)
    files = {"face_scan": 100, "watermark_read": 25}
    work = {
        "identify_file": KindOfWork(done=0, outstanding=2, failed=0),
        **{one: KindOfWork(done=0, outstanding=0, failed=0, waiting=n) for one, n in files.items()},
    }
    prices = {("identify_file", "image"): 1.5}

    found = pooled._carried_prices(prices, {Family.IDENTIFY: row}, work)

    whole = sum(n * found[(one, "image")] for one, n in files.items())
    assert whole == pytest.approx(100 * 1.5)


async def test_a_type_of_a_few_files_costs_what_its_first_did_else_its_pass_s_dearest(
    temp_db: Database,
) -> None:
    book = await _book(temp_db)
    few = {("thumbnail", "image"): 100.0, ("preview", "video"): 9.0}
    own = {Family.GENERATE: few}
    prices = book.prices()
    assert pooled._with_the_few(prices, own, book)[("preview", ANY_KIND)] == 1.0
    for ms in (4000, 8000):
        book.finished("preview", duration_ms=ms, ok=True, media_type="video")
    assert pooled._with_the_few(prices, own, book)[("preview", ANY_KIND)] == 6.0
    # Ten are enough to be priced from: they are waited for. A pass with no price at all is too.
    enough = {Family.GENERATE: {**few, ("preview", "video"): 10.0}}
    assert pooled._with_the_few(prices, enough, book) == prices
    assert pooled._with_the_few({}, own, book) == {}


def test_files_waiting_for_their_task_come_off_their_own_type_and_leave_the_arriving_mix() -> None:
    work, kinds = less_standing(
        {**WORK, "preview": KindOfWork(done=0, outstanding=0, failed=0, waiting=5)},
        {**KINDS, "thumbnail": {"image": 40.0, "video": 60.0}},
        {"thumbnail": 60, "preview": 5},
        {"thumbnail": {"image": 40.0}},
    )
    assert {one: kind.waiting for one, kind in work.items()} == {
        "probe": 100,
        "thumbnail": 40,
        "scan": None,
        "preview": 0,
    }
    assert kinds == {"probe": {"image": 100.0}, "thumbnail": {"image": 40.0}, "preview": {}}


async def test_a_pass_still_measuring_says_so_with_no_clock(temp_db: Database) -> None:
    # Nothing finished yet: it waits for the first files; 5 items in a quarter minute: measuring.
    book = await _book(temp_db, scan=0.1)
    answer = await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    assert answer["generate"].time_unknown == pooled.FIRST_FILES
    throughput = book.throughput(Family.GENERATE)
    throughput.busy(time.monotonic(), 15.0)
    throughput.done(time.monotonic(), 5, 0, 15.0)
    answer = await _priced_together(_answer(), WORK, KINDS, book, 4, False)
    assert answer["generate"].time_unknown == MEASURING
    assert "calculating_seconds" not in answer["generate"].model_dump()


async def test_a_running_pass_whose_figure_drops_out_keeps_its_range(temp_db: Database) -> None:
    """Identify showed "About 3 to 6 hours", then a poll priced nothing (its rate between windows):
    the range stays, counted down, never Calculating; a pass running nothing has none to keep."""
    book = await _book(temp_db)
    now = time.monotonic()
    pooled._STEADY.show(Family.GENERATE, now, 12_000.0, 20_000.0)
    answer = _answer()
    pooled._shown(
        answer, Family.GENERATE, answer["generate"], pooled.Priced(None, False), now + 5, book
    )
    kept = answer["generate"]
    assert (kept.quick_seconds, kept.slow_seconds, kept.time_unknown) == (11_995, 19_995, None)
    idle = answer["generate"].model_copy(update={"running": 0})
    pooled._shown(answer, Family.GENERATE, idle, pooled.Priced(None, False), now + 5, book)
    assert answer["generate"].quick_seconds is None
    assert answer["generate"].time_unknown == pooled.FIRST_FILES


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
    # The words a priced row with no range says (`_calculating`), with no clock.
    said = pooled._calculating(book, Family.GENERATE)
    assert (fresh["generate"].time_unknown, fresh["generate"].no_end) == tuple(said.values())
    assert fresh["generate"].time_unknown == MEASURING


def _hours(*explained: float) -> SimpleNamespace:
    """A ledger whose run's newest hours are explained by its prices this far (`hours_explained`)."""
    return SimpleNamespace(
        hours_explained=lambda _family, _type, _prices, hours: list(explained)[:hours]
    )


def _timed(**seconds: float) -> SimpleNamespace:
    """A ledger whose types' files left take these seconds (`Ledger.type_seconds`)."""
    return SimpleNamespace(type_seconds=lambda _family, _left, _prices, _within: dict(seconds))


def test_a_pass_with_workers_to_spare_ends_with_its_slowest_type_at_its_own_pace() -> None:
    left = {("face_scan", "image"): 100.0, ("watermark_read", "image"): 100.0}
    book = _timed(face_scan=6000.0, watermark_read=600.0)
    assert pooled._slowest(book, Family.IDENTIFY, left, {}, 60.0) == (6000.0, "face_scan")  # type: ignore[arg-type]
    # A type that finished none, or too few minutes of it, is not timed.
    assert pooled._slowest(_timed(), Family.IDENTIFY, left, {}, 60.0) == (0.0, None)  # type: ignore[arg-type]
    assert pooled._slowest(_timed(), Family.IDENTIFY, {}, {}, 60.0) == (0.0, None)  # type: ignore[arg-type]


def test_only_a_pass_of_one_type_has_its_kinds_fitted() -> None:
    prices = {("a", "video"): 4.0, ("a", "image"): 1.0, ("b", "image"): 1.0}
    moved = {**prices, ("a", "video"): 8.0}
    book = SimpleNamespace(
        rate=lambda _family, _what, _within=None: SimpleNamespace(per_second=2.0),
        fitted=lambda _family, _prices, _within, _type: SimpleNamespace(prices=moved),
    )
    one = {("a", "video"): 10.0, ("a", "image"): 10.0}
    assert pooled._fitted(book, Family.IDENTIFY, one, prices) == (90.0, True)  # type: ignore[arg-type]
    # Two types make products of the same files: no minute says which took its time.
    two = {**one, ("b", "image"): 10.0}
    assert pooled._fitted(book, Family.IDENTIFY, two, prices) == (60.0, True)  # type: ignore[arg-type]


def test_a_types_range_reaches_as_far_as_its_pace_moved_hour_to_hour() -> None:
    one = {("t", "image"): 10.0, ("other", "video"): 10.0}

    def swing(*hours: float) -> float | None:
        return pooled._swing(_hours(*hours), Family.IDENTIFY, "t", one, {})  # type: ignore[arg-type]

    assert swing(1.5, 1.0, 1.0) == pytest.approx(1.5)
    assert swing(3.0, 2.9) == RATIO
    assert swing(4.0, 1.0) == pooled.SWING_MOST
    assert swing() == RATIO


def test_a_range_over_kinds_told_apart_reaches_as_far_as_its_figures_lately_missed() -> None:
    two = {("t", "image"): 10.0, ("t", "video"): 10.0}
    swing = pooled._swing(_hours(4.0, 1.0), Family.IDENTIFY, "t", two, {})  # type: ignore[arg-type]
    assert swing is None, "an hour's pace says nothing of a mix that moved"

    def reach(was: float) -> float:
        """How far a figure of 1,200 s reaches that `was` this twenty minutes ago."""
        pooled._STEADY.forget(Family.IDENTIFY)
        for now, seconds in ((0.0, was), (1200.0, 1200.0)):
            priced = pooled.Priced(seconds, False, swing=None)
            found = pooled._missed(Family.IDENTIFY, priced, now, 10)
        return found

    assert reach(3600.0) == pytest.approx(1.5)
    assert reach(2400.0) == RATIO, "right all along, and no narrower for it"
    assert reach(24000.0) == pooled.SWING_MOST
    # A pass with a swing of its own keeps it.
    own = pooled.Priced(1200.0, False, swing=1.6)
    assert pooled._missed(Family.IDENTIFY, own, 2400.0, 10) == 1.6


def test_a_pass_beside_another_is_timed_at_its_own_pace_from_the_other_s_end() -> None:
    rows = {
        Family.SEMANTIC: _row("Smart Search", ["describe"], 10, running=1),
        Family.IDENTIFY: _row("Identify", ["face_scan"], 10, running=1),
        Family.GENERATE: _row("Generate", ["thumbnail"], 10, running=0),
    }

    def after(
        semantic: float, identify: float | None, *, settled: set[Family] | None = None
    ) -> list[float | None]:
        figs = {
            Family.SEMANTIC: pooled.Priced(semantic, False),
            Family.IDENTIFY: pooled.Priced(identify, False),
            Family.GENERATE: pooled.Priced(None, False),
        }
        book: Any = SimpleNamespace(quicker_alone=lambda _family, _prices: 2.0)
        found = pooled._after_the_others(
            rows, figs, set(rows) if settled is None else settled, book, {}
        )
        return [found[one].seconds for one in (Family.SEMANTIC, Family.IDENTIFY)]

    # An hour together, and the two hours after it at twice the pace.
    assert after(10800.0, 3600.0) == [7200.0, 3600.0]
    assert after(3600.0, 10800.0) == [3600.0, 7200.0]
    # The other's end not known, or priced from its first minutes: the pace it has now.
    assert after(10800.0, None) == [10800.0, None]
    assert after(10800.0, 3600.0, settled={Family.SEMANTIC}) == [10800.0, 3600.0]
    # One more beside them whose end is not known: neither is when the pass goes alone.
    rows[Family.GENERATE] = _row("Generate", ["thumbnail"], 10, running=1)
    assert after(10800.0, 3600.0) == [10800.0, 3600.0]


def test_a_pass_of_one_type_and_several_kinds_ends_when_its_minutes_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its newest items were dear for a moment (100 s at its pace); its minutes say 40."""
    monkeypatch.setattr(pooled, "_pace", lambda _ledger, _family, _worked: 2.0)
    monkeypatch.setattr(pooled, "_swing", lambda *_rest: RATIO)
    book: Any = SimpleNamespace(type_seconds=lambda *_rest: {"t": 40.0})
    job = time_left.Import(read={}, passes={}, prices={}, workers=8)

    def seconds(left: dict[tuple[str, str], float]) -> float | None:
        priced = {Family.SEMANTIC: (200.0, True)}
        return pooled._seconds(
            Family.SEMANTIC, book, job, None, priced, (), {}, {}, left, spare=True
        ).seconds

    assert seconds({("t", "image"): 9.0, ("t", "video"): 1.0}) == 40.0
    # Of one kind, or of two types, nothing was told apart: the slower of the two figures.
    assert seconds({("t", "image"): 9.0}) == 100.0
    assert seconds({("t", "image"): 9.0, ("u", "video"): 1.0}) == 100.0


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
    # Tasks a second, not products (two to a file here), over the span the pace is read over.
    assert calls[0] == (time_left.TASKS, time_left.rate_over(1200.0))
    assert pooled._same_window(ledger, Family.IDENTIFY, 7200.0, 6.0, None) == 7200.0
    nothing: Any = SimpleNamespace(rate=lambda *_args: None)
    assert pooled._same_window(nothing, Family.IDENTIFY, 7200.0, 6.0, 1800.0) == 7200.0
    # 2,868 files wait for the carrier: never less than they take, however few products are left.
    carried = pooled._same_window(ledger, Family.IDENTIFY, 600.0, 6.0, None, 2868.0)
    assert carried == pytest.approx(600.0 + 6.0 * 2868 / 5.4)
    more = pooled._same_window(ledger, Family.IDENTIFY, 7200.0, 6.0, 1800.0, 10.0)
    assert more == pytest.approx(worked + 6.0 * 10 / 5.4)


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
    # 2,868 files wait for the carrier, most of them for products of no type of this pass: the
    # pass ends when they do, not after its own 1,800.
    many = {"identify_file": KindOfWork(done=0, outstanding=5, failed=0, waiting=2868)}
    assert pooled._carried_left(row, many) == 2868.0
    assert pooled._carried_left(row, going) is None
    # Past the files the pass's own items wait in: those are priced already.
    assert pooled._carried_left(row, many, own) == 2868.0 - 1800.0
    assert pooled._carried_left(row, many, {("face_scan", "image"): 3000.0}) is None


def test_each_pass_beside_others_says_true_bounds_at_the_pool_s_whole_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Generate 600 worker seconds left, Identify 1,800, the read 900 that comes first: Generate
    ends between the read and its own (every worker its own) and all three (Identify first). The
    read keeps its own pricing, a stopped pass and one with no tasks add nothing, a pass alone ends
    at the pool's whole rate, and a pool with a worker idle has no bounds."""
    monkeypatch.setattr(pooled, "IDLE_FOR", pooled.POOL_OVER)
    minute = time.monotonic() // 60 - 2
    held = {Family.GENERATE: [[minute, 60.0, 0.0, 0.0, 3600.0, 0.0]]}

    def throughput(family: Family) -> SimpleNamespace:
        found = time_left.Throughput()
        found._minutes.extend(held.get(family, []))
        return SimpleNamespace(worked_over=lambda now, over: found.worked_over(now, over))

    ledger: Any = SimpleNamespace(throughput=throughput, rate=lambda family, of: None)
    rows = {
        Family.SCAN: _row("Scan", ["probe"], 10, outstanding=2),
        Family.GENERATE: _row("Generate", ["thumbnail"], 10, outstanding=2),
        Family.IDENTIFY: _row("Identify", ["face_scan"], 10, outstanding=2),
        Family.FINGERPRINT: _row("Fingerprint", ["fingerprint_file"], 10, outstanding=0),
    }
    figs = {
        Family.SCAN: pooled.Priced(5.0, False, work=900.0),
        Family.GENERATE: pooled.Priced(50.0, False, work=600.0),
        Family.IDENTIFY: pooled.Priced(None, False, work=1800.0),
        Family.FINGERPRINT: pooled.Priced(9.0, False, work=99.0),
    }
    assert pooled._bounds(rows, figs, (), ledger, workers=99) == {}, "a worker idle"
    found = pooled._bounds(rows, figs, (), ledger, workers=1)
    span = time.monotonic() - minute * 60
    rate = 3600.0 / span
    assert found[Family.GENERATE] == pytest.approx((1500 / rate, 3300 / rate), rel=1e-3)
    assert found[Family.IDENTIFY] == pytest.approx((2700 / rate, 3300 / rate), rel=1e-3)
    assert set(found) == {Family.GENERATE, Family.IDENTIFY}
    # Alone on a pool that is the bound, Generate gets every worker: the read first, then its own.
    alone = pooled._bounds(rows, figs, (Family.IDENTIFY,), ledger, workers=1)
    assert alone == {Family.GENERATE: pytest.approx((1500 / rate, 1500 / rate), rel=1e-3)}
    ledger.rate = lambda family, of: SimpleNamespace(per_second=1.0)
    half = KindOfWork(done=0, outstanding=2, failed=0, waiting=300, total=300)
    two = rows | {Family.IDENTIFY: _row("Identify", ["face_scan", "face_crop"], 10, outstanding=2)}
    capped = pooled._bounds(
        two, figs, (), ledger, set(Family), {"face_scan": half, "face_crop": half}, 1
    )
    # Identify's 600 tasks, 300 of each type, at its 1 worker second a task, not its 1,800.
    assert capped[Family.IDENTIFY] == pytest.approx((1500 / rate, 2100 / rate), rel=1e-3)
    held.clear()
    assert pooled._bounds(rows, figs, (), ledger, workers=1) == {}, "nothing finished: no rate"


def test_a_paused_pass_goes_before_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
    """Generate 600 worker seconds left on 60 files, settled at 10 a file, beside Identify's 120
    files and Smart Search's 2,400. Paused, Identify takes no worker until its Resume: Generate's
    latest is not 1,200 worker seconds later for it, priced at Generate's cost or its own."""
    monkeypatch.setattr(pooled, "IDLE_FOR", pooled.POOL_OVER)
    minute = time.monotonic() // 60 - 2
    busy = [[minute, 60.0, 0.0, 0.0, 3600.0, 0.0]]

    def throughput(family: Family) -> SimpleNamespace:
        found = time_left.Throughput()
        if family is Family.GENERATE:
            found._minutes.extend(busy)
        return SimpleNamespace(worked_over=lambda now, over: found.worked_over(now, over))

    ledger: Any = SimpleNamespace(throughput=throughput, rate=lambda family, of: None)
    rows = {
        Family.GENERATE: _row("Generate", ["thumbnail"], 60, outstanding=60),
        Family.IDENTIFY: _row("Identify", ["face_scan"], 120, outstanding=120),
        Family.SEMANTIC: _row("Smart Search", ["semantic_describe"], 2400, outstanding=1),
    }
    figs = {
        Family.GENERATE: pooled.Priced(50.0, False, work=600.0, files=60),
        Family.IDENTIFY: pooled.Priced(None, False, work=1200.0, files=120),
        Family.SEMANTIC: pooled.Priced(None, False, files=2400),
    }
    rate = 3600.0 / (time.monotonic() - minute * 60)
    every = pooled._bounds(rows, figs, (), ledger, {Family.GENERATE}, workers=1)
    assert every[Family.GENERATE] == pytest.approx((600 / rate, 25_800 / rate), rel=1e-3)
    rows[Family.IDENTIFY] = rows[Family.IDENTIFY].model_copy(update={"paused": True})
    for settled in ({Family.GENERATE}, {Family.GENERATE, Family.IDENTIFY}):
        found = pooled._bounds(rows, figs, (), ledger, settled, workers=1)
        assert found[Family.GENERATE] == pytest.approx((600 / rate, 24_600 / rate), rel=1e-3)


def test_the_pool_is_the_bound_only_while_no_worker_sat_idle() -> None:
    """Six workers busy over ten minutes make it the bound; it stays while no worker sat idle a
    whole minute, that ends it, and ten busy minutes bring it back."""
    busy = {pooled.POOL_OVER: 6.0, pooled.IDLE_FOR: 6.0}

    def throughput(family: Family) -> SimpleNamespace:
        mine = family is Family.GENERATE
        return SimpleNamespace(
            worked_over=lambda now, over: (busy[over] * 60 if mine else 0.0, 60.0)
        )

    ledger: Any = SimpleNamespace(throughput=throughput)
    assert pooled._pool_is_the_bound(ledger, 0.0, 6)
    busy[pooled.POOL_OVER] = 3.0
    assert pooled._pool_is_the_bound(ledger, 0.0, 6), "the last minute busy"
    busy[pooled.IDLE_FOR] = 5.5
    assert pooled._pool_is_the_bound(ledger, 0.0, 6), "half a worker's minute idle"
    busy[pooled.IDLE_FOR] = 5.0
    assert not pooled._pool_is_the_bound(ledger, 0.0, 6), "a worker's whole minute idle"
    busy[pooled.IDLE_FOR] = 6.0
    assert not pooled._pool_is_the_bound(ledger, 0.0, 6), "ten busy minutes to come back"
    busy[pooled.POOL_OVER] = 6.0
    assert pooled._pool_is_the_bound(ledger, 0.0, 6)
    assert not pooled._pool_is_the_bound(ledger, 0.0, 0), "no pool"


def test_work_outside_the_passes_is_not_their_pool_s_rate() -> None:
    """A merge or a backup runs beside the passes under no pass: its worker seconds are no pass's
    to be priced at, and a pool it keeps busy is not the passes' bound."""
    other = time_left.Throughput()
    other.done(0.0, 1.0, 0.0, 3600.0)
    ledger: Any = SimpleNamespace(
        throughput=lambda family: other if family is Family.OTHER else time_left.Throughput()
    )
    assert pooled._pool_rate(ledger, 60.0, pooled.POOL_OVER) == 0.0


def test_a_task_left_costs_what_its_kind_does_against_the_kinds_done() -> None:
    """A run's last videos after its pictures cost ten times what its tasks had, and its last
    pictures after its videos a tenth; the same mix, or a kind with no price, costs the same."""
    done = Counter({"image": 90.0, "video": 10.0})
    read = done
    ledger: Any = SimpleNamespace(kinds_done=lambda family, frames=False: read if frames else done)
    prices = {("identify_file", "image"): 1.0, ("identify_file", "video"): 11.0}

    def against(each: float = 1.0, **left: float) -> float:
        mine = {("identify_file", kind): n for kind, n in left.items()}
        framed = {key: n * (each if key[1] == "video" else 1.0) for key, n in mine.items()}
        return pooled._task_against_done(ledger, Family.IDENTIFY, mine, framed, prices)

    assert against(video=5.0) == pytest.approx(5.5)
    assert against(video=5.0, image=0.0) == pytest.approx(5.5), "a kind with none left"
    assert against(image=5.0) == pytest.approx(0.5)
    assert against(image=9.0, video=1.0) == pytest.approx(1.0)
    assert against(audio=5.0) == 1.0
    # Of videos alone, by the frames read of each: eleven left against four done.
    done = Counter({"video": 10.0})
    read = Counter({"video": 40.0})
    assert against(11.0, video=5.0) == pytest.approx(11 / 4)
    done = read = Counter()
    assert against(video=5.0) == 1.0, "nothing finished"


def test_a_pass_s_work_left_is_never_more_than_its_tasks_at_its_cost_a_task() -> None:
    """Pace and tasks a second read over two windows priced 3,000 worker seconds for 1,000 tasks
    while its tasks cost 2 worker seconds each: 2,000. Under its cost, or with nothing to read,
    its own figure stands."""
    rates = {time_left.WORK: 6.0, time_left.TASKS: 3.0}
    ledger: Any = SimpleNamespace(
        rate=lambda family, of: SimpleNamespace(per_second=rates[of]) if of in rates else None
    )
    priced = pooled.Priced(None, False, work=3000.0)
    assert pooled._at_its_cost(ledger, Family.IDENTIFY, priced, 1000) == 2000.0
    assert (
        pooled._at_its_cost(ledger, Family.IDENTIFY, priced._replace(work=1500.0), 1000) == 1500.0
    )
    videos_left = priced._replace(work=9000.0, against=4.0)
    assert pooled._at_its_cost(ledger, Family.IDENTIFY, videos_left, 1000) == 8000.0
    assert pooled._at_its_cost(ledger, Family.IDENTIFY, priced, 0) == 3000.0
    assert pooled._at_its_cost(ledger, Family.IDENTIFY, priced._replace(work=None), 1000) == 0.0
    rates[time_left.TASKS] = 0.0
    assert pooled._at_its_cost(ledger, Family.IDENTIFY, priced, 1000) == 3000.0
    rates.clear()
    assert pooled._at_its_cost(ledger, Family.IDENTIFY, priced, 1000) == 3000.0


def test_a_pass_says_calculating_until_its_cost_a_task_has_settled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two minutes from its first figure, and the clock starts again once it has no work. A pass
    not settled beside one that is adds its files at the settled pass's cost a task."""
    monkeypatch.setattr(pooled, "SETTLE_AFTER", 120.0)
    rows = {
        Family.GENERATE: _row("Generate", ["thumbnail"], 10, outstanding=2, running=2),
        Family.IDENTIFY: _row("Identify", ["face_scan"], 10, outstanding=2),
    }
    figs = {
        Family.GENERATE: pooled.Priced(5000.0, False, work=600.0, files=300),
        Family.IDENTIFY: pooled.Priced(None, False, work=1800.0, files=100),
    }
    book: Any = SimpleNamespace(run=None)
    book.open_run = lambda _family: book.run
    assert pooled._settled(rows, figs, 1000.0, book) == set()
    assert pooled._settled(rows, figs, 1119.0, book) == set()
    assert pooled._settled(rows, figs, 1120.0, book) == {Family.GENERATE}
    # Identify, priced while it waits its turn, starts no clock until its tasks run.
    figs[Family.IDENTIFY] = pooled.Priced(90.0, False, work=1800.0, files=100)
    assert pooled._settled(rows, figs, 1150.0, book) == {Family.GENERATE}
    assert pooled._settled(rows, figs, 1300.0, book) == {Family.GENERATE}
    rows[Family.GENERATE] = rows[Family.GENERATE].model_copy(update={"outstanding": 0})
    # Its queue empty between two files of its run, the clock goes on; it stops with the run.
    book.run = SimpleNamespace(stopped=False)
    assert pooled._settled(rows, figs, 1200.0, book) == {Family.GENERATE}
    book.run = None
    assert pooled._settled(rows, figs, 1200.0, book) == set()
    figs[Family.IDENTIFY] = pooled.Priced(None, False, work=1800.0, files=100)
    minute = time.monotonic() // 60 - 2
    found = time_left.Throughput()
    found._minutes.append([minute, 60.0, 0.0, 0.0, 3600.0, 0.0])
    ledger: Any = SimpleNamespace(
        throughput=lambda family: found if family is Family.GENERATE else time_left.Throughput(),
        rate=lambda family, of: None,
    )
    rate = 3600.0 / (time.monotonic() - minute * 60)
    monkeypatch.setattr(pooled, "IDLE_FOR", pooled.POOL_OVER)
    both = rows | {Family.GENERATE: rows[Family.IDENTIFY]}
    bounds = pooled._bounds(both, figs, (), ledger, workers=1)
    # Identify's 100 files at Generate's 2 worker seconds a file, not its unsettled 1,800.
    assert bounds[Family.GENERATE] == pytest.approx((600 / rate, 800 / rate), rel=1e-3)


def test_a_short_pass_waits_an_eighth_of_what_it_has_left_to_say_its_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """200 files identified in eight minutes said Calculating for four, two of them this wait."""
    monkeypatch.setattr(pooled, "SETTLE_AFTER", 120.0)
    rows = {Family.IDENTIFY: _row("Identify", ["face_scan"], 10, outstanding=2, running=2)}
    book: Any = SimpleNamespace(open_run=lambda _family: None)

    def settled(at: float, left: float) -> bool:
        figs = {Family.IDENTIFY: pooled.Priced(left, False, work=1.0, files=1)}
        return bool(pooled._settled(rows, figs, at, book))

    assert not settled(1000.0, 400.0)
    assert not settled(1049.0, 400.0)
    assert settled(1050.0, 400.0)
    assert settled(1060.0, 4000.0), "a figure that grew took its time away"


def test_a_paced_pass_with_nothing_priced_is_timed_by_its_files_left_and_never_before_the_read() -> (
    None
):
    """With its own pace measured and no worker seconds priced, a pass's files left at the files a
    second it finishes are its time; the read it waits on still ends first."""
    rates = {time_left.WORK: 2.0, time_left.ITEMS: 0.5}
    ledger: Any = SimpleNamespace(
        rate=lambda family, of=time_left.ITEMS, over=None: (
            SimpleNamespace(per_second=rates[of]) if of in rates else None
        )
    )
    job: Any = SimpleNamespace()

    def priced(read: float | None, files: float) -> pooled.Priced:
        return pooled._seconds(
            Family.GENERATE, ledger, job, read, {}, (), {}, {Family.GENERATE: files}
        )

    assert priced(60.0, 100.0) == pooled.Priced(200.0, False, 2.0, None, None, 60.0)
    assert priced(500.0, 100.0).seconds == 500.0, "not before the read"
    assert priced(None, 100.0).seconds == 200.0
    # No files counted, or no files a second measured: it waits for its first figure.
    assert priced(60.0, 0.0).seconds is None
    del rates[time_left.ITEMS]
    assert priced(60.0, 100.0).seconds is None
