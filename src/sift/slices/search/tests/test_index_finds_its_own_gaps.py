# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file with no index entry is indexed again by the index's own upkeep, whatever a scan decided
about it: a resumed walk that judged a file unchanged need not tell the search anything."""

from __future__ import annotations

import json

import pytest

from sift.kernel.access import index_assets, search_index
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext, JobQueue, registered_handlers
from sift.slices.search.jobs import FTS_REINDEX, ensure_scheduled, register_handlers

pytestmark = pytest.mark.usefixtures("clean_handlers")

_INSERT = """
INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at)
VALUES (?, ?, 'video', 1, ?, 0)
"""


@pytest.fixture
async def database(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    return temp_db


async def _indexed(database: Database) -> set[str]:
    rows = await database.fetch_all("SELECT asset_id FROM assets_fts_rows")
    return {row["asset_id"] for row in rows}


async def test_files_left_out_of_the_index_are_indexed_again_without_a_scan(
    database: Database, job_queue: JobQueue
) -> None:
    register_handlers(database=database)
    ids = [new_id() for _ in range(5)]
    async with database.write() as connection:
        for number, asset_id in enumerate(ids):
            await connection.execute(_INSERT, (asset_id, f"digest-{number}", f"clip_{number}.mp4"))
    await index_assets(database, rebuild=True)
    left_out = json.dumps(ids[:3])
    async with database.write() as connection:
        await connection.execute(search_index._DELETE_ROWS, (left_out,))
        await connection.execute(search_index._FORGET_ROWS, (left_out,))
    assert await _indexed(database) == set(ids[3:])

    await ensure_scheduled(queue=job_queue, database=database)
    job = await job_queue.claim("a-worker")
    assert job is not None and job.type == FTS_REINDEX
    await registered_handlers()[FTS_REINDEX](
        JobContext(job=job, worker_id="a-worker", queue=job_queue)
    )

    assert await _indexed(database) == set(ids)


async def test_a_catch_up_that_left_files_behind_asks_for_the_rest(
    database: Database, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass indexes a bounded page, so a gap larger than the page is closed by the passes it
    asks for itself, and the last one asks for nothing."""
    from sift.kernel.access import search_index
    from sift.slices.search import jobs

    whole = search_index.index_new_assets

    async def two_at_a_time(database: Database) -> int:
        return await whole(database, limit=2)

    monkeypatch.setattr(jobs, "index_new_assets", two_at_a_time)
    register_handlers(database=database)
    ids = [new_id() for _ in range(5)]
    async with database.write() as connection:
        for number, asset_id in enumerate(ids):
            await connection.execute(_INSERT, (asset_id, f"digest-{number}", f"clip_{number}.mp4"))

    await ensure_scheduled(queue=job_queue, database=database)
    passes = 0
    while (job := await job_queue.claim("a-worker")) is not None:
        assert job.type == FTS_REINDEX
        await registered_handlers()[FTS_REINDEX](
            JobContext(job=job, worker_id="a-worker", queue=job_queue)
        )
        await job_queue.complete(job.id, "a-worker")
        passes += 1
        assert passes <= 3

    assert passes == 3
    assert await _indexed(database) == set(ids)


async def test_a_catch_up_that_could_index_nothing_does_not_ask_for_another(
    database: Database, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Files no pass can index would otherwise queue one pass after another without end."""
    from sift.slices.search import jobs

    async def none_at_all(_database: Database) -> int:
        return 0

    monkeypatch.setattr(jobs, "index_new_assets", none_at_all)
    register_handlers(database=database)
    async with database.write() as connection:
        await connection.execute(_INSERT, (new_id(), "digest", "clip.mp4"))
    await ensure_scheduled(queue=job_queue, database=database)
    job = await job_queue.claim("a-worker")
    assert job is not None and job.type == FTS_REINDEX
    context = JobContext(job=job, worker_id="a-worker", queue=job_queue)

    await registered_handlers()[FTS_REINDEX](context)
    await job_queue.complete(job.id, "a-worker")

    assert context.noted == "Indexed 0 files"
    assert await _indexed(database) == set()
    assert await job_queue.claim("a-worker") is None
