# SPDX-License-Identifier: AGPL-3.0-or-later
"""A 136-second import of 36 files into a library whose Identify had 2,691 waiting for their task:
while only the arriving files run, the time left is theirs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import ledger_estimates, ledger_run, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.holding import Holding, Pause
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.switchboard import Switchboard
from sift.kernel.jobs.time_left import MEASURING, RATIO, Steady
from sift.slices.media_jobs import activity_families, pooled
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.job_types import PROBE
from sift.slices.media_jobs.pooled import FIRST_FILES
from sift.slices.media_jobs.presses import Presses
from sift.slices.media_jobs.router import FamilyOfWork, KindOfWork
from sift.slices.media_jobs.tests.replay import Clock

pytestmark = pytest.mark.integration

#: Seconds in, Identify's waiting and outstanding, and its run's files finished by then.
POLLS = ((17, 2729, 30, 0), (33, 2727, 40, 2), (71, 2727, 24, 33))
FINISHED = 136
STANDING = 2691
#: The modules whose clock prices a row.
TIMED = (ledger_module, ledger_estimates, ledger_run, pooled, activity_families)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """One clock for every module that prices a row, at the turn of a minute: a rate is kept by
    the minute, so a figure read on the wall clock moves with the second it is read in."""
    stand_in = Clock()
    stand_in.now = 20.0
    assert stand_in.monotonic() % 60 == 0
    for module in TIMED:
        monkeypatch.setattr(module, "time", stand_in)
    monkeypatch.setattr(pooled, "_STEADY", Steady())
    pooled.LAST_RAN.clear()
    return stand_in


async def _kept(_pause: Pause) -> None:
    return None


def _unkept_holding() -> Holding:
    """A pause nobody keeps: the fake pool reads none back."""
    return Holding(lambda: None, keep=_kept)


@dataclass
class _Pool:
    concurrency: int = 1
    limits: dict[str, int] = field(default_factory=dict)
    holding: Holding = field(default_factory=_unkept_holding)

    def found_nothing_within(self, seconds: float) -> bool:
        return False


async def _nothing(_context: object) -> None:
    return None


async def _ledger(temp_db: Database) -> Ledger:
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"facing": Family.IDENTIFY})
    await book.start()
    await temp_db.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_done,"
        " worker_ms, files) VALUES ('R1', 'identify', 1, 101, 101, 200, 40000, ?)",
        ('{"image": {"n": 200, "bytes": 0, "ms": 40000}}',),
    )
    return book


def _running_for(book: Ledger, clock: Clock, seconds: float, files: int) -> None:
    book._open.clear()
    book.started("facing")
    run = book.open_run(Family.IDENTIFY)
    assert run is not None
    run.began = clock.monotonic() - seconds
    for _ in range(files):
        book.finished("facing", duration_ms=12_000.0, ok=True, media_type="video")


async def _identify(book: Ledger, waiting: int, outstanding: int, **asked: object) -> FamilyOfWork:
    work = {
        "facing": KindOfWork(
            done=0, outstanding=outstanding, failed=0, waiting=waiting, total=waiting
        )
    }
    families = await _families(work, book, Switchboard(), held={}, **asked)  # type: ignore[arg-type]
    return families["identify"]


async def test_while_only_arriving_files_run_the_time_left_is_theirs(
    temp_db: Database, clock: Clock
) -> None:
    register_handler("facing", _nothing, name="Facing", family=Family.IDENTIFY, by_itself=True)
    book = await _ledger(temp_db)

    for seconds, waiting, outstanding, finished in POLLS:
        _running_for(book, clock, seconds, finished)
        arriving = waiting - STANDING
        row = await _identify(
            book,
            waiting,
            outstanding,
            standing={"facing": STANDING},
            arriving={"facing": {"video": arriving}},
        )
        left = FINISHED - seconds
        assert row.quick_seconds is None or row.quick_seconds <= left <= (row.slow_seconds or 0)
        assert row.for_task == "2,691 more wait until their own task runs."
        assert row.waiting == waiting

    # With a pool and no rate of its own measured yet, the row says so rather than guess. The
    # files finished above are a rate too, so the pool starts from none.
    book.throughput(Family.IDENTIFY).clear()
    before = await _identify(book, 2727, 24, pool=_Pool())
    assert (before.quick_seconds, before.time_unknown) == (None, FIRST_FILES)
    # Thirty files in five minutes of work due, fed as the pool feeds it: a tick of fifteen busy
    # seconds every fifteen seconds, three files of ten worker seconds each on every other one.
    # The pass alone keeps the one worker busy at 0.1 tasks a second, so its 2,727 files take
    # 27,270 seconds, and the row says the pass's own swing either side of that.
    for tick in range(1, 21):
        clock.now += 15.0
        book.throughput(Family.IDENTIFY).busy(clock.monotonic(), 15.0)
        if tick % 2 == 0:
            book.throughput(Family.IDENTIFY).done(clock.monotonic(), 3, worked=30.0, tasks=3)
    priced = await _identify(book, 2727, 24, pool=_Pool(), states={"facing": {"running": 1}})
    whole = 27_270
    assert (priced.quick_seconds, priced.slow_seconds) == (int(whole / RATIO), int(whole * RATIO))
    assert priced.for_task is None


async def test_with_no_arriving_file_left_to_price_the_time_says_what_waits(
    temp_db: Database, clock: Clock
) -> None:
    register_handler("facing", _nothing, name="Facing", family=Family.IDENTIFY, by_itself=True)
    book = await _ledger(temp_db)
    _running_for(book, clock, 71, 33)

    row = await _identify(book, STANDING, 1, standing={"facing": STANDING}, arriving={})

    assert (row.quick_seconds, row.slow_seconds) == (None, None)
    assert row.time_unknown == "2,691 wait until their own task runs."
    assert row.for_task is None


async def test_a_pass_nobody_runs_and_a_run_of_its_task_price_everything_waiting(
    temp_db: Database,
) -> None:
    register_handler("facing", _nothing, name="Facing", family=Family.IDENTIFY, by_itself=True)
    register_handler(
        "carrying", _nothing, name="Carrying", family=Family.IDENTIFY, carries_products=True
    )
    book = await _ledger(temp_db)
    split = {"standing": {"facing": STANDING}, "arriving": {"facing": {"video": 36}}}
    carried = [
        LiveWork(type="carrying", pressed=False, products=("faces",), again=False, count=2, since=0)
    ]

    idle = await _identify(book, 2727, 0, **split)
    pressed = await _identify(book, 2727, 24, presses={Family.IDENTIFY: Presses(live=3)}, **split)
    running = await _identify(book, 2727, 24, queue=object(), live=carried, **split)
    # A run somebody pressed, going beside the library's own work.
    beside = Presses(live=3, library=21)
    both = await _identify(book, 2727, 24, presses={Family.IDENTIFY: beside}, **split)

    for row in (idle, pressed, running, both):
        assert row.for_task is None and row.time_unknown is None
    assert idle.quick_seconds == both.quick_seconds == int(2727 * 0.2)


async def test_a_pass_says_how_many_of_its_waiting_files_nothing_will_start(
    temp_db: Database,
) -> None:
    """Files no live job is about wait for their task's own run, running or not: a pass with
    nothing outstanding and every waiting file among those starts nothing by itself."""
    register_handler("facing", _nothing, name="Facing", family=Family.IDENTIFY, by_itself=True)
    book = await _ledger(temp_db)

    resting = await _identify(book, 47, 0, standing={"facing": 47}, arriving={})
    arriving = await _identify(
        book, 83, 0, standing={"facing": 47}, arriving={"facing": {"video": 36}}
    )
    running = await _identify(
        book, 2727, 24, standing={"facing": STANDING}, arriving={"facing": {"video": 36}}
    )
    nothing = await _identify(book, 0, 0, standing={}, arriving={})

    assert (resting.waiting, resting.waiting_for_task) == (47, 47)
    assert (arriving.waiting, arriving.waiting_for_task) == (83, 47)
    assert running.waiting_for_task == STANDING
    assert nothing.waiting_for_task == 0


@pytest.mark.parametrize(
    ("standing", "said"),
    [({"preview": 4}, "4 more wait until their own task runs."), ({"thumbnail": 4}, None)],
)
async def test_files_standing_for_work_not_counted_yet_are_not_said_as_none_waiting(
    temp_db: Database, standing: dict[str, int], said: str | None
) -> None:
    """A row whose lines are made for the same files says how many wait by those lines alone."""
    for name in ("preview", "sprite", "thumbnail"):
        register_handler(name, _nothing, name=name, family=Family.GENERATE, by_itself=True)
    book = await _ledger(temp_db)
    work = {
        name: KindOfWork(done=5, outstanding=1, failed=0, waiting=5, total=10)
        for name in ("preview", "sprite")
    }

    families = await _families(work, book, Switchboard(), held={}, standing=standing)

    row = families["generate"]
    assert (row.waiting_files, row.for_task) == (5, said)


#: What Generate has left of each type: a picture's thumbnail each, and strips for a few videos.
PICTURES = 4000


async def _generate_beside_a_read(
    book: Ledger, clock: Clock, strips: int, standing: Mapping[str, int]
) -> list[FamilyOfWork]:
    """Generate's row each quarter minute of four beside a read of the same new files, two of its
    thumbnails done a second, `strips` scrubbing previews left and none of them made."""
    register_handler(PROBE, _nothing, name="Reading", family=Family.SCAN, by_itself=True)
    for job_type in ("picturing", "stripping"):
        register_handler(job_type, _nothing, name=job_type, family=Family.GENERATE, by_itself=True)
    book.learn_families(
        {PROBE: Family.SCAN, "picturing": Family.GENERATE, "stripping": Family.GENERATE}
    )
    rows = []
    for tick in range(1, 17):
        clock.now += 15.0
        left = PICTURES - 30 * tick
        for job_type, family in ((PROBE, Family.SCAN), ("picturing", Family.GENERATE)):
            book.throughput(family).busy(clock.monotonic(), 15.0)
            for _ in range(30):
                book.finished(job_type, duration_ms=500.0, ok=True, media_type="image")
        work = {
            PROBE: KindOfWork(done=1, outstanding=9, failed=0, waiting=left, total=PICTURES),
            "picturing": KindOfWork(done=1, outstanding=9, failed=0, waiting=left, total=PICTURES),
            "stripping": KindOfWork(done=0, outstanding=0, failed=0, waiting=strips, total=strips),
        }
        families = await _families(
            work,
            book,
            Switchboard(),
            _Pool(concurrency=4),  # type: ignore[arg-type]
            held={},
            states={PROBE: {"running": 2}, "picturing": {"running": 2}},
            kinds={
                PROBE: {"image": float(left)},
                "picturing": {"image": float(left)},
                "stripping": {"video": float(strips)},
            },
            standing=standing,
            arriving={"picturing": {"image": float(left)}},
        )
        assert families["scan"].running > 0
        rows.append(families["generate"])
    return rows


async def test_files_left_for_their_own_task_hold_no_time_back_from_the_files_running(
    temp_db: Database, clock: Clock
) -> None:
    """The strips wait for a press, so no price of theirs is coming: the thumbnails running beside
    the read are priced without them, at 3,520 files and two a second."""
    rows = await _generate_beside_a_read(
        await _ledger(temp_db), clock, strips=40, standing={"stripping": 40}
    )
    last = rows[-1]
    assert (last.quick_seconds, last.slow_seconds) != (None, None), last.time_unknown
    assert (last.quick_seconds or 0) <= 1760 <= (last.slow_seconds or 0)
    assert last.for_task == "40 more wait until their own task runs."


async def test_a_type_with_too_few_files_ever_to_price_holds_no_time_back(
    temp_db: Database, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pooled, "SETTLE_AFTER", 120.0)
    rows = await _generate_beside_a_read(await _ledger(temp_db), clock, strips=4, standing={})
    assert rows[-1].quick_seconds is not None, rows[-1].time_unknown
    # Two minutes to a rate, and two more for the cost of a task to settle.
    assert {row.quick_seconds for row in rows[:14]} == {None}


async def test_a_type_with_enough_files_to_price_is_waited_for(
    temp_db: Database, clock: Clock
) -> None:
    rows = await _generate_beside_a_read(await _ledger(temp_db), clock, strips=40, standing={})
    assert (rows[-1].quick_seconds, rows[-1].time_unknown) == (None, MEASURING)
