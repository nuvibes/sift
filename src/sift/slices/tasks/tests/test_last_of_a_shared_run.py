# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run is a pass's and tasks share it: each task's row says how long its own part took and when
that ended, and a run whose work the benchmark holds has not finished."""

from __future__ import annotations

import json
import time

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.slices.tasks import KeepAwake, TasksService
from sift.slices.tasks.tests.test_tasks import (
    _CARRIERS,
    _STARTERS,
    Calls,
    Settings,
    _nothing,
    _rows,
    queue,
)
from sift.wiring.tasks import TASK_ORDER, rows_products

pytestmark = pytest.mark.integration

__all__ = ["queue"]

BEGAN = 1_700_000_000


async def _idle(_context: JobContext) -> None:
    return None


def _service(queue: JobQueue, database: Database, book: Ledger) -> TasksService:
    return TasksService(
        queue=queue,
        read=Settings().get,
        database=database,
        ledger=book,
        governs={},
        starters={one: _nothing for one in _STARTERS},
        keep_awake=KeepAwake(Calls()),
        order=TASK_ORDER,
        products=rows_products(
            {
                "generate": ("thumbnails", "previews"),
                "faces": ("faces",),
                "watermarks": ("watermarks",),
            }
        ),
        carriers=_CARRIERS,
    )


async def test_a_task_that_shared_a_run_says_its_own_part_of_it(
    queue: JobQueue, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    book = Ledger(temp_db, families_of={"identify_file": Family.IDENTIFY})
    service = _service(queue, temp_db, book)

    async def at(second: int, product: str, seconds: int) -> None:
        monkeypatch.setattr(time, "time", lambda: float(BEGAN + second))
        book.started("identify_file", products=[product])
        monkeypatch.setattr(time, "time", lambda: float(BEGAN + second + seconds))
        book.finished("identify_file", duration_ms=5.0, ok=True, products=[product])

    await at(0, "faces", 280)
    await at(290, "watermarks", 9)
    await at(300, "faces", 20)
    await book.settle({}, settings={})

    async def said() -> tuple[tuple[int, int | None], tuple[int, int | None]]:
        rows = await _rows(service)
        marks, faces = rows["watermarks"].last, rows["faces"].last
        assert marks is not None and faces is not None
        return (marks.ended_at, marks.seconds), (faces.ended_at, faces.seconds)

    own = (BEGAN + 299, 9), (BEGAN + 320, 320)
    assert book.open_run(Family.IDENTIFY) is not None
    assert await said() == own, "while the run waits out its gap"

    await book.close({})
    assert await said() == own, "and once it has closed"
    (run,) = await book.recent()
    assert run.products == {}, "a span is no count of files made"

    # A run from before this was kept says the whole of it.
    await temp_db.execute("UPDATE work_runs SET products = ?", (json.dumps({}),))
    assert (await said())[0] == (BEGAN + 320, 320)


async def test_a_run_whose_work_the_benchmark_holds_is_not_said_finished(
    queue: JobQueue, temp_db: Database
) -> None:
    register_handler("measuring", _idle, name="Measuring", exclusive=True)
    book = Ledger(temp_db, families_of={"generate_file": Family.GENERATE})
    service = _service(queue, temp_db, book)
    book.started("generate_file", products=["previews"])
    book.finished("generate_file", duration_ms=5.0, ok=True, products=["previews"])
    await book.settle({}, settings={})
    assert (await _rows(service))["generate"].last is not None

    await queue.enqueue(
        "generate_file", {"asset_id": "a-1", "products": ["previews"]}, require_handler=False
    )
    await queue.enqueue("measuring", {})
    assert await queue.pause_waiting_for_benchmark() == 1

    rows = await _rows(service)
    assert rows["generate"].last is None, "the rest of its run waits for the benchmark"

    await queue.resume_after_benchmark()
    assert (await _rows(service))["generate"].last is not None
