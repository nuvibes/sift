# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press over some folders played on a fake clock: its rows in a real queue, its tasks finished by
eight workers, each time left set beside the seconds that were really left. The same run reads the
same however it was weighed."""

from __future__ import annotations

import heapq
import json
import math
import random
import time
from dataclasses import dataclass, field, replace

import pytest

# The `ran` event lands in the workbench's table.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    ledger,
    ledger_estimates,
    ledger_run,
    queue_core,
    register_handler,
    registered_families,
    time_left,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices.importing.jobs import WEIGHED_AS_WALKED
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.pooled import FIRST_FILES
from sift.slices.media_jobs.presses import read_presses
from sift.slices.media_jobs.router import KindOfWork
from sift.slices.media_jobs.tests.replay import Clock, _nothing, _Pool

PAGE = 1000
MODEL = "a-model"
WORKERS = 8
#: Seconds a worker takes: the thumbnail the scan makes, a video's task, a picture's.
THUMBNAIL, VIDEO, PICTURE = 0.155, 3.4, 0.3
#: Every file's thumbnail was made while the scan ran.
SCANNED_FOR = 64.0
VIDEOS = ("previews", "sprites", "fingerprints")
PICTURES = ("fingerprints",)
ASKED = ["thumbnails", *VIDEOS]
#: How the run got its weight.
KEPT, ONE_PAGE, COUNTED, AGAIN = "kept at the press", "its one page", "counted", "a walk again"


@dataclass
class Press:
    """One run and what is still to hand out, on its fake clock."""

    weighed: str
    files: int
    pictures: float = 0.0
    #: Seconds its first tasks wait for the models to load.
    loading: float = 0.0
    #: Every task makes the same products of its file: only the kind of file says what it costs.
    one_task: bool = False
    #: What each read said: when, the files done, the row.
    said: list[tuple[float, int, FamilyOfWork]] = field(default_factory=list)
    ended: float = 0.0

    def tasks(self) -> list[tuple[str, ...]]:
        """What each file's task makes, in the order the walk meets them."""
        dice = random.Random(7)
        if self.one_task:
            # A walk by folder meets the videos first.
            return [VIDEOS] * self.files
        return [PICTURES if dice.random() < self.pictures else VIDEOS for _ in range(self.files)]

    def kind(self, nth: int, made: tuple[str, ...]) -> str:
        """What the nth file is."""
        if self.one_task:
            return "image" if nth >= self.files * (1 - self.pictures) else "video"
        return "image" if made == PICTURES else "video"


class _From(Clock):
    """A clock whose press falls at the wall's own now, where the rows it makes are stamped."""

    pressed_at = 0.0

    def time(self) -> float:
        return self.pressed_at + self.now - SCANNED_FOR


def _weight(tasks: list[tuple[str, ...]]) -> dict[str, int]:
    return {key: sum(key in one for one in tasks) for key in ASKED}


def _register() -> None:
    for job_type, family, carries in (
        ("generate", Family.GENERATE, True),
        ("generate_file", Family.GENERATE, True),
        ("thumbnail", Family.GENERATE, False),
        ("preview", Family.GENERATE, False),
        ("sprite", Family.GENERATE, False),
        ("fingerprint_file", Family.FINGERPRINT, False),
    ):
        if job_type not in registered_families():
            register_handler(
                job_type, _nothing, name=job_type, family=family, carries_products=carries
            )


async def _page(
    queue: JobQueue,
    press: Press,
    page_id: str,
    tasks: list[tuple[str, ...]],
    last: bool,
    met: int = 0,
) -> tuple[list[str], str | None]:
    """Run a page as the run's own pages do: its tasks handed out, the run weighed, the next page
    queued behind them. Answers the tasks' ids and the next page's."""
    await queue._db.execute(
        "UPDATE jobs SET state = 'running', claimed_by = 'w' WHERE id = ?", (page_id,)
    )
    kinds = [press.kind(met + n, one) for n, one in enumerate(tasks)]
    job = await queue.get(page_id)
    assert job is not None
    page = JobContext(job=job, worker_id="w", queue=queue, capabilities=None)
    files = [{"asset_id": f"{page_id}-{n}", "products": one} for n, one in enumerate(tasks)]
    named = [(one["asset_id"], kind) for one, kind in zip(files, kinds, strict=True)]
    await queue._db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at)"
        " SELECT value ->> 0, value ->> 0, value ->> 1, 0 FROM json_each(?)",
        (json.dumps(named),),
    )
    await page.enqueue_children("generate_file", files, priority=job.priority)
    ids = [one.id for one in await queue.children(page_id)]
    first = job.parent_id is None
    if press.weighed == ONE_PAGE or (press.weighed == AGAIN and not first):
        await page.add_to_weight(_weight(tasks))
    if press.weighed == ONE_PAGE:
        await queue.weighed_whole(page_id, "w")
    if press.weighed == COUNTED and first:
        await queue.set_weight(page_id, "w", _weight(press.tasks()))
    following = None if last else await page.enqueue_child("generate", {"products": ASKED})
    await _done(queue, [page_id])
    return ids, following


async def _done(queue: JobQueue, ids: list[str]) -> None:
    await queue._db.execute(
        "UPDATE jobs SET state = 'done' WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
    )


async def play(press: Press, queue: JobQueue, monkeypatch: pytest.MonkeyPatch) -> Press:
    """The scan, the press and its tasks to the last, the row read every five seconds."""
    _register()
    # A read is exact however slow the machine playing this is.
    monkeypatch.setattr(queue_core, "KEPT_FROM_SECONDS", math.inf)
    clock = _From()
    clock.pressed_at = time.time()
    monkeypatch.setattr(time_left, "_LOADED", {})
    for module in (ledger, ledger_estimates, ledger_run):
        monkeypatch.setattr(module, "time", clock)
    book = ledger.Ledger(queue._db, families_of=registered_families())
    await book.start()
    for n in range(press.files):
        clock.now = SCANNED_FOR * (n + 1) / press.files
        book.finished("thumbnail", duration_ms=THUMBNAIL * 1000, ok=True, media_type="video")
    await book.settle({"thumbnail": 1}, settings={})

    every = press.tasks()
    # A walk again meets what landed during the first: most of this run.
    cut = press.files // 5 if press.weighed == AGAIN else PAGE
    pages = [every[:cut], *(every[at : at + PAGE] for at in range(cut, len(every), PAGE))]
    known = {KEPT: every, AGAIN: pages[0]}.get(press.weighed, [])
    payload: dict[str, object] = {"products": ASKED, "roots": ["r-1"], "each": _weight(known)}
    if not known:
        payload[WEIGHED_AS_WALKED] = True
    page_id: str | None = await queue.enqueue("generate", payload)

    dice = random.Random(3)
    waiting: list[tuple[str, tuple[str, ...], str]] = []
    working: list[tuple[float, float, str, tuple[str, ...], str]] = []
    met = 0
    ended: list[str] = []
    finished = 0
    read_at = clock.now
    loaded = clock.now + press.loading
    while page_id or waiting or working:
        while len(working) < WORKERS and (waiting or page_id):
            if not waiting:
                assert page_id is not None
                tasks = pages.pop(0)
                ids, page_id = await _page(queue, press, page_id, tasks, last=not pages, met=met)
                kinds = [press.kind(met + n, one) for n, one in enumerate(tasks)]
                waiting = list(zip(ids, tasks, kinds, strict=True))
                met += len(tasks)
            job_id, made, kind = waiting.pop(0)
            cost = (PICTURE if kind == "image" else VIDEO) * dice.uniform(0.6, 1.4)
            cost += max(0.0, loaded - clock.now)
            heapq.heappush(working, (clock.now + cost, cost, job_id, made, kind))
        ends, cost, job_id, made, kind = heapq.heappop(working)
        while read_at + 5 <= ends:
            read_at = clock.now = read_at + 5
            await _done(queue, ended)
            ended.clear()
            await book.settle({"generate_file": 1}, settings={})
            press.said.append((read_at, finished, await _row(queue, book, press, finished)))
        clock.now = ends
        finished += 1
        ended.append(job_id)
        if loaded <= clock.now:
            time_left.loaded(MODEL, clock.monotonic() - (clock.now - loaded))
        book.finished(
            "generate_file",
            duration_ms=cost * 1000,
            ok=True,
            media_type=kind,
            products=made,
            made=frozenset({f"{MODEL}@cpux1"} if press.loading else ()),
        )
    press.ended = clock.now
    return press


async def _row(queue: JobQueue, book: ledger.Ledger, press: Press, done: int) -> FamilyOfWork:
    """Generate's row, over the library's counts of what lacks each product."""
    left = _weight(press.tasks()[done:])
    work = {
        job_type: KindOfWork(done=0, outstanding=0, failed=0, waiting=left[key], total=press.files)
        for key, job_type in (("thumbnails", "thumbnail"), ("previews", "preview"))
    }
    presses, live = await read_presses(queue, set(work))
    answer = await _families(
        work,
        book,
        Switchboard(),
        _Pool(WORKERS),  # type: ignore[arg-type]
        queue,
        {"generate_file": {"running": WORKERS}},
        held={},
        presses=presses,
        live=live,
    )
    return answer[Family.GENERATE.value]


def _truths(press: Press) -> list[tuple[float, int, int | None, int | None, float]]:
    return [
        (at, done, row.quick_seconds, row.slow_seconds, press.ended - at)
        for at, done, row in press.said
    ]


PRESSES = [
    Press(KEPT, 900),
    Press(ONE_PAGE, 900),
    Press(COUNTED, 1_100),
    Press(AGAIN, 1_000),
    Press(ONE_PAGE, 900, pictures=0.5),
    Press(COUNTED, 2_400, pictures=0.9),
]


@pytest.mark.parametrize("press", PRESSES, ids=lambda one: f"{one.weighed} {one.pictures}")
async def test_the_range_holds_the_time_really_left_however_the_run_was_weighed(
    press: Press, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = _truths(await play(press, job_queue, monkeypatch))
    # The files a walk again has yet to meet are in nobody's count.
    known = press.files // 5 if press.weighed == AGAIN else 0
    for share in (0.1, 0.25, 0.5, 0.75):
        _at, done, quick, slow, left = next(
            one for one in said if one[1] >= max(share * press.files, known + 1)
        )
        assert quick is not None and slow is not None, (share, done)
        assert quick <= left <= slow, (share, done, quick, slow, left)
    ranged = [one for one in said if one[2] is not None and one[1] > known]
    wrong = [one for one in ranged if one[4] >= 60 and not (one[2] or 0) <= one[4] <= (one[3] or 0)]
    assert not wrong, "from its first range to its last minute"
    first = next(at for at, _done, quick, _slow, _left in said if quick is not None)
    assert first - SCANNED_FOR <= 20, "and the first within seconds"
    assert all(
        (slow or 0) <= 1.75 * (quick or 1) for _at, _done, quick, slow, left in ranged if left >= 60
    )


async def test_the_first_time_left_leaves_out_the_wait_for_the_models_to_load(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first tasks each wait forty seconds for the models and no later one does."""
    press = await play(Press(KEPT, 200, loading=40.0), job_queue, monkeypatch)
    ranged = [one for one in _truths(press) if one[2] is not None]
    assert ranged[0][0] - SCANNED_FOR <= 40 + 20, "said within seconds of the models"
    wrong = [one for one in ranged if one[4] >= 5 and not (one[2] or 0) <= one[4] <= (one[3] or 0)]
    assert not wrong


async def test_pictures_are_not_priced_as_the_videos_before_them(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every task makes the same products, and the videos come first: no time is said until a
    picture has a price, and then the right one."""
    press = Press(KEPT, 900, pictures=0.95, one_task=True)
    said = _truths(await play(press, job_queue, monkeypatch))
    ranged = [one for one in said if one[2] is not None]
    priced = [one for one in said if one[1] >= 45 + 2 * WORKERS and one[4] >= 5]
    assert priced and all(one[2] is not None for one in priced), "said once a few pictures ended"
    wrong = [one for one in ranged if one[4] >= 5 and not (one[2] or 0) <= one[4] <= (one[3] or 0)]
    assert not wrong


async def test_a_file_that_failed_is_not_waited_for_and_other_presses_tasks_are_in_the_line() -> (
    None
):
    from sift.kernel.jobs.queue import LiveWork, PressedWork

    _register()
    made = ("fingerprints", "previews", "sprites")

    class Queue:
        async def live_by_press(self, _types: list[str]) -> list[LiveWork]:
            return [
                LiveWork("generate_file", False, made, 20, 10, folders=True),
                LiveWork("generate_file", True, ("fingerprints",), 7, 12),
                # The library's own, and a press's of another family.
                LiveWork("generate_file", False, made, 50, 5),
                LiveWork("fingerprint_file", True, (), 9, 11),
            ]

        async def live_tops(self, _types: list[str]) -> list[dict[str, object]]:
            each = {"previews": 40, "sprites": 40, "fingerprints": 60}
            return [{"roots": ["r-1"], "each": each}]

        async def pressed_since(self, _types: list[str], _since: int) -> list[PressedWork]:
            return [
                PressedWork("generate_file", JobState.DONE, made, 8, folders=True),
                PressedWork("generate_file", JobState.FAILED, made, 2, folders=True),
            ]

    found, _live = await read_presses(Queue(), set())  # type: ignore[arg-type]
    press = found[Family.GENERATE]
    assert press.folders_failed == {"preview": 2, "sprite": 2}
    assert press.tasks == {
        ("generate_file", made, ""): 20,
        ("generate_file", ("fingerprints",), ""): 7,
    }
    assert press.since == 10
    # Ten of each product and thirty fingerprints have no task yet: thirty files at the most.
    assert press.coming == 30
    assert press.files_left == 27 + 30
    # With no task waiting, the line with the most left: forty, less eight made and two failed.
    assert replace(press, tasks={}, coming=0).files_left == 30


async def test_a_press_nothing_can_price_yet_says_it_waits_for_its_first_files(
    job_queue: JobQueue,
) -> None:
    _register()
    book = ledger.Ledger(job_queue._db, families_of=registered_families())
    await book.start()
    press = Press(KEPT, 40)
    payload = {"products": ASKED, "roots": ["r-1"], "each": _weight(press.tasks())}
    top = await job_queue.enqueue("generate", payload)
    await _page(job_queue, press, top, press.tasks(), last=True)
    row = await _row(job_queue, book, press, 0)
    assert (row.quick_seconds, row.time_unknown) == (None, FIRST_FILES)
