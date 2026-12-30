# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many files are being imported, which is what the line over a wall says."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.slices.media_jobs.reading import _importing
from sift.slices.media_jobs.tests.support import counted_page
from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]


@pytest.fixture
def scans(handlers: None) -> None:
    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("scan", nothing, name="Scanning folder", family=Family.SCAN)


async def _queued(queue: JobQueue, kind: str, file: str | None = None, **more: object) -> str:
    payload = {} if file is None else {"asset_id": file}
    return await queue.enqueue(kind, payload, require_handler=False, **more)  # type: ignore[arg-type]


@pytest.mark.usefixtures("scans")
async def test_a_file_is_counted_once_and_only_on_its_way_in(job_queue: JobQueue) -> None:
    assert await _importing(job_queue, None) == 0
    # A scan reads one file while another has its pictures to be created, two tasks of them.
    scan = await _queued(job_queue, "scan")
    await _queued(job_queue, "probe", "a", parent_id=scan)
    read = await _queued(job_queue, "probe", "b", parent_id=scan)
    await _queued(job_queue, "thumbnail", "b", parent_id=read)
    await _queued(job_queue, "preview", "b", parent_id=read)
    assert await _importing(job_queue, None) == 2
    # An import is one file, by itself and then by its first step.
    dropped = await _queued(job_queue, "import")
    assert await _importing(job_queue, None) == 3
    await _queued(job_queue, "probe", "c", parent_id=dropped)
    assert await _importing(job_queue, None) == 3


@pytest.mark.usefixtures("scans")
async def test_what_is_not_being_imported_is_not_counted(job_queue: JobQueue) -> None:
    # A picture created again on its own or by a press, a file read again, what a file's faces are.
    await _queued(job_queue, "thumbnail", "a")
    press = await _queued(job_queue, "rebuild_thumbnails")
    await _queued(job_queue, "thumbnail", "b", parent_id=press)
    await _queued(job_queue, "probe", "c")
    scan = await _queued(job_queue, "scan")
    await _queued(job_queue, "face_scan", "d", parent_id=scan)
    # Upkeep due tomorrow, and a download that is tried again in an hour.
    later = int(time.time()) + 3600
    await _queued(job_queue, "face_subscriptions", run_after=later)
    await _queued(job_queue, "download", run_after=later)
    assert await _importing(job_queue, None) == 0


@pytest.mark.usefixtures("scans")
async def test_the_files_a_scan_has_still_to_read_are_counted_with_them(
    job_queue: JobQueue,
) -> None:
    scan = await _queued(job_queue, "scan")
    await _queued(job_queue, "probe", "a", parent_id=scan)
    unread = FilesToRead(by_kind={"image": 1100.4, "video": 98.6})
    assert await _importing(job_queue, unread) == 1200


def test_the_page_says_it_for_a_scan_that_reads_and_not_for_one_paused(
    client: TestClient,
) -> None:
    """A quarter of 40 files read and none taken in yet; then every task is paused."""
    database = client.app.state.database  # type: ignore[attr-defined]
    assert client.portal is not None
    walk = "01HX0000000000000000000079"
    seed_job(database.path, walk, state="running", job_type="scan", payload={"root_id": "r"})

    def write(change: str, *values: object) -> None:
        assert client.portal is not None
        client.portal.call(database.execute, change, (*values, walk))

    sign_in(client, "admin")
    to_read = json.dumps({"video": 10, "image": 30})
    write("UPDATE jobs SET units = 40, progress = 0.25, to_read = ? WHERE id = ?", to_read)
    assert counted_page(client)["importing"] == 30
    assert client.post("/api/jobs/pause", json={}).is_success
    write("UPDATE jobs SET state = 'queued' WHERE id = ?")
    assert counted_page(client)["importing"] == 0
