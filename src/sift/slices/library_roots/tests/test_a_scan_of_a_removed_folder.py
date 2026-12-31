# SPDX-License-Identifier: AGPL-3.0-or-later
"""A scan whose folder has left the library ends as nothing to do, and one still waiting goes with
the folder."""

from __future__ import annotations

import pytest

from sift.kernel.content import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue, JobState, SystemCapabilities, WorkerPool
from sift.kernel.ledger import Actor
from sift.kernel.tests.jobs_helpers import _state, drain
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("job_type", "gone"),
    [(jobs.SCAN, "folder"), (jobs.SCAN, "root"), (jobs.RECONCILE, "root")],
)
async def test_work_whose_folder_has_gone_ends_once_and_does_not_fail(
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    handlers: None,
    root: Root,
    job_type: str,
    gone: str,
) -> None:
    payload = {"root_id": root.id, "folder_id": new_id()} if gone == "folder" else {}
    job_id = await job_queue.enqueue(job_type, payload or {"root_id": new_id()})
    pool = WorkerPool(job_queue, capabilities=capabilities, concurrency=1, poll_interval=0.01)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()

    ended = await job_queue.get(job_id)
    assert ended is not None
    assert (ended.state, ended.attempts, ended.error) == (JobState.DONE, 1, None)
    assert ended.ending == "no_longer_applies"
    assert ended.note is not None and ended.note.endswith("folder before Sift scanned it.")
    assert (await job_queue.counts()).get("failed", 0) == 0


async def _left(database: Database) -> set[str]:
    return {str(row["id"]) for row in await database.fetch_all("SELECT id FROM jobs")}


async def test_a_removed_folder_takes_the_scans_waiting_for_it_and_no_other(
    job_queue: JobQueue,
    library_store: LibraryStore,
    service: LibraryService,
    handlers: None,
    root: Root,
    temp_db: Database,
) -> None:
    """The folders inside it go with it, so their scans do too. One that runs or has ended stays,
    and so does one that began: its row holds what it took in."""
    going = await library_store.upsert_folder(root.id, "going")
    inside = await library_store.upsert_folder(root.id, "going/inside")
    staying = await library_store.upsert_folder(root.id, "staying")

    async def scan_of(folder_id: str, **more: object) -> str:
        shape = {"root_id": root.id, "folder_id": folder_id, **more}
        return await job_queue.enqueue(jobs.SCAN, shape)

    let_go = {
        await scan_of(going.id),
        await scan_of(inside.id),
        await scan_of(going.id, paths=["going/a.png"]),
    }
    kept = {
        await scan_of(staying.id),
        await job_queue.enqueue(jobs.SCAN, {"root_id": root.id}),
        await job_queue.enqueue("probe", {"root_id": root.id, "folder_id": going.id}),
    }
    for state in ("running", "done", "failed"):
        one = await scan_of(going.id, n=state)
        await _state(job_queue, one, state)
        kept.add(one)
    began = await scan_of(going.id, began=True)
    await temp_db.execute(
        "INSERT INTO job_plan VALUES (?, 0, 'going/a.png', 1, 1, '', '')", (began,)
    )

    assert await service.remove_folder(root_id=root.id, rel_path="going")

    assert await _left(temp_db) == kept | {began}
    assert let_go


async def test_a_removed_library_folder_takes_every_scan_waiting_for_it(
    job_queue: JobQueue,
    library_store: LibraryStore,
    handlers: None,
    root: Root,
    temp_db: Database,
) -> None:
    waiting = [
        await job_queue.enqueue(jobs.SCAN, {"root_id": root.id}),
        await job_queue.enqueue(jobs.RECONCILE, {"root_id": root.id}),
    ]
    assert await _left(temp_db) == set(waiting)

    assert await library_store.delete_root(root.id, actor=Actor.sift("folder"))

    assert await _left(temp_db) == set()
