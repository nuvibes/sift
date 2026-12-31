# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press for named products is a run of its own: it is the pass of what it makes, begins with the
press, ends with its last task and counts its own files, whatever comes in beside it."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401 (its history table, for a run's line)
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, registry
from sift.kernel.jobs import register_handler as register
from sift.kernel.jobs.families import Family, pass_of
from sift.kernel.jobs.ledger import CURRENT_FAMILY, Ledger, RunRecord
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.kernel.tests.jobs_helpers import WORKER

pytestmark = pytest.mark.usefixtures("clean_handlers")

FAMILIES = {
    "probe": Family.SCAN,
    "thumbnail": Family.GENERATE,
    "generate": Family.GENERATE,
    "generate_file": Family.GENERATE,
}


async def _nothing(_context: JobContext) -> None:
    return None


@pytest.fixture
async def book(temp_db: Database, job_queue: JobQueue) -> Ledger:
    """The ledger over the queue's own rows; its gap is the real one."""
    for kind in ("generate", "generate_file"):
        register(kind, _nothing, name=kind, family=Family.GENERATE, carries_products=True)
    await temp_db.initialize_schema()
    ledger = Ledger(temp_db, families_of=FAMILIES)
    await ledger.start()
    return ledger


def test_a_task_is_of_the_one_pass_its_products_are_of() -> None:
    assert pass_of(Family.GENERATE, ["fingerprints"]) is Family.FINGERPRINT
    assert pass_of(Family.IDENTIFY, ["meaning"]) is Family.SEMANTIC
    assert pass_of(Family.GENERATE, ["thumbnails", "fingerprints"]) is Family.GENERATE
    assert pass_of(Family.GENERATE, None) is Family.GENERATE
    assert pass_of(Family.OTHER, ["fingerprints"]) is Family.OTHER, "work under no pass stays so"


async def _press(queue: JobQueue, book: Ledger, products: list[str], files: int) -> str:
    """A press over the library, its page taken: its files wait."""
    top = await queue.enqueue("generate", {"products": products}, require_handler=False)
    for n in range(files):
        await queue.enqueue(
            "generate_file", {"asset_id": f"a-{n}", "products": products}, parent_id=top
        )
    assert await queue.claim(WORKER, limits={"generate_file": 0}) is not None
    await queue.complete(top, WORKER)
    book.started("generate", requested_by="user-1", products=products, press=top)
    book.finished("generate", duration_ms=1, ok=True, units=0, products=products)
    return top


async def _files(queue: JobQueue, book: Ledger, products: list[str], files: int) -> None:
    for _ in range(files):
        job = await queue.claim(WORKER)
        assert job is not None
        book.started(job.type, products=products)
        await queue.complete(job.id, WORKER)
        book.finished(job.type, duration_ms=5, ok=True, media_type="image", products=products)


async def _settle(queue: JobQueue, book: Ledger, **beside: int) -> None:
    due = await queue.due_by_type()
    await book.settle(due | beside, settings={}, passes=await queue.passes_due(due))


def _said(run: RunRecord) -> tuple[str, int, bool, bool]:
    return run.family, run.files_total, run.requested_by is not None, run.finished_at is not None


async def test_fingerprint_pressed_alone_is_fingerprints_run_beside_an_import(
    job_queue: JobQueue, book: Ledger
) -> None:
    """It ran as Generate's tasks, so the thumbnails of an import joined it: it closed with the
    import, 13 minutes late, and its line counted every thumbnail."""
    await _press(job_queue, book, ["fingerprints"], 3)
    await _settle(job_queue, book)
    assert book.open_run(Family.FINGERPRINT) is not None, "its files are due"
    book.finished("thumbnail", duration_ms=5, ok=True, media_type="image")
    await _files(job_queue, book, ["fingerprints"], 3)
    await _settle(job_queue, book, probe=1, thumbnail=40)

    ended = [_said(run) for run in await book.recent() if run.finished_at is not None]
    assert ended == [("fingerprint", 3, True, True)]
    assert book.open_run(Family.GENERATE) is not None, "the import's own goes on"


async def test_a_press_begins_and_ends_apart_from_the_same_work_done_as_files_come_in(
    job_queue: JobQueue, book: Ledger
) -> None:
    book.finished("thumbnail", duration_ms=5, ok=True, media_type="image")
    await _press(job_queue, book, ["thumbnails"], 2)
    await _files(job_queue, book, ["thumbnails"], 1)
    await _settle(job_queue, book, probe=1, thumbnail=40)
    assert book.open_run(Family.GENERATE) is not None, "one of its files is left"
    await _files(job_queue, book, ["thumbnails"], 1)
    await _settle(job_queue, book, probe=1, thumbnail=40)
    assert book.open_run(Family.GENERATE) is None
    book.finished("thumbnail", duration_ms=5, ok=True, media_type="image")
    await _settle(job_queue, book, probe=1, thumbnail=39)
    await book.close({})

    runs = sorted((_said(run) for run in await book.recent()), key=lambda one: one[1:3])
    assert runs == [
        ("generate", 1, False, True),
        ("generate", 1, False, True),
        ("generate", 2, True, True),
    ]


async def test_a_press_with_nothing_beside_it_waits_out_the_gap_for_the_next(
    job_queue: JobQueue, book: Ledger
) -> None:
    await _press(job_queue, book, ["fingerprints"], 1)
    await _files(job_queue, book, ["fingerprints"], 1)
    await _settle(job_queue, book)
    run = book.open_run(Family.FINGERPRINT)
    assert run is not None and book.nothing_left_since(Family.FINGERPRINT) is not None
    book._reading = True
    assert book.nothing_left_since(Family.FINGERPRINT) is not None, "a read hands a press nothing"
    await _press(job_queue, book, ["fingerprints"], 1)
    assert book.open_run(Family.FINGERPRINT) is run


async def test_a_stop_that_names_the_products_stops_the_run_they_are_of(
    job_queue: JobQueue, book: Ledger
) -> None:
    await _press(job_queue, book, ["fingerprints"], 1)
    book.started("thumbnail")
    book.stopped_by_hand({"generate_file"}, products=("fingerprints",))
    prints, pictures = book.open_run(Family.FINGERPRINT), book.open_run(Family.GENERATE)
    assert prints is not None and pictures is not None
    assert (prints.stopped, pictures.stopped) == (True, False)


async def test_what_is_paused_is_no_pass_s_due_work(job_queue: JobQueue, book: Ledger) -> None:
    ids = [
        await job_queue.enqueue("generate_file", {"asset_id": one, "products": [one]})
        for one in ("fingerprints", "thumbnails")
    ]
    due = await job_queue.due_by_type()
    assert await job_queue.passes_due(due) == {
        "generate_file": {Family.FINGERPRINT, Family.GENERATE}
    }
    async with job_queue._writing() as connection:
        await connection.execute("UPDATE jobs SET state = 'paused' WHERE id = ?", (ids[0],))
    assert await job_queue.passes_due(due) == {"generate_file": {Family.GENERATE}}
    assert await job_queue.passes_due({}) == {}


async def test_the_pool_tells_the_ledger_which_press_a_task_is_of(
    temp_db: Database, job_queue: JobQueue, book: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    filed_under: list[Family | None] = []

    async def hands_out(context: JobContext) -> None:
        filed_under.append(CURRENT_FAMILY.get())
        await context.enqueue_children(
            "generate_file", [{"asset_id": "a-1", "products": ["fingerprints"]}], priority=10
        )

    monkeypatch.setitem(registry._HANDLERS, "generate", hands_out)
    top = await job_queue.enqueue("generate", {"products": ["fingerprints"]}, requested_by="user-1")
    pool = WorkerPool(job_queue, concurrency=1, ledger=book)
    page = await job_queue.claim(WORKER)
    assert page is not None and page.id == top
    await pool._run(page, WORKER)
    run = book.open_run(Family.FINGERPRINT)
    assert run is not None and run.presses == {top}
    assert filed_under == [Family.FINGERPRINT], "its stages go to that run"
    assert book.open_run(Family.GENERATE) is None
    child = await job_queue.claim(WORKER)
    assert child is not None
    await pool._run(child, WORKER)
    assert run.files_total >= 1 and run.presses == {top}, "a step names no press of its own"
