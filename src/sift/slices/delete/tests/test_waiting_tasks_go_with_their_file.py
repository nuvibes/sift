# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file that leaves the library takes the tasks that wait for it along, rather than leaving each
to start, find no file and fail."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.forgetting import forget_gone_folders
from sift.kernel.jobs import JobContext, JobQueue, WorkerPool, file_gone, register_handler
from sift.kernel.media_sources import MissingAsset
from sift.kernel.tests.jobs_helpers import drain
from sift.slices.delete.service import Deleter

from .conftest import Library

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


@pytest.fixture
def started() -> Counter[str]:
    """The file tasks that ran, by the file each was about."""
    seen: Counter[str] = Counter()

    async def finds_no_file(context: JobContext) -> None:
        seen[str(context.payload["asset_id"])] += 1
        raise MissingAsset

    for job_type in ("thumbnail", "preview", "generate_file"):
        register_handler(job_type, finds_no_file, name="Test job")
    register_handler("picture_of_a_creator", finds_no_file, name="Test job", outlives_its_file=True)
    return seen


async def _states(database: Database) -> dict[str, str]:
    return {
        str(row["id"]): str(row["state"])
        for row in await database.fetch_all("SELECT id, state FROM jobs")
    }


@pytest.mark.parametrize("mode", ["sift", "disk"])
async def test_a_deleted_files_waiting_tasks_never_start(
    temp_db: Database,
    job_queue: JobQueue,
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    started: Counter[str],
    mode: Any,
) -> None:
    kinds = ("accepted.mp4", "accepted.jpg", "accepted.png", "accepted.gif")
    *going, kept = [(await add_file(managed, kind, source=kind)).asset.id for kind in kinds]
    for asset_id in (*going, kept):
        await job_queue.enqueue("thumbnail", {"asset_id": asset_id})
        await job_queue.enqueue("preview", {"asset_id": asset_id})
    outliving = await job_queue.enqueue("picture_of_a_creator", {"asset_id": going[0]})

    await deleter.remove(going[0], mode=mode, actor=admin)
    await deleter.remove_many(going[1:], mode=mode, actor=admin)

    pool = WorkerPool(job_queue, concurrency=1)
    await pool.start()
    try:
        await drain(job_queue)
    finally:
        await pool.stop()
    assert started == Counter({kept: 2, going[0]: 1})
    left = await _states(temp_db)
    assert len(left) == 3 and outliving in left


async def test_paused_and_parked_tasks_go_and_a_running_one_ends_by_itself(
    temp_db: Database, job_queue: JobQueue, started: Counter[str]
) -> None:
    ids = {
        state: await job_queue.enqueue("thumbnail", {"asset_id": "one", "n": state})
        for state in ("queued", "paused", "blocked", "running", "done", "failed", "canceled")
    }
    for state, job_id in ids.items():
        await temp_db.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, job_id))

    assert await file_gone.ForgetWaitingTasks(temp_db).forget(["one", "two"]) == 3

    left = await _states(temp_db)
    assert sorted(left.values()) == ["canceled", "done", "failed", "running"]


async def test_a_task_with_steps_of_its_own_stays_for_them(
    temp_db: Database, job_queue: JobQueue, started: Counter[str]
) -> None:
    parent = await job_queue.enqueue("thumbnail", {"asset_id": "one"})
    step = await job_queue.enqueue("preview", {"asset_id": "two"}, parent_id=parent)

    assert await file_gone.ForgetWaitingTasks(temp_db).forget(["one"]) == 0
    assert set(await _states(temp_db)) == {parent, step}


async def test_a_run_weighs_only_the_files_still_there(
    temp_db: Database, job_queue: JobQueue, started: Counter[str]
) -> None:
    """Its bar would otherwise never reach the end, waiting for files that went."""
    top = await job_queue.enqueue(
        "thumbnail", {"each": {"previews": 3, "fingerprints": 3}, "root_id": "folder"}
    )
    for n in range(3):
        products = ["previews", "fingerprints"] if n else ["previews"]
        await job_queue.enqueue(
            "generate_file", {"asset_id": f"file-{n}", "products": products}, parent_id=top
        )

    await file_gone.ForgetWaitingTasks(temp_db).forget(["file-0", "file-1"])

    row = await temp_db.fetch_one("SELECT payload FROM jobs WHERE id = ?", (top,))
    assert row is not None
    assert json.loads(row["payload"])["each"] == {"previews": 1, "fingerprints": 2}


async def test_a_press_left_with_no_file_goes_and_one_with_files_left_stays(
    temp_db: Database, job_queue: JobQueue, started: Counter[str]
) -> None:
    emptied = await job_queue.enqueue_many(
        "thumbnail", [{"asset_id": "one"}], requested_by="somebody", title="A press"
    )
    still = await job_queue.enqueue_many(
        "preview",
        [{"asset_id": "one"}, {"asset_id": "two"}],
        requested_by="somebody",
        title="Another press",
    )

    await file_gone.ForgetWaitingTasks(temp_db).forget(["one"])

    left = await temp_db.fetch_all("SELECT id, type FROM jobs ORDER BY type")
    assert [row["type"] for row in left] == ["press", "preview"]
    assert left[1]["id"] == still[1] and emptied[0] not in {row["id"] for row in left}


async def test_many_tasks_go_a_page_to_a_write_found_by_an_index(
    temp_db: Database,
    job_queue: JobQueue,
    started: Counter[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for n in range(5):
        await job_queue.enqueue("thumbnail", {"asset_id": f"file-{n}"})
    monkeypatch.setattr(file_gone, "LET_GO_TOGETHER", 2)
    pages: list[int] = []
    lighten = file_gone._lighten

    async def counted(connection: Any, taken: Any) -> None:
        pages.append(len(taken))
        await lighten(connection, taken)

    monkeypatch.setattr(file_gone, "_lighten", counted)

    files = [f"file-{n}" for n in range(5)]
    assert await file_gone.ForgetWaitingTasks(temp_db).forget(files) == 5
    assert pages == [2, 2, 1]
    plan = await temp_db.fetch_all(
        "EXPLAIN QUERY PLAN " + file_gone._WAITING_FOR,  # nosemgrep: sift-no-string-built-sql
        (json.dumps(files), "[]"),
    )
    assert any("ix_jobs_live_asset" in str(row["detail"]) for row in plan)


async def test_the_waiting_tasks_of_files_no_folder_holds_go_with_the_folder(
    temp_db: Database,
    job_queue: JobQueue,
    managed: Library,
    add_file: Any,
    started: Counter[str],
) -> None:
    """Identify's tasks blocked for models that are not here never start to find that their folder
    was removed: they were still Blocked five minutes later."""
    files = [
        (await add_file(managed, kind, source=kind)).asset.id
        for kind in ("accepted.mp4", "accepted.jpg")
    ]
    ids = {
        (asset_id, state): await job_queue.enqueue("thumbnail", {"asset_id": asset_id, "n": state})
        for asset_id in files
        for state in ("blocked", "paused", "running")
    }
    outliving = await job_queue.enqueue("picture_of_a_creator", {"asset_id": files[0]})
    for (_asset_id, state), job_id in ids.items():
        await temp_db.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, job_id))
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (files[0],))

    await forget_gone_folders(temp_db)

    left = await _states(temp_db)
    kept = {ids[files[0], "running"], outliving}
    assert set(left) == kept | {ids[files[1], one] for one in ("blocked", "paused", "running")}
