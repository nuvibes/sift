# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ledger: one run per family, what it cost, and an estimate with memory.

Against a real database, because the run is written through and read back, and because the
estimate's memory is a row from a previous run.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

# The `ran` event lands in the workbench's table, which the workbench slice registers.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import db as db_module
from sift.kernel.db import Database
from sift.kernel.db_damage import DamageWatch
from sift.kernel.jobs import Job, ledger_estimates, ledger_run, ledger_store, pacing, time_left
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs.families import LONG_PASSES, Family
from sift.kernel.jobs.ledger import CURRENT_FAMILY, Ledger, Run, priced, report_text
from sift.kernel.jobs.run_records import own_part
from sift.testing.logs import uncached_log

FAMILIES = {
    "scan": Family.SCAN,
    "probe": Family.SCAN,
    "thumbnail": Family.GENERATE,
    "face_scan": Family.IDENTIFY,
    "identify": Family.IDENTIFY,
    "backup_run": Family.OTHER,
}


@pytest.fixture(autouse=True)
def _a_run_ends_when_its_family_drains(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run's own tests settle once; the batch's gap has tests of its own below."""
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0.0)


@pytest.fixture(autouse=True)
def _lines_reach_a_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (ledger_module,):
        uncached_log(monkeypatch, module)


@pytest.fixture
async def ledger(temp_db: Database) -> Ledger:
    await temp_db.initialize_schema()
    book = Ledger(temp_db, machine="a box", profile="abc123", version="0.1.0", families_of=FAMILIES)
    await book.start()
    return book


async def test_a_run_opens_with_the_first_job_and_closes_when_the_family_drains(
    ledger: Ledger,
) -> None:
    ledger.started("probe")
    ledger.finished("probe", duration_ms=1500, ok=True, media_type="video", size_bytes=10)
    ledger.finished("probe", duration_ms=500, ok=False, media_type="image", size_bytes=4)
    assert ledger.open_run(Family.SCAN) is not None

    await ledger.settle({"probe": 3}, settings={"jobs together": 8})
    assert ledger.open_run(Family.SCAN) is not None, "still busy: nothing should close"

    await ledger.settle({"probe": 0, "thumbnail": 2}, settings={"jobs together": 8})
    assert ledger.open_run(Family.SCAN) is None

    (run,) = await ledger.recent()
    assert run.family == "scan"
    assert run.jobs_done == 1 and run.jobs_failed == 1
    assert run.files == {
        "video": {"n": 1, "bytes": 10, "ms": 1500},
        "image": {"n": 1, "bytes": 4, "ms": 500},
    }
    assert run.worker_ms == 2000
    assert run.settings == {"jobs together": 8}
    assert run.machine == "a box" and run.profile == "abc123" and run.version == "0.1.0"
    assert run.finished_at is not None and not run.stopped


async def test_housekeeping_is_a_run_and_is_not_a_pass(ledger: Ledger) -> None:
    """A backup, a download and a transcode are work this install did, so they leave a run, under
    `other`, and `other` is not in `LONG_PASSES`, so no screen draws it as a pass over the
    library."""
    ledger.finished("backup_run", duration_ms=10, ok=True)
    await ledger.settle({}, settings={})

    (run,) = await ledger.recent()
    assert run.family == Family.OTHER.value
    assert Family.OTHER not in LONG_PASSES


async def test_a_stage_is_filed_against_the_family_of_the_job_running_it(ledger: Ledger) -> None:
    ledger.started("probe")
    token = CURRENT_FAMILY.set(Family.SCAN)
    try:
        ledger.stage("probe.fingerprint", 120.0)
        ledger.stage("probe.fingerprint", 80.0)
        ledger.stage("db.read", 5.0)  # every statement is timed; not the work
    finally:
        CURRENT_FAMILY.reset(token)
    ledger.stage("probe.metadata", 9.0)  # outside any job: nowhere to file it
    ledger.finished("probe", duration_ms=300, ok=True)
    await ledger.settle({}, settings={})

    (run,) = await ledger.recent()
    assert run.stages == {"probe.fingerprint": {"n": 2, "ms": 200}}


async def test_a_run_stopped_by_hand_says_so(ledger: Ledger) -> None:
    ledger.started("face_scan")
    ledger.stopped_by_hand()
    await ledger.settle({}, settings={})
    (run,) = await ledger.recent()
    assert run.stopped


async def test_a_run_whose_work_is_all_done_is_not_stopped_by_a_cancel_of_everything(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finished run waits out a gap before it closes; a press then ends the others only."""
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 120.0)
    ledger.started("face_scan")
    ledger.started("thumbnail")
    await ledger.settle({"face_scan": 3}, settings={})
    ledger.stopped_by_hand()
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0.0)
    await ledger.settle({}, settings={})
    stopped = {run.family: run.stopped for run in await ledger.recent()}
    assert stopped == {Family.IDENTIFY.value: True, Family.GENERATE.value: False}


async def test_a_run_the_scan_still_feeds_is_stopped_by_a_cancel_of_everything(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 120.0)
    ledger.started("probe")
    ledger.started("thumbnail")
    await ledger.settle({"probe": 5}, settings={})
    ledger.stopped_by_hand()
    await ledger.settle({}, settings={})
    assert [run.stopped for run in await ledger.recent()] == [True, True]


async def test_a_single_cancel_stops_only_the_runs_of_what_it_cancelled(ledger: Ledger) -> None:
    """Cancelling one Identify pass says nothing about a Generate run beside it."""
    ledger.started("face_scan")
    ledger.started("thumbnail")
    ledger.stopped_by_hand({"identify"})
    await ledger.settle({}, settings={})
    stopped = {run.family: run.stopped for run in await ledger.recent()}
    assert stopped == {Family.IDENTIFY.value: True, Family.GENERATE.value: False}


def _hold_the_next_read(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> tuple[asyncio.Event, asyncio.Event]:
    """The next read waits: set when it is reached, and set by the test to let it go."""
    reached, let_go, read = asyncio.Event(), asyncio.Event(), database.fetch_all

    async def held(*asked: Any) -> Any:
        if not reached.is_set():
            reached.set()
            await let_go.wait()
        return await read(*asked)

    monkeypatch.setattr(database, "fetch_all", held)
    return reached, let_go


async def test_two_passes_over_the_same_run_close_it_once(
    ledger: Ledger, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ledger.settle({"probe": 1}, settings={})
    ledger.finished("probe", duration_ms=10, ok=True, asset_id="beach")
    reached, let_go = _hold_the_next_read(temp_db, monkeypatch)

    with capture_logs() as said:
        first = asyncio.create_task(ledger.settle({}, settings={}))
        await reached.wait()
        assert ledger.open_run(Family.SCAN) is not None, "held before it closed the run"
        second = asyncio.create_task(ledger.settle({}, settings={}))
        # The second's first step comes before the first's next one.
        let_go.set()
        ended = await asyncio.gather(first, second, return_exceptions=True)

    lines = await temp_db.fetch_all("SELECT id FROM workbench_decisions WHERE verb = 'ran'")
    closes = [one for one in said if one["event"] == "ledger.run_finished"]
    assert (list(ended), len(lines), len(closes)) == ([None, None], 1, 1)
    (run,) = await ledger.recent()
    assert run.finished_at is not None and run.jobs_done == 1


async def test_a_run_opened_during_a_pass_is_left_to_the_next(
    ledger: Ledger, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The counts a pass was handed are from before that run had any work."""
    reached, let_go = _hold_the_next_read(temp_db, monkeypatch)
    first = asyncio.create_task(ledger.settle({}, settings={"jobs together": 8}))
    await reached.wait()
    ledger.finished("probe", duration_ms=10, ok=True)
    let_go.set()
    await first
    assert ledger.open_run(Family.SCAN) is not None

    await ledger.settle({}, settings={"jobs together": 4})
    (run,) = await ledger.recent()
    assert run.finished_at is not None and run.settings == {"jobs together": 4}


async def test_a_task_that_finishes_while_a_run_is_written_is_counted_on_the_next(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger.finished("probe", duration_ms=10, ok=True, asset_id="beach")
    write = Ledger._say_it_ran

    async def finishes_in_the_write(*said: Any) -> None:
        monkeypatch.setattr(Ledger, "_say_it_ran", staticmethod(write))
        ledger.finished("probe", duration_ms=10, ok=True, asset_id="harbor")
        await write(*said)

    monkeypatch.setattr(Ledger, "_say_it_ran", staticmethod(finishes_in_the_write))
    await ledger.settle({}, settings={})
    assert [run.jobs_done for run in await ledger.recent()] == [1]

    await ledger.settle({}, settings={})
    assert [run.jobs_done for run in await ledger.recent()] == [1, 1]


@pytest.mark.parametrize("stopping", [False, True], ids=["the next pass", "Sift stopping"])
async def test_a_run_whose_last_write_failed_is_written_by(
    ledger: Ledger, temp_db: Database, monkeypatch: pytest.MonkeyPatch, stopping: bool
) -> None:
    ledger.finished("probe", duration_ms=10, ok=True, asset_id="beach")
    write = Ledger._say_it_ran

    async def fails(*said: Any) -> None:
        raise OSError("the disk is full")

    monkeypatch.setattr(Ledger, "_say_it_ran", staticmethod(fails))
    with pytest.raises(OSError, match="the disk is full"):
        await ledger.settle({}, settings={})
    monkeypatch.setattr(Ledger, "_say_it_ran", staticmethod(write))
    ledger.finished("probe", duration_ms=10, ok=False, failed_with="No such file")

    await (ledger.close({}) if stopping else ledger.settle({}, settings={}))
    runs = [(run.jobs_done, run.jobs_failed) for run in await ledger.recent()]
    assert sorted(runs) == [(0, 1), (1, 0)]
    lines = await temp_db.fetch_all("SELECT id FROM workbench_decisions WHERE verb = 'ran'")
    assert len(lines) == 2


async def test_a_job_about_many_files_counts_as_that_many(ledger: Ledger) -> None:
    """A scan holding thousands of files is one job and thousands of files; the run counts the
    files.

    """
    ledger.finished("scan", duration_ms=1000.0, ok=True, units=174)
    run = ledger._open[Family.SCAN]
    assert run.jobs_done == 1
    assert run.files_total == 174


async def _benchmark_prices() -> dict[str, float]:
    return {"identify": 12.0}


async def test_with_no_history_the_benchmarks_price_is_a_floor(ledger: Ledger) -> None:
    ledger.first_prices = _benchmark_prices
    alone = await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=100, at_once=4)
    assert alone is not None and alone.floor
    assert (alone.quick_seconds, alone.slow_seconds, alone.items) == (300, 300, 0)

    mixed = {"video": 25.0, "image": 75.0}
    by_kind = await ledger.estimate(
        Family.IDENTIFY, ["face_scan"], left=100, at_once=4, kinds=mixed
    )
    assert by_kind is not None and by_kind.quick_seconds == 75, "only the videos are priced"

    stills = await ledger.estimate(
        Family.IDENTIFY, ["face_scan"], left=100, at_once=4, kinds={"image": 1.0}
    )
    assert stills is None
    assert await ledger.estimate(Family.SEMANTIC, ["embed"], left=100, at_once=4) is None


async def test_the_report_is_plain_text_a_person_can_paste(ledger: Ledger) -> None:
    ledger.started("probe")
    token = CURRENT_FAMILY.set(Family.SCAN)
    try:
        ledger.stage("probe.fingerprint", 4000.0)
    finally:
        CURRENT_FAMILY.reset(token)
    ledger.finished(
        "probe", duration_ms=5000, ok=True, media_type="video", size_bytes=2_000_000_000
    )
    ledger.finished("probe", duration_ms=400, ok=True, media_type="image", size_bytes=3_000_000)
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    run.started_at -= 600
    await ledger.settle({}, settings={"jobs together": 8, "network share reads": 2})
    (row,) = await ledger.recent()

    text = report_text(row)
    assert text.isascii()
    assert "Scan run" in text and "took 10.0 min" in text
    assert "Machine: a box" in text
    assert "Settings: jobs together 8, network share reads 2" in text
    assert "1 image (3.0 MB)" in text and "1 video (2.0 GB)" in text
    assert "Tasks: 2 done, 0 failed" in text
    assert "probe.fingerprint: 4 s over 1, 4.00 s each" in text


async def test_a_run_from_years_ago_is_still_there_after_a_restart(temp_db: Database) -> None:
    """Runs are kept FOR EVER: nothing drops the machine's own record of the first import of a
    library a quarter after it happened, with nobody told."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=FAMILIES)
    book.started("probe")
    run = book.open_run(Family.SCAN)
    assert run is not None
    run.started_at = int(time.time()) - 5 * 365 * 24 * 60 * 60
    await book.settle({}, settings={})
    assert len(await book.recent()) == 1

    await Ledger(temp_db, families_of=FAMILIES).start()
    assert len(await book.recent()) == 1


async def test_a_job_in_no_family_still_leaves_a_run(temp_db: Database) -> None:
    """A backup, a download, a transcode: none of them is one of the five long passes, and each
    still leaves a record here, so the machine's own record of what it has been doing covers every
    class of work. It is coarse (one `other` run for all of them) and it is not drawn as a pass; it
    is written down."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=FAMILIES)
    book.finished("backup_run", duration_ms=1_500, ok=True, media_type="unknown", size_bytes=0)
    run = book.open_run(Family.OTHER)
    assert run is not None and run.jobs_done == 1

    await book.settle({}, settings={})
    recorded = await book.recent()
    assert [(one.family, one.jobs_done) for one in recorded] == [(Family.OTHER.value, 1)]


async def test_the_table_is_left_alone_when_a_database_already_has_it(temp_db: Database) -> None:
    """A database that has the table and its newest column gets neither the create nor the alter
    again: adding a column twice is an error, so each step decides for itself."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await ledger_store.initialize(connection, on_disk=ledger_store.VERSION)

    columns = await temp_db.fetch_all("SELECT name FROM pragma_table_info('work_runs')")
    assert [row["name"] for row in columns].count("products") == 1


async def test_the_families_are_learned_from_the_registry_once_it_is_full(
    temp_db: Database,
) -> None:
    book = Ledger(temp_db)
    assert book.family_of("probe") is Family.OTHER
    book.learn_families(FAMILIES)
    assert book.family_of("probe") is Family.SCAN


async def test_a_run_still_going_has_no_length_and_no_pace(ledger: Ledger) -> None:
    """Read back mid-run, a row has no finished time, so nothing that divides by it is said: the
    report says it is still going, and a kind counted with no files gets no per-file line."""
    ledger.finished("probe", duration_ms=10, ok=True, media_type="image", size_bytes=7, units=0)
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    assert run.seconds is None
    assert run.files_total == 0 and run.bytes_total == 7
    await ledger._write(run, int(time.time()))

    assert await ledger.get("no such run") is None
    record = await ledger.get(run.id)
    assert record is not None
    assert record.seconds is None
    assert record.jobs_per_minute is None and record.files_per_minute is None

    text = report_text(record)
    assert "took still going" in text
    assert "0 images (7 B)" in text
    assert "Settings:" not in text and "Pace:" not in text
    assert "Per image" not in text and "Stages" not in text and "Built" not in text


async def test_a_finished_run_reports_its_pace_in_jobs_and_in_files(ledger: Ledger) -> None:
    ledger.finished("scan", duration_ms=10, ok=True, units=6)
    ledger.finished("scan", duration_ms=10, ok=True, units=6)
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    run.started_at -= 120
    await ledger.settle({}, settings={})

    (record,) = await ledger.recent()
    assert record.jobs_per_minute == pytest.approx(1.0)
    assert record.files_per_minute == pytest.approx(6.0)


@pytest.mark.parametrize(
    ("seconds", "said"), [(45, "took 45 s"), (600, "took 10.0 min"), (7200, "took 2.0 hr")]
)
async def test_the_report_says_how_long_in_the_unit_a_person_would(
    ledger: Ledger, seconds: int, said: str
) -> None:
    ledger.finished("probe", duration_ms=10, ok=True, size_bytes=2_000_000_000_000)
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    run.started_at -= seconds
    await ledger.settle({}, settings={})

    (record,) = await ledger.recent()
    text = report_text(record)
    assert said in text
    assert "1 unknown (2.0 TB)" in text


async def test_a_build_run_records_what_it_made_per_product(ledger: Ledger) -> None:
    """A Build task times each product it makes as a stage named for it, and the run files that
    under the product's own name: what the next Build is priced from."""
    ledger.started("identify")
    token = CURRENT_FAMILY.set(Family.IDENTIFY)
    try:
        ledger.stage("build.pictures", 3000.0)
        ledger.built("faces", 1000.0, files=0)
    finally:
        CURRENT_FAMILY.reset(token)
    ledger.finished("identify", duration_ms=4000, ok=True)
    await ledger.settle({}, settings={})

    (record,) = await ledger.recent()
    assert record.products == {"pictures": {"n": 1, "ms": 3000}, "faces": {"n": 0, "ms": 1000}}
    assert record.stages == {"build.pictures": {"n": 1, "ms": 3000}}
    text = report_text(record)
    assert "Built (worker time):" in text
    assert "  pictures: 1 files, 3 s, 3.0 s each" in text
    assert "  faces: 0 files, 1 s" in text.splitlines()


async def test_a_product_or_stage_with_no_run_to_file_it_under_is_let_go(ledger: Ledger) -> None:
    """Outside any job there is no family; inside one whose family has no run open there is
    nowhere to write. Neither opens a run of its own."""
    ledger.built("pictures", 10.0)
    token = CURRENT_FAMILY.set(Family.IDENTIFY)
    try:
        ledger.built("pictures", 10.0)
        ledger.stage("build.faces", 10.0)
    finally:
        CURRENT_FAMILY.reset(token)
    assert ledger.open_run(Family.IDENTIFY) is None
    await ledger.settle({}, settings={})
    assert await ledger.recent() == []


async def test_the_last_run_is_the_last_that_finished_on_this_machine(ledger: Ledger) -> None:
    assert await ledger.last_run(Family.SCAN) is None
    ledger.finished("probe", duration_ms=10, ok=True)
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    await ledger.settle({}, settings={})

    last = await ledger.last_run(Family.SCAN)
    assert last is not None and last.id == run.id


async def test_a_busy_run_is_written_through_once_a_minute_and_not_on_every_tick(
    ledger: Ledger,
) -> None:
    ledger.started("probe")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    run.last_flushed = time.monotonic()  # as if written a moment ago
    await ledger.settle({"probe": 1}, settings={})
    assert await ledger.recent() == []

    run.last_flushed = 0.0
    await ledger.settle({"probe": 1}, settings={})
    (record,) = await ledger.recent()
    assert record.finished_at is None


async def test_the_end_of_a_pass_asks_for_the_statistics_to_be_refreshed(
    ledger: Ledger, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A whole-library pass is what moves the numbers the query planner chooses plans from, and
    this is the one place that knows a pass has ENDED. Asked here rather than by each pass, so a
    pass written later is covered without anybody remembering to cover it.

    It does not ask while the family is still busy: the numbers move for as long as the pass runs,
    so a refresh in the middle of one is work thrown away.
    """
    asked: list[str] = []

    async def note(*, reason: str, every_table: bool = False, force: bool = False) -> bool:
        asked.append(reason)
        return True

    monkeypatch.setattr(temp_db, "refresh_statistics", note)

    ledger.started("probe")
    await ledger.settle({"probe": 2}, settings={})
    assert asked == [], "the pass has not finished"

    await ledger.settle({"probe": 0}, settings={})
    assert asked == ["pass:scan"]


# --- what the card was doing while this ran -----------------------------------------------------
#
# A run is compared with another run, and the numbers mean nothing without the conditions they were
# measured under. The graphics card is the largest of those conditions: a preview pass is several
# times slower without it, so two runs of one family on one machine can differ by a factor that
# nothing else in the row explains.


async def test_a_run_records_what_the_card_was_doing(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    said = ["on"]
    book = Ledger(temp_db, families_of=FAMILIES, accelerator=lambda: said[0])
    await book.start()

    book.finished("thumbnail", duration_ms=10, ok=True)
    await book.settle({}, settings={})

    (row,) = await book.recent(limit=1)
    assert row.accelerator == "on"


async def test_the_answer_is_re_read_on_every_write(temp_db: Database) -> None:
    """The one value worth keeping is the one that CHANGES mid-run.

    A card is given up on partway through a pass (three refusals in a row and Sift stops asking)
    and that is exactly the moment somebody watching a pass get slower needs explained. Stamped when
    the run opened, the row would say `on` for a run that spent most of itself on the processor.
    """
    await temp_db.initialize_schema()
    said = ["on"]
    book = Ledger(temp_db, families_of=FAMILIES, accelerator=lambda: said[0])
    await book.start()

    book.finished("thumbnail", duration_ms=10, ok=True)
    run = book.open_run(Family.GENERATE)
    assert run is not None
    run.last_flushed = 0.0
    await book.settle({"thumbnail": 1}, settings={})
    (under_way,) = await book.recent(limit=1)
    assert under_way.accelerator == "on"

    said[0] = "latched_off"
    await book.settle({}, settings={})

    (row,) = await book.recent(limit=1)
    assert row.accelerator == "latched_off"


async def test_a_process_with_nothing_to_ask_claims_nothing(temp_db: Database) -> None:
    """Empty is not `off`. `off` is a claim about the machine, and a build that wires no
    accelerator at all has not made one."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=FAMILIES)
    await book.start()

    book.finished("thumbnail", duration_ms=10, ok=True)
    await book.settle({}, settings={})

    (row,) = await book.recent(limit=1)
    assert row.accelerator == ""


# --- the pace and the range, which replace the single newest run ------------------------------


async def _job_rows(
    db: Database, job_type: str, *, costs: list[int], units: int = 1, started: int = 10_000
) -> None:
    """Finished job rows costing exactly these seconds each, newest last.

    Written straight into the table rather than through the queue: the pace read is about what the
    rows SAY, and building each one through a claim and a finish would be a test of the queue.
    """
    for n, cost in enumerate(costs):
        began = started + n * 100
        await db.execute(
            "INSERT INTO jobs (id, type, state, payload, created_at, updated_at, started_at, units)"
            " VALUES (?, ?, 'done', '{}', ?, ?, ?, ?)",
            (f"{job_type}-{began}-{n}", job_type, began, began + cost, began, units),
        )


async def test_the_pace_needs_a_sample_and_a_run_of_one_file_is_not_one(
    ledger: Ledger, temp_db: Database
) -> None:
    """!! NOT THE SINGLE NEWEST FINISHED RUN OF THE FAMILY, with no minimum sample. A run is one
    family's stretch of work, so an arriving file is a run of ONE file, and that file's clock would
    price the whole library: an unchanging backlog would read days one moment and hours the next,
    with no bulk work done."""
    await _job_rows(temp_db, "face_scan", costs=[20] * 19)
    assert await ledger.pace(Family.IDENTIFY, ["face_scan"]) is None
    assert await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=92168, at_once=12) is None

    await _job_rows(temp_db, "face_scan", costs=[20], started=20_000)
    found = await ledger.pace(Family.IDENTIFY, ["face_scan"])
    assert found is not None and found.items == 20 and found.from_items


async def test_the_range_is_the_cheapest_and_dearest_stretch_divided_by_the_workers(
    ledger: Ledger, temp_db: Database
) -> None:
    """Twenty items costing ten seconds each and twenty costing thirty: the cheapest stretch is ten
    a file, the dearest thirty, and forty files at twelve at a time is between 33 and 100 seconds.

    Not divided by one: the price of a file is what a worker spends on it, and twelve workers
    spend it twelve at a time."""
    await _job_rows(temp_db, "face_scan", costs=[10] * 20 + [30] * 20)
    found = await ledger.pace(Family.IDENTIFY, ["face_scan"])
    assert found is not None
    assert (found.quick, found.middle, found.slow) == (10.0, 20.0, 30.0)

    estimate = await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=40, at_once=12)
    assert estimate is not None
    assert estimate.at_once == 12 and estimate.items == 40
    assert estimate.quick_seconds == int(40 * 10 / 12)
    assert estimate.slow_seconds == int(40 * 30 / 12)

    alone = await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=40, at_once=1)
    assert alone is not None and alone.slow_seconds == 40 * 30


async def test_a_few_dear_items_among_many_cheap_ones_are_inside_the_range(
    ledger: Ledger, temp_db: Database
) -> None:
    """What the rest costs is a SUM, and a sum lands near the mean. A stretch of long videos among
    photographs puts the mean far past the third quarter of single items, so a range quoted between
    the quarters of single items would miss every such pass on the low side."""
    await _job_rows(temp_db, "face_scan", costs=[1] * 90 + [60] * 20 + [1] * 90)
    estimate = await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=200, at_once=1)
    assert estimate is not None
    total = 90 * 1 + 20 * 60 + 90 * 1
    assert estimate.quick_seconds <= total <= estimate.slow_seconds


async def test_a_young_run_is_priced_from_the_history(ledger: Ledger, temp_db: Database) -> None:
    await _job_rows(temp_db, "face_scan", costs=[6] * 40)
    ledger.started("face_scan")
    run = ledger.open_run(Family.IDENTIFY)
    assert run is not None
    estimate = await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=24, at_once=12)

    assert estimate is not None
    assert (estimate.quick_seconds, estimate.slow_seconds) == (12, 12)


async def test_a_job_that_carried_many_files_is_weighed_by_them(
    ledger: Ledger, temp_db: Database
) -> None:
    """A scan's walk carries thousands of files, so its seconds divided by one would price every
    file in the library at the cost of a whole walk, and counting it as ONE observation would let
    a handful of walks outvote every file they found."""
    await _job_rows(temp_db, "scan", costs=[1000], units=100)
    found = await ledger.pace(Family.SCAN, ["scan"])
    assert found is not None
    assert found.items == 100, "one row, a hundred files"
    assert found.middle == 10.0, "ten seconds a file, not a thousand"


async def test_a_settings_change_ends_the_sample(ledger: Ledger, temp_db: Database) -> None:
    """A pace measured under the old numbers is not this machine's pace. The moment is noted on
    the pool's own tick, which is the one place the live settings arrive."""
    now = int(time.time())
    await _job_rows(temp_db, "face_scan", costs=[20] * 30, started=now - 10_000)
    assert await ledger.pace(Family.IDENTIFY, ["face_scan"]) is not None

    await ledger.settle({}, settings={"jobs together": 8})
    await ledger.settle({}, settings={"jobs together": 12})
    assert await ledger.pace(Family.IDENTIFY, ["face_scan"]) is None


async def test_work_costing_under_a_second_is_priced_from_the_runs_instead(
    ledger: Ledger, temp_db: Database
) -> None:
    """The job clock is whole SECONDS, so a hundred thousand thumbnails measured at nought is no
    time at all, worse than saying nothing. The run record's worker time is to the millisecond
    and stands in for exactly that case."""
    await _job_rows(temp_db, "thumbnail", costs=[0] * 40)
    assert await ledger.pace(Family.GENERATE, ["thumbnail"]) is None

    for _ in range(50):
        ledger.finished("thumbnail", duration_ms=300, ok=True, media_type="video")
    await ledger.settle({"thumbnail": 0}, settings={})

    found = await ledger.pace(Family.GENERATE, ["thumbnail"])
    assert found is not None and not found.from_items
    assert found.middle == pytest.approx(0.3)
    assert found.items == 50


async def test_a_pass_that_finishes_records_one_ran_event_with_its_counts(
    ledger: Ledger, temp_db: Database
) -> None:
    """One `ran` event per finished pass, in the transaction that closes the row: the run as its
    subject under the family's word, Sift as the actor, the run's counts in the payload."""
    ledger.started("probe")
    ledger.finished("probe", duration_ms=10, ok=True, media_type="video", size_bytes=7, arrived=1)
    ledger.finished("probe", duration_ms=10, ok=False, media_type="image", size_bytes=3)
    await ledger.settle({"probe": 2}, settings={})
    assert await temp_db.fetch_all("SELECT id FROM workbench_decisions WHERE verb = 'ran'") == []

    await ledger.settle({"probe": 0}, settings={})

    (run,) = await ledger.recent()
    (event,) = await temp_db.fetch_all(
        "SELECT id, actor_kind, payload FROM workbench_decisions WHERE verb = 'ran'"
    )
    assert event["actor_kind"] == "sift"
    said = json.loads(event["payload"])
    assert said["family"] == "scan" and said["files"] == 2 and said["bytes"] == 10
    assert said["jobs_done"] == 1 and said["jobs_failed"] == 1
    # And how many were new to the library, which a scan's line is read for (`JobContext.arrived`).
    assert said["new"] == 1
    (subject,) = await temp_db.fetch_all(
        "SELECT kind, subject_id, name FROM workbench_decision_subjects WHERE decision_id = ?",
        (event["id"],),
    )
    assert tuple(subject) == ("run", run.id, "Scan")


async def test_a_pass_somebody_pressed_is_ran_by_them_and_kept_on_the_row(
    ledger: Ledger, temp_db: Database
) -> None:
    """A pass a person pressed names them. The run opened from a
    job nobody asked for (a file arriving) and a press landed while it was draining: the press is
    still what names the run, and a second person pressing after that does not take it over."""
    await _a_user(temp_db, "user-first")
    ledger.started("probe")
    ledger.started("scan", requested_by="user-first")
    ledger.started("scan", requested_by="user-second")
    ledger.finished("scan", duration_ms=10, ok=True)
    await ledger.settle({"scan": 0, "probe": 0}, settings={})

    (run,) = await ledger.recent()
    assert run.requested_by == "user-first"
    (event,) = await temp_db.fetch_all(
        "SELECT actor_kind, actor_id FROM workbench_decisions WHERE verb = 'ran'"
    )
    assert tuple(event) == ("user", "user-first")


async def test_a_pass_whose_presser_was_removed_is_ran_by_sift_and_still_closes(
    ledger: Ledger, temp_db: Database
) -> None:
    """The event's user is a foreign key, so a user removed during an hours-long pass would
    fail the closing transaction on every tick. The line says Sift; the row keeps the id."""
    ledger.started("scan", requested_by="user-gone")
    ledger.finished("scan", duration_ms=10, ok=True)
    await ledger.settle({"scan": 0}, settings={})

    (run,) = await ledger.recent()
    assert run.finished_at is not None and run.requested_by == "user-gone"
    (event,) = await temp_db.fetch_all(
        "SELECT actor_kind FROM workbench_decisions WHERE verb = 'ran'"
    )
    assert event["actor_kind"] == "sift"


async def _a_user(database: Database, user_id: str) -> None:
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, ?, 'x', 'admin', 1)",
        (user_id, user_id),
    )


async def test_a_pass_nobody_pressed_is_ran_by_sift(ledger: Ledger, temp_db: Database) -> None:
    """A run fed only by jobs that carry no requester (a schedule, a file arriving) is Sift's,
    and the row says nobody rather than guessing."""
    ledger.started("thumbnail", requested_by=None)
    ledger.finished("thumbnail", duration_ms=10, ok=True)
    await ledger.settle({"thumbnail": 0}, settings={})

    (run,) = await ledger.recent()
    assert run.requested_by is None
    (event,) = await temp_db.fetch_all(
        "SELECT actor_kind, actor_id FROM workbench_decisions WHERE verb = 'ran'"
    )
    assert event["actor_kind"] == "sift"


async def test_housekeeping_that_drains_records_no_ran_event(
    ledger: Ledger, temp_db: Database
) -> None:
    """`other` is not a pass: a transcode per video opened would be a feed line per video."""
    ledger.started("backup_run")
    ledger.finished("backup_run", duration_ms=10, ok=True)
    await ledger.settle({"backup_run": 0}, settings={})

    assert await ledger.recent()
    assert await temp_db.fetch_all("SELECT id FROM workbench_decisions WHERE verb = 'ran'") == []


async def test_a_run_before_products_were_kept_answers_by_family_and_is_not_migrated(
    temp_db: Database,
) -> None:
    """A run records which products it was for (`made_for`). Runs from before that are left as
    they were (NULL, not an empty list), and still answer for their family, while a run known to
    have been for other products does not."""
    await temp_db.initialize_schema()
    await temp_db.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at)"
        " VALUES ('01OLDRUN', 'identify', 100, 110, 110)"
    )
    book = Ledger(temp_db, families_of=FAMILIES, products_of={"face_scan": ("faces",)})
    book.started("face_scan")
    book.finished("face_scan", duration_ms=5.0, ok=True)
    await book.settle({}, settings={})

    faces = await book.last_run_for(["faces"], Family.IDENTIFY)
    watermarks = await book.last_run_for(["watermarks"], Family.IDENTIFY)
    assert faces is not None and faces.made_for == ("faces",)
    assert watermarks is not None and watermarks.id == "01OLDRUN", "the old run, by family"
    assert watermarks.made_for is None, "not migrated"
    # The same asks in one statement answer in their order; a family never run is None.
    asked = [(["faces"], Family.IDENTIFY), (["watermarks"], Family.IDENTIFY), (["x"], Family.SCAN)]
    assert [run and run.id for run in await book.last_runs_for(asked)] == [
        faces.id,
        "01OLDRUN",
        None,
    ]
    assert await book.last_runs_for([]) == []


async def test_a_runs_line_is_named_after_the_task_it_was_for(temp_db: Database) -> None:
    """Music's press is a Generate-family run, and its line must not read "You ran Generate in 6 s:
    192 files". A run is named after the task its products belong to, by the task registry's title;
    one made for several tasks' products after the one pressed, else by its family; one that
    recorded no product (as an older run did not), by family."""
    import sift.main  # noqa: F401 (every task declared, so the registry has their titles)
    from sift.kernel.jobs.schedules import get_schedule

    await temp_db.initialize_schema()
    book = Ledger(
        temp_db,
        families_of={
            "generate_file": Family.GENERATE,
            "thumbnail": Family.GENERATE,
            "identify_file": Family.IDENTIFY,
            "watermark_read": Family.IDENTIFY,
        },
        products_of={"watermark_read": ("watermarks",)},
    )
    book.learn_tasks({"music": ("music",), "faces": ("faces",), "watermarks": ("watermarks",)})

    async def named() -> str:
        rows = await temp_db.fetch_all(
            "SELECT s.name FROM workbench_decision_subjects s"
            " JOIN workbench_decisions d ON d.id = s.decision_id"
            " WHERE d.verb = 'ran' ORDER BY d.id DESC LIMIT 1"
        )
        return str(rows[0]["name"])

    def title(task_id: str) -> str:
        task = get_schedule(task_id)
        assert task is not None
        return task.title

    book.started("generate_file", products=["music"])
    await book.settle({}, settings={})
    assert await named() == title("music"), "Music's press is Music's line, not Generate's"

    book.started("identify_file", requested_by="acct-1", products=["faces"])
    book.started("watermark_read")
    await book.settle({}, settings={})
    assert await named() == title("faces"), "a shared run is named after the task pressed"

    book.started("identify_file", products=["faces"])
    book.started("watermark_read")
    await book.settle({}, settings={})
    assert await named() == "Identify", "nobody pressed either: its family, as before"

    book.started("thumbnail")
    await book.settle({}, settings={})
    assert await named() == "Generate", "a run with no product recorded keeps its family"


async def test_a_run_of_one_pass_of_a_task_is_named_that_pass(temp_db: Database) -> None:
    """Generate's press makes pictures and fingerprints, two passes on Activity: a run of the
    fingerprints alone is Fingerprint's line, and one of both is Generate's unless the press named
    one."""
    import sift.main  # noqa: F401 (every task declared, so the registry has their titles)
    from sift.kernel.jobs.schedules import get_schedule

    book = Ledger(temp_db, families_of={"generate_file": Family.GENERATE})
    book.learn_tasks({"generate": ("thumbnails", "previews", "fingerprints"), "music": ("music",)})

    def named(*made: str, pressed: tuple[str, ...] = ()) -> str:
        run = Run(
            id="r", family=Family.GENERATE, started_at=0, machine="m", profile="p", version="v"
        )
        run.made_for.update(made)
        run.pressed_for.update(pressed)
        return book.run_name(run)

    assert named("fingerprints", pressed=("fingerprints",)) == "Fingerprint"
    assert named("fingerprints") == "Fingerprint", "a schedule's run is named alike"
    assert named("thumbnails", "previews") == "Generate"
    assert named("thumbnails", "fingerprints") == "Generate"
    assert named("thumbnails", "fingerprints", pressed=("fingerprints",)) == "Fingerprint"
    music = get_schedule("music")
    assert music is not None
    assert named("music") == music.title, "a task of one pass keeps its own title"


# --- priced by media kind ---------------------------------------------------------------------


async def _run_row(
    db: Database,
    *,
    files: dict[str, tuple[int, int]],
    seconds: int,
    started: int,
    stopped: bool = False,
) -> None:
    """A finished Generate run written straight into the table; `files` is kind -> (items, ms)."""
    await db.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, stopped,"
        " jobs_done, worker_ms, files, profile) VALUES (?, 'generate', ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            f"run-{started}",
            started,
            started + seconds,
            started + seconds,
            int(stopped),
            sum(n for n, _ms in files.values()),
            sum(ms for _n, ms in files.values()),
            json.dumps({kind: {"n": n, "bytes": 0, "ms": ms} for kind, (n, ms) in files.items()}),
            "abc123",
        ),
    )


async def test_a_run_over_videos_is_not_priced_from_a_run_over_photos(
    ledger: Ledger, temp_db: Database
) -> None:
    """Photographs at a twentieth of a second from the newest run, videos at six seconds from a
    stopped one before it: each kind at its own price, a mix by its shares."""
    await _run_row(temp_db, files={"video": (30, 180_000)}, seconds=20, started=1_000, stopped=True)
    await _run_row(temp_db, files={"image": (200, 10_000)}, seconds=2, started=2_000)

    async def priced(kinds: dict[str, float]) -> tuple[int, int]:
        found = await ledger.estimate(
            Family.GENERATE, ["thumbnail"], left=40, at_once=4, kinds=kinds
        )
        assert found is not None
        return found.quick_seconds, found.slow_seconds

    assert await priced({"video": 40}) == (60, 60)
    assert (await priced({"image": 40}))[1] <= 1
    assert (await priced({"video": 10, "image": 30}))[0] == int(40 * (0.25 * 6 + 0.75 * 0.05) / 4)


async def _page_of_estimates(ledger: Ledger) -> list[object]:
    return [
        await ledger.estimate(
            Family.GENERATE, ["thumbnail"], left=40, at_once=4, kinds={"video": 10, "image": 30}
        ),
        await ledger.estimate(Family.GENERATE, ["thumbnail"], left=40, at_once=4),
        await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=40, at_once=4),
    ]


async def test_a_page_reads_the_kept_prices_and_they_say_what_the_runs_said(
    ledger: Ledger, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prices are kept on the first tick and when a run closes; a page then reads one row set per
    family, never the runs, and says what reading the runs said."""
    await _run_row(temp_db, files={"video": (30, 180_000)}, seconds=20, started=1_000, stopped=True)
    await _run_row(temp_db, files={"image": (200, 10_000)}, seconds=2, started=2_000)
    await _job_rows(temp_db, "face_scan", costs=[3] * 30)
    walked = await _page_of_estimates(ledger)

    await ledger.settle({}, settings={})
    heard: list[str] = []
    judged = db_module._judged

    @contextmanager
    def counted(stage: str, statement: Any, *rest: Any, **options: Any) -> Iterator[Any]:
        heard.append(db_module.statement_name(statement))
        with judged(stage, statement, *rest, **options) as timing:
            yield timing

    monkeypatch.setattr(db_module, "_judged", counted)
    kept = await _page_of_estimates(ledger)

    assert kept == walked
    assert walked[0] is not None and walked[2] is not None
    assert len(heard) == 3 and not [one for one in heard if "work_runs" in one], heard
    # Work that is no long pass keeps no price: its estimate reads the runs, as before.
    assert await ledger.estimate(Family.OTHER, ["backup_run"], left=5, at_once=1) is None
    assert "work_prices" not in " ".join(heard[3:])


async def test_a_library_from_before_kept_prices_prices_from_its_runs_at_the_step(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    await temp_db.execute("DROP TABLE work_prices")
    await _run_row(temp_db, files={"image": (200, 10_000)}, seconds=2, started=2_000)
    # Work that is no long pass (a download, a backup) is priced from its runs when asked.
    await temp_db.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_done,"
        " profile) VALUES ('other-run', 'other', 1, 2, 2, 1, 'abc123')"
    )
    async with temp_db.write() as connection:
        await ledger_store.initialize(connection, on_disk=7)
        await ledger_store.initialize(connection, on_disk=8)

    rows = await temp_db.fetch_all("SELECT family, profile, kind, items FROM work_prices")
    assert sorted(tuple(row) for row in rows) == [
        ("generate", "abc123", "", 200),
        ("generate", "abc123", "image", 200),
    ]


def test_a_priced_range_always_holds_its_own_mean() -> None:
    """Twenty cheap items make the one whole stretch; the seven dear ones behind them are too few
    for a stretch of their own and still carry the mean to eight and a half. A range of one second
    to one second would leave its own middle out, so the slow end is the mean."""
    found = priced([(1.0, 20), (30.0, 7)])
    assert found is not None
    assert found.middle == pytest.approx(230 / 27)
    assert found.quick == 1.0 and found.slow == pytest.approx(found.middle)
    assert priced([(1.0, 19)]) is None


async def test_a_kind_nothing_has_priced_leaves_the_whole_unsaid(
    ledger: Ledger, temp_db: Database
) -> None:
    await _run_row(temp_db, files={"video": (30, 180_000)}, seconds=20, started=1_000)
    assert (
        await ledger.estimate(
            Family.GENERATE, ["thumbnail"], left=10, at_once=4, kinds={"video": 5, "gif": 5}
        )
        is None
    )


async def test_the_slow_end_divides_by_the_workers_the_runs_kept_busy(
    ledger: Ledger, temp_db: Database
) -> None:
    """Sixty videos of six worker seconds each took ninety seconds on the clock: four workers busy,
    not the twelve the pool has. The quick end assumes twelve, the slow end four."""
    await _run_row(temp_db, files={"video": (60, 360_000)}, seconds=90, started=1_000)
    found = await ledger.estimate(
        Family.GENERATE, ["thumbnail"], left=60, at_once=12, kinds={"video": 60}
    )
    assert found is not None
    assert (found.quick_seconds, found.slow_seconds) == (30, 90)


# --- the smaller answers the estimate is built from ---------------------------------------------


async def test_a_pace_asked_for_no_job_types_is_read_from_the_runs(ledger: Ledger) -> None:
    for _ in range(50):
        ledger.finished("thumbnail", duration_ms=300, ok=True, media_type="video")
    await ledger.settle({"thumbnail": 0}, settings={})

    found = await ledger.pace(Family.GENERATE, [])

    assert found is not None and not found.from_items
    assert found.items == 50


async def test_runs_from_before_a_settings_change_or_that_timed_nothing_price_nothing(
    ledger: Ledger,
) -> None:
    """A run under the old numbers is not this machine's pace now, and a run that finished no file
    or spent no measured time has no price per file to give."""
    ledger.started("thumbnail")
    older = ledger.open_run(Family.GENERATE)
    assert older is not None
    older.started_at -= 100
    for _ in range(50):
        ledger.finished("thumbnail", duration_ms=300, ok=True, media_type="video")
    await ledger.settle({}, settings={"jobs together": 8})
    await ledger.settle({}, settings={"jobs together": 12})
    ledger.finished("thumbnail", duration_ms=300, ok=True, media_type="video", units=0)
    await ledger.settle({}, settings={"jobs together": 12})
    # Between the two runs, whichever way the machine's clock stepped.
    ledger._settings_changed_at = older.started_at + 1

    assert await ledger.pace(Family.GENERATE, []) is None


async def test_each_kind_is_priced_from_the_newest_runs_that_did_enough_of_it(
    ledger: Ledger,
) -> None:
    """The newest run's two hundred and fifty videos are enough on their own, so the older run's
    are not read; a kind a run counted and did none of is not a price; and runs too small to fill
    the workers say nothing about how many the work keeps busy."""
    ledger.finished("thumbnail", duration_ms=5_000, ok=True, media_type="video", units=10)
    older = ledger.open_run(Family.GENERATE)
    assert older is not None
    # Earlier by a clear margin: a machine's clock can step backwards, and "newest" is by start.
    older.started_at -= 1000
    await ledger.settle({}, settings={})
    ledger.finished("thumbnail", duration_ms=250_000, ok=True, media_type="video", units=250)
    ledger.finished("thumbnail", duration_ms=10, ok=True, media_type="image", units=0)
    await ledger.settle({}, settings={})

    prices = await ledger.kind_prices(Family.GENERATE, at_once=200)

    assert set(prices.paces) == {"video"}
    assert prices.paces["video"].items == 250
    assert prices.busy is None


async def test_a_kind_keeps_its_price_however_many_runs_of_other_kinds_follow(
    ledger: Ledger,
) -> None:
    ledger.finished("thumbnail", duration_ms=20_000, ok=True, media_type="gif", units=20)
    older = ledger.open_run(Family.GENERATE)
    assert older is not None
    older.started_at -= 1000
    await ledger.settle({}, settings={})
    for _ in range(ledger_store.KIND_OVER_RUNS + 1):
        ledger.finished("thumbnail", duration_ms=1_000, ok=True, media_type="video", units=1)
        await ledger.settle({}, settings={})

    prices = await ledger.kind_prices(Family.GENERATE, at_once=1, kinds=["gif", "video"])
    found = await ledger.estimate(
        Family.GENERATE, ["thumbnail"], left=10, at_once=1, kinds={"gif": 10}
    )

    assert prices.paces["gif"].items == 20
    assert prices.paces["video"].items == ledger_store.KIND_OVER_RUNS
    assert found is not None and found.quick_seconds == 10


async def test_a_runs_report_says_what_its_failed_jobs_ended_with(ledger: Ledger) -> None:
    gone = "The folder stopped answering partway through the scan, so nothing in it was marked."
    ledger.finished("scan", duration_ms=3_000, ok=False, units=9, failed_with=gone)
    for name in ("one.mp4", "two.mp4"):
        ledger.finished("probe", duration_ms=10, ok=False, failed_with=f"FileNotFoundError: {name}")
    ledger.finished("probe", duration_ms=10, ok=False)
    await ledger.settle({}, settings={})

    (run,) = await ledger.recent(limit=1)
    said = report_text(run).splitlines()

    assert said[said.index("Tasks: 0 done, 4 failed") + 1 :][:2] == [
        "Why 2 failed: Sift couldn't find a file it needed. Someone may have moved "
        "or deleted it, or its drive isn't connected.",
        "Why 1 failed: Sift lost its connection to a folder during the scan. Scan "
        "the folder again when it's back.",
    ]


async def test_a_walks_report_says_no_kind_or_size_it_never_learned(ledger: Ledger) -> None:
    ledger.finished("scan", duration_ms=7_000, ok=False, units=168, failed_with="gone")
    ledger.finished("probe", duration_ms=40, ok=True, media_type="image", size_bytes=1_000_000)
    await ledger.settle({}, settings={})

    (run,) = await ledger.recent(limit=1)
    said = report_text(run)

    assert "Files: 1 image (1.0 MB)" in said
    assert "unknown" not in said and "0 B" not in said


async def test_a_done_scan_that_left_a_folder_unread_says_so_in_its_report(
    ledger: Ledger,
) -> None:
    unread = (
        "1 folder stopped answering partway through, so nothing in it was marked missing or"
        " unreadable."
    )
    ledger.finished("scan", duration_ms=3_000, ok=True, units=48, noted=unread)
    ledger.finished("scan", duration_ms=3_000, ok=True, units=9, noted="9 files to read.")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    run.started_at -= 60
    await ledger.settle({}, settings={})

    (record,) = await ledger.recent(limit=1)
    said = report_text(record).splitlines()

    assert said[said.index("Tasks: 2 done, 0 failed") + 1 :][:2] == [
        f"Ended with: {unread}",
        "Pace: 2.0 tasks/min",
    ]
    assert not any("files to read" in line for line in said)
    assert "Files:" not in "\n".join(said) and "B/min" not in "\n".join(said)


@pytest.mark.integration
async def test_a_ledger_from_before_the_endings_gets_the_column_and_keeps_its_runs(
    temp_db: Database,
) -> None:
    before = ledger_store._CREATE_TABLE.split("  made_for     TEXT,")[0] + "  made_for     TEXT\n)"
    assert "ended_with" not in before
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE IF EXISTS work_runs")
        await connection.execute(before)  # nosemgrep: sift-no-string-built-sql
        await connection.execute(
            "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_failed)"
            " VALUES ('R1', 'scan', 1, 2, 2, 1)"
        )
        await ledger_store.initialize(connection, on_disk=5)

    record = await Ledger(temp_db).get("R1")
    assert record is not None and record.jobs_failed == 1 and record.ended_with == {}
    assert "Why" not in report_text(record)


async def test_nothing_left_is_no_estimate(ledger: Ledger) -> None:
    assert await ledger.estimate(Family.GENERATE, ["thumbnail"], left=0, at_once=4) is None


def test_estimate_the_history_floor_stays_twenty() -> None:
    """Nineteen priced files are no pace."""
    assert ledger_module.FEWEST_ITEMS == 20
    assert priced([(1.0, 19)]) is None
    assert priced([(1.0, 20)]) is not None


async def test_only_the_runs_on_record_can_be_reported_on(ledger: Ledger) -> None:
    ledger.finished("probe", duration_ms=10, ok=True)
    await ledger.settle({}, settings={})
    (run,) = await ledger.recent()

    assert await ledger.recorded_among([]) == {}
    assert set(await ledger.recorded_among([run.id, "tidy", run.id])) == {run.id}


async def test_a_run_of_a_family_since_retired_is_reported_under_the_name_it_was_written_with(
    ledger: Ledger,
) -> None:
    """A row outlives the code that wrote it: the report carries the stored word rather than
    refusing the run."""
    from dataclasses import replace

    ledger.finished("probe", duration_ms=10, ok=True)
    await ledger.settle({}, settings={})
    (record,) = await ledger.recent()

    text = report_text(replace(record, family="retired_pass"))

    assert "retired_pass run" in text


@pytest.mark.parametrize(
    ("sample", "at", "cost"),
    [
        ([(3.0, 1)], 0.5, 3.0),
        ([(1.0, 3), (9.0, 1)], 0.5, 1.0),
        ([(9.0, 1), (1.0, 1)], 1.0, 9.0),
        ([(1.0, 1), (9.0, 100)], 0.5, 9.0),
    ],
)
def test_a_quantile_is_a_cost_that_was_measured_weighted_by_items(
    sample: list[tuple[float, int]], at: float, cost: float
) -> None:
    assert pacing._quantile(sample, at) == cost


async def test_a_run_mostly_stepped_back_is_kept_with_its_seconds_and_not_priced_from(
    ledger: Ledger,
) -> None:
    """Its pace was a share's, so a price from it would read every later estimate dearer."""
    await ledger.settle({}, settings={}, stepped_back=True)
    ledger.started("thumbnail")
    shared = ledger.open_run(Family.GENERATE)
    assert shared is not None
    shared.started_at -= 100
    shared.began -= 100
    assert ledger._ticked is not None
    ledger._ticked -= 80
    for _ in range(50):
        ledger.finished("thumbnail", duration_ms=300, ok=True, media_type="video")
    await ledger.settle({}, settings={"jobs together": 8}, stepped_back=False)

    (kept,) = await ledger.recent()
    assert kept.settings["jobs together"] == 8
    assert 79 <= int(kept.settings[ledger_store.STEPPED_BACK]) <= 81  # type: ignore[call-overload]
    assert await ledger.pace(Family.GENERATE, []) is None
    assert (await ledger.kind_prices(Family.GENERATE, at_once=1)).paces == {}

    for _ in range(50):
        ledger.finished("thumbnail", duration_ms=300, ok=True, media_type="video")
    await ledger.settle({}, settings={"jobs together": 8})
    found = await ledger.pace(Family.GENERATE, [])
    assert found is not None and found.items == 50, "a run at the full count is priced"


def _last_end(ledger: Ledger) -> int | None:
    return ledger._spans[-1][1]


async def test_jobs_inside_a_stepped_back_stretch_are_left_out_of_the_price(
    ledger: Ledger, temp_db: Database
) -> None:
    await ledger.settle({}, settings={}, stepped_back=True)
    assert _last_end(ledger) is None, "a stretch is open while the work is stepped back"
    await ledger.settle({}, settings={}, stepped_back=False)
    assert _last_end(ledger) is not None
    ledger._spans.append([10_000, 11_000])
    await _job_rows(temp_db, "face_scan", costs=[20] * 20)
    assert await ledger.pace(Family.IDENTIFY, ["face_scan"]) is None, "only ten are full speed"
    await _job_rows(temp_db, "face_scan", costs=[20] * 10, started=20_000)
    found = await ledger.pace(Family.IDENTIFY, ["face_scan"])
    assert found is not None and found.items == 20


async def test_a_type_and_kind_is_priced_from_ten_items_and_a_settings_change_forgets_it(
    ledger: Ledger,
) -> None:
    for _ in range(9):
        ledger.finished("thumbnail", duration_ms=2000, ok=True, media_type="video")
    ledger.finished("thumbnail", duration_ms=9000, ok=False, media_type="video")
    ledger.finished("scan", duration_ms=9000, ok=True, units=0)
    assert ledger.prices() == {}
    ledger.finished("thumbnail", duration_ms=4000, ok=True, media_type="video", units=4)
    # 22 seconds over 13 files, four of them one task's.
    assert ledger.prices() == {("thumbnail", "video"): 22 / 13, ("thumbnail", ""): 22 / 13}

    await ledger.settle({"thumbnail": 1}, settings={"jobs together": 8})
    await ledger.settle({"thumbnail": 1}, settings={"jobs together": 4})
    assert ledger.prices() == {}


async def test_a_pass_with_no_run_on_record_is_priced_from_what_it_has_finished(
    ledger: Ledger,
) -> None:
    """Ten thousand done in a first pass, so nothing kept: the open run's own items price it."""
    kinds = {"video": 1.0}
    assert await ledger.estimate(Family.IDENTIFY, ["face_scan"], left=42_802, at_once=4) is None
    for _ in range(10_000):
        ledger.finished("face_scan", duration_ms=2000, ok=True, media_type="video")
    _gone(ledger, Family.IDENTIFY, 300)
    found = await ledger.estimate(
        Family.IDENTIFY, ["face_scan"], left=42_802, at_once=4, kinds=kinds
    )
    assert found is not None and found.items == 200
    middle = 42_802 * 2.0 / (10_000 * 2.0 / 300)
    assert found.quick_seconds == pytest.approx(middle / time_left.RATIO, rel=0.01)
    assert found.slow_seconds == pytest.approx(middle * time_left.RATIO, rel=0.01)
    ledger.finished("thumbnail", duration_ms=2000, ok=True, media_type="video", units=0)
    run = ledger.open_run(Family.GENERATE)
    assert run is not None and run.files["video"].ms == 0, "a fileless job prices no kind"


async def test_a_pass_the_history_prices_is_not_priced_from_its_own_first_few_items(
    ledger: Ledger,
) -> None:
    for _ in range(20):
        ledger.finished("face_scan", duration_ms=2000, ok=True, media_type="video")
    await ledger.settle({}, settings={})
    for _ in range(10):
        ledger.finished("face_scan", duration_ms=20_000, ok=True, media_type="video")
    found = await ledger.estimate(
        Family.IDENTIFY, ["face_scan"], left=100, at_once=4, kinds={"video": 1.0}
    )
    assert found is not None and found.quick_seconds == 50, "the closed run's 2 s, not 20 s"


def _gone(ledger: Ledger, family: Family, seconds: float) -> None:
    run = ledger.open_run(family)
    assert run is not None
    run.began -= seconds


async def test_a_runs_realized_pace_is_its_priced_work_over_its_unpaused_minutes(
    ledger: Ledger,
) -> None:
    prices = {("probe", "image"): 2.0, ("probe", ""): 3.0}
    assert ledger.realized(Family.SCAN, prices, 600) is None
    ledger.started("probe")
    assert ledger.realized(Family.SCAN, prices, 600) is None, "under a minute is no pace"
    _gone(ledger, Family.SCAN, 120)
    assert ledger.realized(Family.SCAN, prices, 600) is None, "nothing done is no pace"
    for kind in ("image", "image", "video"):
        ledger.finished("probe", duration_ms=1000, ok=True, media_type=kind)
    assert ledger.realized(Family.SCAN, prices, 600) == pytest.approx(7 / 120, rel=0.01)
    assert ledger.realized(Family.SCAN, prices, 70) == pytest.approx(7 / 60, rel=0.02)
    assert ledger.realized(Family.SCAN, {}, 600) is None


async def test_a_finished_job_is_one_task_however_many_items_it_finished(ledger: Ledger) -> None:
    ledger.started("probe")
    ledger.finished("probe", duration_ms=1000, ok=True, media_type="image", units=3)
    minute = ledger.throughput(Family.SCAN)._minutes[-1]
    assert (minute[2], minute[5]) == (3, 1)


async def test_time_stepped_back_is_not_read_as_pace(ledger: Ledger) -> None:
    ledger.started("probe")
    _gone(ledger, Family.SCAN, 240)
    ledger.finished("probe", duration_ms=1000, ok=True, media_type="image")
    await ledger.settle({"probe": 1}, settings={}, stepped_back=True)
    assert ledger._ticked is not None
    ledger._ticked -= 120
    await ledger.settle({"probe": 1}, settings={}, stepped_back=False)
    pace = ledger.realized(Family.SCAN, {("probe", "image"): 1.0}, 600)
    assert pace == pytest.approx(1 / 120, rel=0.02)


async def test_a_run_has_stopped_for_as_long_as_since_its_last_job_or_its_start(
    ledger: Ledger,
) -> None:
    assert ledger.stopped_for(Family.SCAN) is None
    assert ledger.life(Family.SCAN) is None
    ledger.started("probe")
    _gone(ledger, Family.SCAN, 300)
    stopped = ledger.stopped_for(Family.SCAN)
    assert stopped is not None and stopped >= 300
    assert (ledger.life(Family.SCAN) or 0) >= 300
    ledger.finished("probe", duration_ms=1000, ok=False)
    assert (ledger.stopped_for(Family.SCAN) or 0) < 1


async def _said(temp_db: Database) -> list[tuple[object, ...]]:
    rows = await temp_db.fetch_all("SELECT quick, slow, low, high, left, stalled FROM said_times")
    return [tuple(row) for row in rows]


async def test_a_live_run_keeps_what_it_said_once_a_minute(
    ledger: Ledger, temp_db: Database
) -> None:
    await ledger.said(Family.SCAN, 60, 100, (0, 300), 40)
    assert await _said(temp_db) == [], "no run open, nothing to keep"
    ledger.started("probe")
    await ledger.said(Family.SCAN, 60, 100, (0, 300), 40)
    await ledger.said(Family.SCAN, 50, 90, (0, 300), 39)
    assert await _said(temp_db) == [(60, 100, 0, 300, 40, 0)]
    run = ledger.open_run(Family.SCAN)
    assert run is not None and run.said_at is not None
    run.said_at -= 60
    await ledger.said(Family.SCAN, None, None, None, 30)
    assert (None, None, None, None, 30, 1) in await _said(temp_db)
    # A rescan that found nothing has nothing left: done, not a minute stalled.
    run.said_at -= 60
    with capture_logs() as logs:
        await ledger.said(Family.SCAN, None, None, None, 0, files_left=0)
    assert [one["stalled"] for one in logs if one["event"] == "ledger.said"] == [False]
    assert (None, None, None, None, 0, 0) in await _said(temp_db)


async def test_a_change_of_words_inside_the_minute_is_a_line_and_is_not_scored(
    ledger: Ledger, temp_db: Database
) -> None:
    ledger.started("probe")
    with capture_logs() as logs:
        await ledger.said(Family.SCAN, 400, 700, (300, 900), 40)
        await ledger.said(Family.SCAN, 390, 690, (300, 900), 39)
        await ledger.said(Family.SCAN, 200, 380, (0, 600), 38)
        await ledger.said(Family.SCAN, 190, 370, (0, 600), 37)
        await ledger.said(Family.SCAN, None, None, None, 36, measuring=True)
    lines = [one["left"] for one in logs if one["event"] == "ledger.said"]
    assert lines == [40, 38, 36], "every change of words, and nothing else inside the minute"
    assert await _said(temp_db) == [(400, 700, 300, 900, 40, 0)], "the score keeps one a minute"


async def test_each_minute_said_is_a_log_line_with_its_figures_and_only_a_window_is_scored(
    ledger: Ledger, temp_db: Database
) -> None:
    ledger.started("probe")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    with capture_logs() as logs:
        await ledger.said(Family.SCAN, 60, 100, (0, 300), 40, done=7, pace=1.23456, work=99.9)
        run.said_at = None
        await ledger.said(Family.SCAN, 50, 50, None, 39, done=8, at_least=True)
        run.said_at = None
        await ledger.said(Family.SCAN, None, None, None, 38, done=9, measuring=True)
    lines = [one for one in logs if one["event"] == "ledger.said"]
    assert [(one["quick"], one["slow"], one["left"], one["done"]) for one in lines] == [
        (60, 100, 40, 7),
        (50, 50, 39, 8),
        (None, None, 38, 9),
    ]
    first = lines[0]
    assert (first["family"], first["run_id"], first["low"], first["high"]) == (
        "scan",
        run.id,
        0,
        300,
    )
    assert (first["pace"], first["work"], first["freed"], first["stalled"]) == (
        1.235,
        99,
        None,
        False,
    )
    assert [one["at_least"] for one in lines] == [False, True, False]
    # A floor and a row still measuring are no window to score the finish against.
    assert await _said(temp_db) == [(60, 100, 0, 300, 40, 0)]
    # Nothing in it is a field the log's redaction blanks.
    assert all("[redacted]" not in json.dumps(one, default=str) for one in lines)


async def test_a_run_is_scored_when_it_ends_and_its_report_says_how_right_it_was(
    ledger: Ledger, temp_db: Database
) -> None:
    ledger.started("probe")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    now = int(time.time())
    for at, low, high, stalled in (
        (now - 600, 300, 900, 0),
        (now - 300, 0, 60, 0),
        (now - 120, None, None, 1),
    ):
        await temp_db.execute(
            "INSERT INTO said_times VALUES (?, ?, NULL, NULL, ?, ?, 1, ?)",
            (run.id, at, low, high, stalled),
        )
    with capture_logs() as logs:
        await ledger.settle({}, settings={})

    (record,) = await ledger.recent()
    assert record.time_left == {"minutes": 2, "right": 50, "thirds": [100, 0, None], "stalled": 1}
    (ended,) = [one for one in logs if one["event"] == "ledger.run_finished"]
    assert (ended["right"], ended["thirds"], ended["minutes"]) == (50, [100, 0, None], 2)
    assert await _said(temp_db) == []
    said = report_text(record)
    assert "The time left Sift showed was right in 50% of the run's minutes." in said
    assert "The run waited for other work for 1 minute." in said
    longer = report_text(dataclasses.replace(record, time_left={"right": 91, "stalled": 3}))
    assert "The run waited for other work for 3 minutes." in longer
    unscored = report_text(dataclasses.replace(record, time_left=None))
    eco = report_text(dataclasses.replace(record, settings={ledger_store.STEPPED_BACK: 40}))
    assert "seconds in eco mode 40" in eco and ledger_store.STEPPED_BACK not in eco
    assert "time left" not in unscored and "other work" not in unscored


async def test_a_run_stopped_by_hand_is_not_held_to_its_early_end(
    ledger: Ledger, temp_db: Database
) -> None:
    ledger.started("probe")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    await temp_db.execute(
        "INSERT INTO said_times VALUES (?, ?, NULL, NULL, 3000, 4000, 1, 0)",
        (run.id, int(time.time()) - 60),
    )
    ledger.stopped_by_hand()
    with capture_logs() as logs:
        await ledger.settle({}, settings={})
    (record,) = await ledger.recent()
    assert record.stopped and record.time_left is None
    (ended,) = [one for one in logs if one["event"] == "ledger.run_finished"]
    assert "right" not in ended
    assert await _said(temp_db) == []


async def test_each_said_line_carries_the_runs_own_wall_seconds_a_file(ledger: Ledger) -> None:
    ledger.started("probe")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    with capture_logs() as logs:
        await ledger.said(Family.SCAN, 60, 100, (0, 300), 40)
        for _ in range(4):
            ledger.finished("probe", duration_ms=1000, ok=True, media_type="image")
        run.said_at = None
        run.began = time.monotonic() - 40
        await ledger.said(Family.SCAN, 60, 100, (0, 300), 36)
    first, second = [one for one in logs if one["event"] == "ledger.said"]
    assert first["each"] is None
    assert second["each"] == pytest.approx(10.0, abs=0.1)


async def test_a_run_s_last_line_says_how_often_it_opened_the_same_file(ledger: Ledger) -> None:
    probe = cast(Job, SimpleNamespace(type="probe", payload={}))
    ledger.opened(probe, "A", 1, "/lib/a.jpg")  # before any run: nobody's
    ledger.started("probe")
    for opens in (1, 2):
        ledger.opened(probe, "A", opens, "/lib/a.jpg")
    ledger.opened(probe, "B", 1, "/lib/b.jpg")
    with capture_logs() as logs:
        await ledger.settle({}, settings={})
    (ended,) = [one for one in logs if one["event"] == "ledger.run_finished"]
    opened = ended["opened"]
    assert (opened["once"], opened["three_or_more"], opened["by_kind"]) == (1, 1, {"probe": 4})
    assert opened["most"] == [{"asset_id": "A", "opens": 3, "path": "/lib/a.jpg"}]


async def test_a_run_is_scored_against_when_its_work_ended_not_when_its_batch_closed(
    ledger: Ledger, temp_db: Database
) -> None:
    ledger.started("probe")
    run = ledger.open_run(Family.SCAN)
    assert run is not None
    now = int(time.time())
    # Said 600 s before the close, its window 300 to 420 s: the work ended 200 s before the close.
    await temp_db.execute(
        "INSERT INTO said_times VALUES (?, ?, NULL, NULL, 300, 420, 1, 0)", (run.id, now - 600)
    )
    ledger._idle_since[Family.SCAN] = (time.monotonic() - 200, now - 200)
    await ledger.settle({}, settings={})
    (record,) = await ledger.recent()
    assert record.time_left is not None and record.time_left["right"] == 100


async def test_a_pass_out_of_work_is_not_ended_while_the_read_may_hand_it_more(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 120.0)
    assert ledger.nothing_left_since(Family.GENERATE) is None, "no run"
    ledger.started("thumbnail")
    ledger.started("probe")
    await ledger.settle({"thumbnail": 1, "probe": 5}, settings={})
    assert ledger.nothing_left_since(Family.GENERATE) is None, "work left"
    before = int(time.time())
    await ledger.settle({"probe": 5}, settings={})
    assert ledger.nothing_left_since(Family.GENERATE) is None, "the read goes on"
    await ledger.settle({}, settings={})
    ended = ledger.nothing_left_since(Family.GENERATE)
    assert ended is not None and before <= ended <= int(time.time())


async def test_the_next_start_forgets_what_interrupted_runs_said(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    await temp_db.execute("INSERT INTO said_times VALUES ('R1', 1, 1, 2, 0, 60, 1, 0)")
    await Ledger(temp_db).start()
    assert await _said(temp_db) == []


async def test_a_ledger_from_before_the_time_left_gets_its_column_and_table(
    temp_db: Database,
) -> None:
    before = ledger_store._CREATE_TABLE.split("  ended_with   TEXT,")[0] + "  ended_with   TEXT\n)"
    assert "time_left" not in before
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE IF EXISTS work_runs")
        await connection.execute("DROP TABLE IF EXISTS said_times")
        await connection.execute(before)  # nosemgrep: sift-no-string-built-sql
        await connection.execute(
            "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at)"
            " VALUES ('R1', 'scan', 1, 2, 2)"
        )
        await ledger_store.initialize(connection, on_disk=6)
        await ledger_store.initialize(connection, on_disk=6)

    record = await Ledger(temp_db).get("R1")
    assert record is not None and record.time_left is None
    assert await _said(temp_db) == []


class _Clock:
    """Both of the ledger's clocks, moved by hand."""

    def __init__(self) -> None:
        self.now = 1_000.0

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        return 1_800_000_000 + self.now


async def test_a_pass_is_one_run_through_its_gaps_and_while_the_read_feeds_it(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _Clock()
    for module in (ledger_module, ledger_estimates, ledger_run):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 120.0)
    ledger.started("thumbnail")
    ledger.finished("thumbnail", duration_ms=1000, ok=True, media_type="image")
    await ledger.settle({"thumbnail": 1}, settings={})
    first = ledger.open_run(Family.GENERATE)
    assert first is not None

    # Drained for a minute while the read still has work due: the same run.
    clock.now += 60
    await ledger.settle({"probe": 5}, settings={})
    clock.now += 60
    await ledger.settle({"probe": 5}, settings={})
    assert ledger.open_run(Family.GENERATE) is first
    # The read done too, and the gap not yet out: still the same run.
    clock.now += 60
    await ledger.settle({}, settings={})
    assert ledger.open_run(Family.GENERATE) is first
    # Work again inside the gap keeps it.
    ledger.finished("thumbnail", duration_ms=1000, ok=True, media_type="image")
    await ledger.settle({"thumbnail": 1}, settings={})
    assert ledger.open_run(Family.GENERATE) is first

    clock.now += 30
    await ledger.settle({}, settings={})
    clock.now += 121
    await ledger.settle({}, settings={})
    assert ledger.open_run(Family.GENERATE) is None
    (run,) = [one for one in await ledger.recent() if one.family == "generate"]
    # It ended when it last had work, not when the gap ran out.
    assert run.jobs_done == 2 and run.seconds == 210


async def test_the_rate_is_the_work_finished_over_the_time_it_had_work_due_across_runs(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _Clock()
    for module in (ledger_module, ledger_estimates, ledger_run):
        monkeypatch.setattr(module, "time", clock)
    assert ledger.rate(Family.GENERATE) is None
    await ledger.settle({"thumbnail": 1}, settings={"jobs together": 1})
    for _second in range(0, 150, 3):
        clock.now += 3
        ledger.finished("thumbnail", duration_ms=6000, ok=True, media_type="image")
        await ledger.settle({"thumbnail": 1}, settings={"jobs together": 1})
    # A run closed between does not start the rate again.
    await ledger.settle({}, settings={"jobs together": 1})
    assert ledger.open_run(Family.GENERATE) is None
    found = ledger.rate(Family.GENERATE)
    assert found is not None and found.per_second == pytest.approx(1 / 3)
    worked = ledger.rate(Family.GENERATE, time_left.WORK)
    assert worked is not None and worked.per_second == pytest.approx(2.0)
    # A settings change: nothing measured before it is quoted.
    await ledger.settle({"thumbnail": 1}, settings={"jobs together": 2})
    assert ledger.rate(Family.GENERATE) is None


async def test_stepping_back_is_no_settings_change_to_the_pace(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pool's tick hands the ledger the settings at the FULL worker count: a step back to 2
    of 8 workers left every price and pace measured so far standing (it cleared them before)."""

    from sift.kernel import attention, device_load
    from sift.slices import performance
    from sift.wiring import workers

    stepped = {"workers": 8}
    monkeypatch.setattr(
        attention.ATTENTION, "workers", lambda full, **_kw: stepped["workers"], raising=False
    )

    async def calm(**_kw: object) -> bool:
        return False

    monkeypatch.setattr(device_load.READER, "tick_off_loop", calm)
    monkeypatch.setattr(performance, "resolve_worker_count", lambda _raw, _hw: 8)
    config = workers._PoolConfig.__new__(workers._PoolConfig)

    async def nothing_set(_key: str) -> object:
        return None

    async def shared(_full: int, _now: int) -> int:
        return 0

    async def no_caps(_limits: dict[str, int], _now: int) -> None:
        return None

    async def divided(_now: int) -> dict[str, int]:
        return {}

    async def due() -> dict[str, int]:
        return {"thumbnail": 5}

    config._get_app = nothing_set  # type: ignore[assignment]
    config._hardware = None  # type: ignore[assignment]
    config._measuring = lambda: False
    config._accelerator = SimpleNamespace(encoder=None)  # type: ignore[assignment]
    config._queue = SimpleNamespace(due_by_type=due, passes_due=lambda _due: asyncio.sleep(0, {}))  # type: ignore[assignment]
    config._book = ledger
    # A sound library: the tick settles the ledger.
    config._store = SimpleNamespace(database=SimpleNamespace(damage=DamageWatch()))  # type: ignore[assignment]
    config._resize_shared = shared  # type: ignore[method-assign, assignment]
    config._own_caps = no_caps  # type: ignore[method-assign, assignment]
    config._divided = divided  # type: ignore[method-assign, assignment]
    await config()
    for _ in range(time_left.FEWEST_PRICED):
        ledger.finished("thumbnail", duration_ms=1000, ok=True, media_type="image")
    assert ledger.prices()

    stepped["workers"] = 2
    await config()
    assert ledger.prices(), "a step back is not a settings change"
    assert ledger._settings["previews together"] == 4


async def test_an_items_price_with_no_read_beside_it_is_kept_apart(ledger: Ledger) -> None:
    """A pass's items cost more while the read runs beside them: what they cost once it has ended
    is kept apart, for the work left at its end."""
    await ledger.settle({"probe": 3, "thumbnail": 3}, settings={})
    ledger.started("thumbnail")
    for _ in range(10):
        ledger.finished("thumbnail", duration_ms=5000, ok=True, media_type="image")
    await ledger.settle({"thumbnail": 3}, settings={})
    for _ in range(10):
        ledger.finished("thumbnail", duration_ms=1000, ok=True, media_type="image")
    assert ledger.prices()[("thumbnail", "image")] == pytest.approx(3.0)
    assert ledger.prices(alone=True)[("thumbnail", "image")] == pytest.approx(1.0)
    assert not any(key[0] == "probe" for key in ledger.prices(alone=True))


async def test_a_row_with_no_line_of_its_own_is_written_down_as_the_screen_says_it(
    ledger: Ledger,
) -> None:
    """A pass waiting behind another has no run and no `ledger.said`: its words go in a
    `ledger.row` line on each change, once a minute while it has work, and not at all while it
    has never had any."""
    words: dict[str, Any] = {"unknown": None, "quick": None, "slow": None, "waiting": 9}
    counts: dict[str, Any] = {"done": 1, "total": 10}
    with capture_logs() as logs:
        ledger.row(Family.SEMANTIC, reason=None, outstanding=0, running=0, **words, **counts)
        waiting = "Waiting for Generate."
        ledger.row(Family.SEMANTIC, reason=waiting, outstanding=5, running=0, **words, **counts)
        ledger.row(Family.SEMANTIC, reason=waiting, outstanding=4, running=0, **words, **counts)
        ledger.row(Family.SEMANTIC, reason=None, outstanding=4, running=2, **words, **counts)
    rows = [one for one in logs if one["event"] == "ledger.row"]
    assert [(one["reason"], one["outstanding"]) for one in rows] == [(waiting, 5), (None, 4)]
    assert rows[0]["family"] == "semantic" and rows[0]["total"] == 10
    said, at = ledger._rows[Family.SEMANTIC]
    ledger._rows[Family.SEMANTIC] = (said, at - 60)
    with capture_logs() as logs:
        ledger.row(Family.SEMANTIC, reason=None, outstanding=4, running=2, **words, **counts)
    assert [one["event"] for one in logs] == ["ledger.row"], "once a minute while it has work"
    with capture_logs() as logs:
        ledger.row(Family.SEMANTIC, reason=None, outstanding=0, running=0, **words, **counts)
        ledger._rows[Family.SEMANTIC] = (ledger._rows[Family.SEMANTIC][0], at - 120)
        ledger.row(Family.SEMANTIC, reason=None, outstanding=0, running=0, **words, **counts)
    assert len(logs) == 1, "a row with no work is said once, when it changes"


# --- prices made one way -----------------------------------------------------------------------


def test_items_made_another_way_never_share_a_price_with_those_before(temp_db: Database) -> None:
    """Faces on the GPU eight at a time, then on the processor one at a time, in the middle of a
    pass: the price is the newest way's alone, quoted once enough of them were timed."""
    # The prices are kept in memory: no table is read or written here.
    ledger = Ledger(
        temp_db, machine="a box", profile="abc123", version="0.1.0", families_of=FAMILIES
    )
    on_card = frozenset({"faces.recognizer@nvidiax8"})
    on_cpu = frozenset({"faces.recognizer@cpux1"})
    for _ in range(30):
        ledger.finished("face_scan", duration_ms=100, ok=True, media_type="image", made=on_card)
    assert ledger.prices()[("face_scan", "image")] == pytest.approx(0.1)

    for at in range(1, time_left.FEWEST_PRICED):
        ledger.finished("face_scan", duration_ms=900, ok=True, media_type="image", made=on_cpu)
        assert ("face_scan", "image") not in ledger.prices(), f"after {at} made the new way"
    ledger.finished("face_scan", duration_ms=900, ok=True, media_type="image", made=on_cpu)
    assert ledger.prices()[("face_scan", "image")] == pytest.approx(0.9)
    assert ledger.prices()[("face_scan", time_left.ANY_KIND)] == pytest.approx(0.9)

    # Work that ran no model leaves the way it was priced as it was.
    ledger.finished("face_scan", duration_ms=900, ok=True, media_type="image")
    assert ledger.prices()[("face_scan", "image")] == pytest.approx(0.9)


def test_a_model_run_in_a_job_says_how_it_was_made() -> None:
    made: set[str] = set()
    token = time_left.MADE_WITH.set(made)
    try:
        time_left.made_with("faces.recognizer@nvidiax8")
    finally:
        time_left.MADE_WITH.reset(token)
    time_left.made_with("outside any job")
    assert made == {"faces.recognizer@nvidiax8"}


FILE_TASK = time_left.task_of("thumbnail", ["previews", "sprites"])


async def _press(ledger: Ledger, *, left: int = 100, since: float = 0.0) -> tuple[int, int] | None:
    found = await ledger.estimate(
        Family.GENERATE, ["thumbnail"], left=left, at_once=1, tasks={FILE_TASK: left}, since=since
    )
    return None if found is None else (found.quick_seconds, found.slow_seconds)


def _tasks(ledger: Ledger, made: frozenset[str] = frozenset(), *, ok: bool = True) -> None:
    for _ in range(40):
        ledger.finished(
            "thumbnail",
            duration_ms=5_000,
            ok=ok,
            failed_with=None if ok else "unreadable",
            products=["sprites", "previews"],
            made=made,
        )


async def test_a_press_is_priced_by_its_history_until_its_own_tasks_end(
    ledger: Ledger, temp_db: Database
) -> None:
    assert await _press(ledger) is None
    await _job_rows(temp_db, "thumbnail", costs=[10] * 40)
    await ledger._keep_prices(Family.GENERATE)
    quick, slow = await _press(ledger) or (0, 0)
    assert quick == int(1000 / time_left.RATIO) and slow == int(1000 * time_left.RATIO)
    kept = await temp_db.fetch_all("SELECT kind FROM work_prices WHERE kind LIKE '*%'")
    assert sorted(str(row["kind"]) for row in kept) == ["*", "*thumbnail"]
    rows = await ledger._kept(Family.GENERATE) or {}
    assert pacing._kept_kind_prices(rows, 1).paces == {}, "a type is no media kind"

    _tasks(ledger, ok=False)
    again = await _press(ledger)
    assert again is not None and again != (quick, slow), "a task that failed is a task timed"
    assert (await _press(ledger, left=200) or (0, 0))[0] == pytest.approx(2 * again[0], abs=1)


async def test_a_press_is_not_priced_by_tasks_made_under_other_settings(ledger: Ledger) -> None:
    _tasks(ledger, frozenset({"card"}))
    assert await _press(ledger) is not None
    ledger.finished(
        "thumbnail",
        duration_ms=5_000,
        ok=True,
        products=["sprites", "previews"],
        made=frozenset({"processor"}),
    )
    assert await _press(ledger) is None, "made another way now"

    _tasks(ledger, frozenset({"processor"}))
    await ledger.settle({"thumbnail": 1}, settings={"jobs together": 8})
    assert await _press(ledger) is not None
    await ledger.settle({"thumbnail": 1}, settings={"jobs together": 12})
    assert await _press(ledger) is None


LIGHT_TASK = time_left.task_of("thumbnail", ["thumbnails"])


async def test_a_press_keeps_its_times_when_only_some_files_run_a_model(ledger: Ledger) -> None:
    """A reader runs only for a file the finder found text in: nothing was made another way."""
    finder, reader = "words.finder@cpux1", "words.reader@cpux1"
    for at in range(40):
        ledger.finished(
            "thumbnail",
            duration_ms=5_000,
            ok=True,
            products=["sprites", "previews"],
            made=frozenset({finder, reader} if at % 2 else {finder}),
        )
    assert await _press(ledger) is not None
    assert ("thumbnail", time_left.ANY_KIND) in ledger.prices()

    ledger.finished(
        "thumbnail",
        duration_ms=5_000,
        ok=True,
        products=["sprites", "previews"],
        made=frozenset({"words.reader@nvidiax8"}),
    )
    assert await _press(ledger) is None, "the reader runs on something else now"
    assert ("thumbnail", time_left.ANY_KIND) not in ledger.prices()


async def test_a_press_whose_few_light_tasks_wait_last_keeps_its_range(ledger: Ledger) -> None:
    """Ten tasks of a kind not timed yet, behind 990 of one that is: a few of the press at its
    start, and still a few of it with 400 left and with those ten alone."""

    async def said(heavy: int) -> object:
        tasks = {FILE_TASK: heavy, LIGHT_TASK: 10} if heavy else {LIGHT_TASK: 10}
        return await ledger.estimate(
            Family.GENERATE, ["thumbnail"], left=heavy + 10, at_once=8, tasks=tasks, since=0.0
        )

    for _ in range(20):
        ledger.finished("thumbnail", duration_ms=4_000, ok=True, products=["sprites", "previews"])
    assert await said(970) is not None
    for _ in range(580):
        ledger.finished("thumbnail", duration_ms=4_000, ok=True, products=["sprites", "previews"])
    assert await said(390) is not None, "the range went as the press shrank"
    for _ in range(390):
        ledger.finished("thumbnail", duration_ms=4_000, ok=True, products=["sprites", "previews"])
    assert await said(0) is not None


async def test_the_seconds_of_a_types_newest_items_are_told_however_few(ledger: Ledger) -> None:
    ledger.finished("thumbnail", duration_ms=2000, ok=True, media_type="video")
    ledger.finished("thumbnail", duration_ms=4000, ok=True, media_type="image")
    assert ledger.prices() == {}, "too few to price"
    assert ledger.timed("thumbnail") == [2.0, 4.0]
    assert ledger.timed("scan") == []


def test_a_runs_part_for_some_products_spans_their_first_start_and_last_end() -> None:
    spans = {"faces": (5, 9), "meaning": (2, 7), "sound": (1, 30)}
    assert own_part(spans, ["faces", "meaning", "never made"]) == (2, 9)
    assert own_part(spans, ["never made"]) is None
