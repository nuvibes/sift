# SPDX-License-Identifier: AGPL-3.0-or-later
"""While what is left is counted again after a task has ended, only that task's pass is still said
to be under way."""

from __future__ import annotations

import asyncio
import time

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.switchboard import Switchboard
from sift.kernel.jobs.work_ahead import Ahead, WorkAhead
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.activity_records import counted_anew
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.reading import _ended_since, _last_runs


async def _nothing(_context: object) -> None:
    return None


@pytest.mark.parametrize(
    ("ended", "state"), [("flashing", "working"), ("stash_arrived", "idle"), (None, "working")]
)
async def test_another_task_s_end_leaves_a_pass_at_rest_as_it_is(
    temp_db: Database, ended: str | None, state: str
) -> None:
    """Generate, Fingerprint and Identify each flashed In progress for a second when what Stash
    kept was imported, their own runs over and waiting out the gap that closes them."""
    register_handler("flashing", _nothing, name="Flashing", family=Family.GENERATE)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"flashing": Family.GENERATE})
    book.finished("flashing", duration_ms=1000, ok=True, media_type="image")
    row = (
        await _families(
            {"flashing": KindOfWork(done=7, outstanding=0, failed=0, waiting=3, total=10)},
            book,
            Switchboard(),
            standing={"flashing": 3},
            recount=1.0,
            ended=None if ended is None else {ended},
        )
    )["generate"]
    assert row.record.state == state


@pytest.mark.parametrize(("ended", "done"), [({"flashing"}, 7), ({"stash_arrived"}, 0)])
async def test_a_pressed_run_is_under_way_until_what_it_left_is_counted(
    temp_db: Database, ended: set[str], done: int
) -> None:
    """Work that starts only on a press is on while its run goes on. As the run ended the row fell
    back to files left and a Run now, for files that were done."""
    register_handler("flashing", _nothing, name="Flashing", family=Family.GENERATE)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"flashing": Family.GENERATE})
    book.finished("flashing", duration_ms=1000, ok=True, media_type="image")
    board = Switchboard()

    async def pressed_only() -> bool:
        return False

    board.declare_shown(pressed_only, "flashing")
    row = (
        await _families(
            {"flashing": KindOfWork(done=7, outstanding=0, failed=0, waiting=3, total=10)},
            book,
            board,
            standing={"flashing": 3},
            recount=1.0,
            ended=ended,
        )
    )["generate"]
    part = next(one for one in row.parts if one.type == "flashing")
    assert (part.on, row.record.done) == (done > 0, done)
    assert row.record.state == ("working" if done else "idle")


async def test_a_pass_another_s_tasks_did_is_under_way_until_it_is_counted(
    temp_db: Database,
) -> None:
    """Generate's run makes fingerprints beside its pictures, so no run of Fingerprint's is open."""
    register_handler("fingerprint_file", _nothing, name="Reading", family=Family.FINGERPRINT)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"make_files": Family.GENERATE})
    left = {
        "fingerprint_file": KindOfWork(done=7, outstanding=0, failed=0, waiting=3, total=10),
    }

    async def state() -> tuple[str, int]:
        rows = await _families(
            left,
            book,
            Switchboard(),
            standing={"fingerprint_file": 3},
            recount=1.0,
            ended={"fingerprint_file"},
        )
        row = rows["fingerprint"]
        return row.record.state, row.outstanding

    assert await state() == ("idle", 0), "no run made any"
    both = ["thumbnails", "fingerprints"]
    book.finished("make_files", duration_ms=1000, ok=True, media_type="image", products=both)
    assert book.open_run(Family.FINGERPRINT) is None
    assert await state() == ("working", 1), "its time stays with it"


async def test_what_a_pressed_run_s_tasks_made_ended_with_them(temp_db: Database) -> None:
    """One task makes several products and is counted under none: Fingerprint, run on a press, said
    "88 files left" beside a Run now for the second between its end and the count."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"make_files": Family.GENERATE})
    book.finished(
        "make_files", duration_ms=1000, ok=True, media_type="image", products=["fingerprints"]
    )
    now = time.time()
    behind = Ahead(settled=False, ended=frozenset({"make_files"}), counted_at=now - 5)
    assert _ended_since(behind, book) == {"make_files", "fingerprint_file"}
    after = Ahead(settled=False, ended=frozenset({"scan"}), counted_at=now + 5)
    assert _ended_since(after, book) == {"scan"}, "made before the count, so it is in it"


async def test_the_kinds_that_ended_since_the_count_are_named() -> None:
    ahead = WorkAhead()

    async def seven() -> int:
        return 7

    ahead.register("thumbnail", seven)
    ahead.observe([], {"thumbnail": 1, "stash_arrived": 4})
    assert (await ahead.counted()).ended == frozenset()
    ahead.observe([], {"thumbnail": 1, "stash_arrived": 5})
    assert (await ahead.counted()).ended == {"stash_arrived"}


async def test_the_last_run_is_the_one_that_just_ran_out_of_work(temp_db: Database) -> None:
    """A run stays open for a gap in case more comes, and its row said the run before it, "Last
    run: 2 hours ago", for a run that had just ended."""
    register_handler("make_files", _nothing, name="Making", family=Family.GENERATE)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"make_files": Family.GENERATE})
    book.finished(
        "make_files", duration_ms=1000, ok=True, media_type="image", products=["fingerprints"]
    )
    assert "fingerprint" not in await _last_runs(book, []), "it has work to come"
    await book.settle({}, settings={})
    assert book.open_run(Family.FINGERPRINT) is not None
    assert (await _last_runs(book, []))["fingerprint"].outcome == "done"
    waits = LiveWork("make_files", True, ("fingerprints",), count=1, since=0)
    assert "fingerprint" not in await _last_runs(book, [waits]), "a paused rest is still its run"


@pytest.mark.parametrize(
    ("anew", "said"), [((), (7, 10, None)), (("flashing",), (0, 0, "counting"))]
)
async def test_a_press_that_gives_a_pass_other_files_shows_none_of_the_old_count(
    temp_db: Database, anew: tuple[str, ...], said: tuple[int, int, str | None]
) -> None:
    """A switch to new models was pressed on a library described whole: its row said "2,735 of
    2,735 files" while the first of them was being described again."""
    register_handler("flashing", _nothing, name="Flashing", family=Family.GENERATE)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"flashing": Family.GENERATE})
    rows = await _families(
        {"flashing": KindOfWork(done=7, outstanding=3, failed=0, waiting=3, total=10)},
        book,
        Switchboard(),
        states={"flashing": {"running": 1, "queued": 2}},
        recount=1.0,
        ended=set(),
    )
    row = counted_anew(rows, anew)["generate"]
    unknown = None if row.record.ends is None else row.record.ends.unknown
    assert row.record.state == "working"
    assert (row.record.done, row.record.total) == said[:2]
    assert (unknown == "counting") is (said[2] == "counting")


async def test_what_a_press_asked_anew_is_said_until_the_count_after_it_lands() -> None:
    ahead = WorkAhead(fresh_for=3600.0)
    described = 7

    async def lacking() -> int:
        return described

    ahead.register("describe", lacking)
    assert (await ahead.counted()).asked_anew == frozenset()
    described = 2735
    ahead.moved_by_hand("describe")
    assert (await ahead.counted()).asked_anew == {"describe"}
    for _ in range(20):
        await asyncio.sleep(0)
    found = await ahead.counted()
    assert (found.asked_anew, found.waiting) == (frozenset(), {"describe": 2735})
