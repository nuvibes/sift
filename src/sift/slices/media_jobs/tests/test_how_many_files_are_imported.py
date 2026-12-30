# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many files are being imported, which is what the line over a wall says."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Connection
from sift.kernel.jobs import JobContext, JobQueue, register_handler, registered_handlers
from sift.kernel.jobs.families import Family
from sift.slices.media_jobs.reading import files_importing
from sift.slices.media_jobs.tests.support import counted_page
from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.slices.media_jobs.tests.test_what_waits_for_a_run import FILES, _library, _write
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]


async def _nothing(_context: JobContext) -> None:
    return None


@pytest.fixture
def scans(handlers: None) -> None:
    register_handler("scan", _nothing, name="Scanning folder", family=Family.SCAN)


async def _count(queue: JobQueue) -> int:
    return (await files_importing(queue, None))[0]


async def _queued(queue: JobQueue, kind: str, file: str | None = None, **more: object) -> str:
    payload = {} if file is None else {"asset_id": file}
    return await queue.enqueue(kind, payload, require_handler=False, **more)  # type: ignore[arg-type]


@pytest.mark.usefixtures("scans")
async def test_a_file_is_counted_once_and_only_on_its_way_in(job_queue: JobQueue) -> None:
    assert await _count(job_queue) == 0
    # A scan reads one file while another has its pictures to be created, two tasks of them.
    scan = await _queued(job_queue, "scan")
    await _queued(job_queue, "probe", "a", parent_id=scan)
    read = await _queued(job_queue, "probe", "b", parent_id=scan)
    await _queued(job_queue, "thumbnail", "b", parent_id=read)
    await _queued(job_queue, "preview", "b", parent_id=read)
    assert await _count(job_queue) == 2
    # An import is one file, by itself and then by its first step.
    dropped = await _queued(job_queue, "import")
    assert await _count(job_queue) == 3
    await _queued(job_queue, "probe", "c", parent_id=dropped)
    assert await _count(job_queue) == 3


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
    assert await _count(job_queue) == 0


@pytest.mark.usefixtures("scans")
async def test_the_files_a_scan_has_still_to_read_are_counted_with_them_and_once(
    job_queue: JobQueue,
) -> None:
    """A walk of 1,200 files hands 200 of them out: they are counted as handed out, never also as
    unread. The count of the unread was one taken seconds before, and 2,401 files read 2,789."""
    scan = await _queued(job_queue, "scan")
    await job_queue.set_to_read(scan, {"image": 1100, "video": 100}, nbytes=9_000_000)
    assert await _count(job_queue) == 1200
    await job_queue.set_to_read(scan, {"image": 900, "video": 100}, nbytes=7_000_000)
    for n in range(200):
        await _queued(job_queue, "probe", f"f-{n}", parent_id=scan)
    assert await _count(job_queue) == 1200


@pytest.mark.usefixtures("scans")
async def test_a_hand_out_moves_the_files_from_one_count_to_the_other_in_one_write(
    job_queue: JobQueue,
) -> None:
    """Between two writes a hundred of 600 files were in neither count: the line fell to 500 and
    came back."""
    scan = await _queued(job_queue, "scan")
    await job_queue.set_to_read(scan, {"image": 3})
    beside = job_queue.to_read_write(scan, {"image": 1}, worker_id=None, nbytes=None)
    seen: list[int] = []
    if "probe" not in registered_handlers():
        register_handler("probe", _nothing, name="Reading", family=Family.SCAN)
    writing = job_queue._writing

    @contextlib.asynccontextmanager
    async def watched() -> AsyncIterator[Connection]:
        async with writing() as connection:
            yield connection
        seen.append(await _count(job_queue))

    job_queue._writing = watched  # type: ignore[method-assign]
    children = [("probe", {"asset_id": one}) for one in ("a", "b")]
    await job_queue.enqueue_children(scan, children, beside=beside)
    assert seen == [3]


def test_the_page_says_it_for_a_scan_that_reads_and_not_for_one_paused(
    client: TestClient,
) -> None:
    """Ten videos and 30 pictures still to read; then every task is paused."""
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
    assert counted_page(client)["importing"]["files"] == 40
    assert client.get("/api/jobs/glance").json()["importing"]["files"] == 40
    assert client.post("/api/jobs/pause", json={}).is_success
    write("UPDATE jobs SET state = 'queued' WHERE id = ?")
    assert counted_page(client)["importing"]["files"] == 0
    assert client.get("/api/jobs/glance").json()["importing"]["files"] == 0


def test_the_one_file_on_its_way_in_is_named_to_who_may_see_it(client: TestClient) -> None:
    sign_in(client, "admin")
    _library(client)
    path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_job(path, "01HX0000000000000000000081", state="done", job_type="scan")
    for n, state in enumerate(("running", "queued")):
        seed_job(
            path,
            f"01HX000000000000000000009{n}",
            state=state,
            job_type="thumbnail",
            payload={"asset_id": FILES[n]},
        )
        _write(
            client,
            "UPDATE jobs SET root_id = '01HX0000000000000000000081',"
            " parent_id = '01HX0000000000000000000081', heartbeat_at = unixepoch(),"
            " run_after = NULL WHERE id = ?",
            (f"01HX000000000000000000009{n}",),
        )
        if n == 0:
            one = client.get("/api/jobs/glance").json()["importing"]
            assert one == {"files": 1, "asset_id": FILES[0], "name": FILES[0]}
    client.post("/api/jobs/pause", json={})
    several = client.get("/api/jobs/glance").json()["importing"]
    assert (several["asset_id"], several["name"]) == (None, None)
