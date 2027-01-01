# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from sift.kernel.access import visibility_sums
from sift.kernel.access.folders_gone import keep_held
from sift.kernel.ids import new_id
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.file_gone import let_walks_go
from sift.kernel.jobs.registry import folder_job_types
from sift.kernel.jobs.tuning import PRIORITY_MIN
from sift.kernel.wiring import DATABASE, QUEUE, part_of_app
from sift.slices.faces.store_people import PeopleStore
from sift.slices.importing.jobs import RUNS
from sift.testing.fixture_library import FixtureLibrary

During = Callable[[str], AbstractContextManager[None]]

STEP = "job a weighed run's step"
_WORKER = "statement-ledger"


WAITING_TYPES = 12
_LEFT_WAITING = "DELETE FROM jobs WHERE state = 'queued'"
_COUNTS_AT_NONE = "DELETE FROM job_tallies WHERE n = 0"
_GAVE_WAY = "UPDATE jobs SET storage = 'statement-ledger' WHERE id = ?"
_FELL_DUE = "UPDATE jobs SET run_after = 1 WHERE id = ?"


async def _a_made_queue(queue: Any) -> None:
    async with queue._writing() as connection:
        await connection.execute(_LEFT_WAITING)
        await connection.execute(_COUNTS_AT_NONE)
    for at in range(WAITING_TYPES):
        await queue.enqueue(f"ledger_waiting_{at:02}", {}, require_handler=False)
    due = await queue.enqueue("ledger_due", {}, require_handler=False)
    gave = await queue.enqueue("ledger_gave_way", {}, require_handler=False)
    async with queue._writing() as connection:
        await connection.execute(_FELL_DUE, (due,))
        await connection.execute(_GAVE_WAY, (gave,))


async def a_weighed_run(app: Any, during: During) -> None:
    queue = part_of_app(app, QUEUE)
    await _a_made_queue(queue)
    with during(STEP):
        run_type = RUNS[Family.GENERATE][0]
        top = await queue.enqueue(run_type, {"each": {"thumbnails": 1}}, priority=PRIORITY_MIN)
        job = await queue.claim(_WORKER)
        assert job is not None and job.id == top, "the walk's run was not the one claimed"
        assert await queue.add_to_weight(job.id, _WORKER, {"thumbnails": 2})
        assert await queue.complete(job.id, _WORKER)


LEFT_TO_ANOTHER = "job a run leaves its work to the one waiting"
LET_GO = "job walks let go with their folder"
FOLDED = "job a write beside a page being read"
NAMED = "faces a name whose person is hidden"
GONE = "job a folder's row goes"
_HELD_TYPE = "ledger_held"


async def what_no_ask_reaches(
    app: Any, lib: FixtureLibrary, data_dir: Path, during: During
) -> None:
    queue = part_of_app(app, QUEUE)
    database = part_of_app(app, DATABASE)
    walk = sorted(folder_job_types())[0]
    for root in (lib.root, new_id()):
        await queue.enqueue(walk, {"root_id": root}, require_handler=False)
    held = await queue.enqueue(_HELD_TYPE, {}, priority=PRIORITY_MIN, require_handler=False)
    running = await queue.claim(_WORKER)
    assert running is not None and running.id == held, "the held run was not the one claimed"
    await queue.enqueue(_HELD_TYPE, {}, require_handler=False)
    with during(LEFT_TO_ANOTHER):
        assert await queue.hold(held, _WORKER, "waiting", retry_in=60, one_waits=True)
        assert await queue.get(held) is None, "the held run was not left to the one waiting"
    with during(LET_GO):
        assert await let_walks_go(database) == 1, "one walk's folder has gone"
    with during(GONE):
        await keep_held(database, [lib.folder], root_id=lib.root)
    with during(FOLDED), visibility_sums.reading():
        async with database.write() as connection:
            await visibility_sums.folding(connection)
    with during(NAMED):
        await PeopleStore(database, data_dir=data_dir).people_of_a_name("Fixture person")
