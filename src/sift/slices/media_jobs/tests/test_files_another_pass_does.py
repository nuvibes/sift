# SPDX-License-Identifier: AGPL-3.0-or-later
"""Smart Search's files are described by Identify's tasks: its time is read from those."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import ledger_estimates, ledger_run, register_handler, time_left
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.media_jobs import activity_families, pooled
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.tests import replay


async def _nothing(_context: object) -> None:
    return None


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch, handlers: None) -> replay.Clock:
    register_handler("semantic_describe", _nothing, name="Describing", family=Family.SEMANTIC)
    register_handler("face_scan", _nothing, name="Finding faces", family=Family.IDENTIFY)
    register_handler("identify", _nothing, name="Identify", family=Family.IDENTIFY)
    register_handler(
        "identify_file",
        _nothing,
        name="Identifying",
        family=Family.IDENTIFY,
        carries_products=True,
    )
    found = replay.Clock()
    for module in (ledger_module, ledger_estimates, ledger_run, activity_families, pooled):
        monkeypatch.setattr(module, "time", found)
    pooled.FIRST_PRICED.clear()
    pooled._STEADY = time_left.Steady()
    return found


async def _semantic(
    book: Ledger,
    *,
    left: int,
    tasks: int,
    products: tuple[str, ...],
    own: int = 0,
    kind: str = "image",
) -> FamilyOfWork:
    """Smart Search's row with `left` files counted and `tasks` of Identify's queued for them."""
    return (await _rows(book, left, tasks, products, own, kind))["semantic"]


async def _rows(
    book: Ledger,
    left: int,
    tasks: int,
    products: tuple[str, ...],
    own: int = 0,
    kind: str = "image",
) -> dict[str, FamilyOfWork]:
    work = {
        "semantic_describe": KindOfWork(
            done=0, outstanding=own, failed=0, waiting=left, total=1000
        ),
        "identify_file": KindOfWork(done=0, outstanding=tasks, failed=0),
        # The run's own next walk, queued behind the tasks it handed out.
        "identify": KindOfWork(done=0, outstanding=1, failed=0),
    }
    line = LiveWork("identify_file", False, products, tasks, 0, running=4)
    return await _families(
        work,
        book,
        Switchboard(),
        replay._Pool(8),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        {"identify_file": {"running": 4}},
        held={},
        live=[line],
        kinds={"semantic_describe": {kind: float(left)}},
    )


def _finish(
    book: Ledger,
    clock: replay.Clock,
    products: tuple[str, ...],
    files: int,
    kind: str = "image",
    seconds: float = 2.0,
) -> None:
    """`files` files described four at a time, two seconds each."""
    for n in range(files):
        clock.now += seconds / 4
        book.finished(
            "identify_file",
            duration_ms=seconds * 1000,
            ok=True,
            media_type=kind,
            asset_id=f"f{n}",
            products=products,
        )


async def test_smart_search_alone_is_timed_by_the_tasks_that_describe_its_files(
    temp_db: Database, clock: replay.Clock
) -> None:
    """460 files described by themselves took 74 seconds and said 15 to 20 minutes, with
    Calculating between: no task of its own type ever finishes to say what one costs."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=replay.FAMILIES)
    alone = ("meaning",)
    row = await _semantic(book, left=460, tasks=460, products=alone)
    assert (row.quick_seconds, row.time_unknown) == (None, pooled.FIRST_FILES)
    _finish(book, clock, alone, 100)
    row = await _semantic(book, left=360, tasks=360, products=alone)
    assert row.quick_seconds is not None and row.slow_seconds is not None
    assert row.quick_seconds <= 180 <= row.slow_seconds, "360 files at two a second"


async def test_a_count_a_moment_behind_the_queue_leaves_the_time_standing(
    temp_db: Database, clock: replay.Clock
) -> None:
    """The library's count is seconds older than the queue's: with more files counted than have a
    task, the difference was priced as its own, had no price, and the row turned to Calculating
    and back 23 times in 80 seconds."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=replay.FAMILIES)
    alone = ("meaning",)
    _finish(book, clock, alone, 100)
    said = []
    for left, tasks in ((360, 352), (352, 352), (352, 340), (340, 340)):
        clock.now += 2
        said.append(await _semantic(book, left=left, tasks=tasks, products=alone))
    assert [one.time_unknown for one in said] == [None] * 4
    assert all(one.quick_seconds is not None for one in said)


async def test_the_videos_left_after_the_pictures_are_timed_as_videos(
    temp_db: Database, clock: replay.Clock
) -> None:
    """99 videos after 113 pictures said under a minute with four minutes left: the tasks were
    priced as one kind, at what the pictures just done had cost."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=replay.FAMILIES)
    alone = ("meaning",)
    _finish(book, clock, alone, 40, kind="video", seconds=20.0)
    _finish(book, clock, alone, 200)
    row = await _semantic(book, left=100, tasks=100, products=alone, kind="video")
    assert row.quick_seconds is not None and row.slow_seconds is not None
    assert row.quick_seconds <= 500 <= row.slow_seconds, "100 videos, four at a time, 20 s each"


async def test_a_run_with_no_file_left_of_its_own_says_nothing_of_a_time(
    temp_db: Database, clock: replay.Clock
) -> None:
    """Its next walk waits behind the tasks it handed out. Its record said a time was being
    worked out, and the row that draws both passes showed that in place of Smart Search's."""
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of=replay.FAMILIES)
    alone = ("meaning",)
    _finish(book, clock, alone, 100)
    rows = await _rows(book, 360, 360, alone)
    assert rows["identify"].record.left.total == 0
    assert rows["identify"].record.ends is None
    ends = rows["semantic"].record.ends
    assert ends is not None and ends.slow is not None
