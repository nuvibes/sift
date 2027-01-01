# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from sift.kernel import lanes as lanes_module
from sift.kernel.content.mounts import Storage
from sift.kernel.jobs import (
    JobContext,
    JobQueue,
    JobState,
    WorkerPool,
    queue_claim,
    register_handler,
    schema,
)
from sift.kernel.jobs.queue_claim import _CLAIM, claim_parameters
from sift.kernel.lanes import GaveWay, StoppedAnswering, StorageLanes
from sift.kernel.tests.jobs_helpers import WORKER, noop_handler, wait_for_state
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = pytest.mark.usefixtures("clean_handlers")

NAS = Storage(key="\\\\nas\\slow\\", remote=True)
DISK = Storage(key="D:\\", remote=False)


@pytest.fixture
def two_storages(monkeypatch: pytest.MonkeyPatch) -> Iterator[StorageLanes]:
    monkeypatch.setattr(
        lanes_module, "storage_for", lambda path: NAS if "nas" in path.parts else DISK
    )
    lanes = StorageLanes(network_reads_at_once=1, seek_penalty=lambda _storage: False)
    lanes_module.install(lanes)
    yield lanes
    lanes_module.install(None)


@pytest.mark.integration
async def test_a_fast_drive_s_work_finishes_while_a_slow_share_s_lane_is_full(
    job_queue: JobQueue, two_storages: StorageLanes
) -> None:
    finished: list[tuple[str, str]] = []
    drive_is_done = asyncio.Event()

    async def slow(context: JobContext) -> None:
        async with lanes_module.reading(Path("/nas/slow") / str(context.payload["n"])):
            await drive_is_done.wait()
        finished.append(("slow", context.job.id))

    async def fast(context: JobContext) -> None:
        async with lanes_module.reading(Path("/disk") / str(context.payload["n"])):
            pass
        finished.append(("fast", context.job.id))

    register_handler("slow_read", slow, name="Reading from the share")
    register_handler("fast_read", fast, name="Reading from the drive")
    slow_ids = [await job_queue.enqueue("slow_read", {"n": n}) for n in range(10)]
    fast_ids = [await job_queue.enqueue("fast_read", {"n": n}) for n in range(6)]
    claims = 0
    claim = job_queue.claim

    async def counted(*args: object, **kwargs: object) -> object:
        nonlocal claims
        claims += 1
        return await claim(*args, **kwargs)  # type: ignore[arg-type]

    job_queue.claim = counted  # type: ignore[method-assign,assignment]
    pool = WorkerPool(job_queue, concurrency=4, poll_interval=60.0, watchdog=False)
    await pool.start()
    try:
        await until(
            lambda: sum(kind == "fast" for kind, _ in finished) == len(fast_ids),
            "the drive's six done while the share's first was held",
        )
        drive_is_done.set()
        for job_id in slow_ids:
            await wait_for_state(job_queue, job_id, JobState.DONE)
    finally:
        await pool.stop()
    order = [job_id for kind, job_id in finished if kind == "slow"]
    assert order[0] in slow_ids[:4], "the first into the lane was one of the four claimed together"
    rest = [job_id for job_id in slow_ids if job_id != order[0]]
    assert order[1:] == rest, "the share's jobs, passed over meanwhile, ran oldest first"
    assert claims < 80, f"{claims} claims: something polled or spun"
    done = [await job_queue.get(job_id) for job_id in slow_ids]
    assert all(job is not None and job.attempts == 1 for job in done), "giving way costs no try"


@pytest.mark.integration
async def test_a_place_freed_by_a_reader_that_is_no_job_wakes_an_idle_worker(
    job_queue: JobQueue, two_storages: StorageLanes
) -> None:
    started = asyncio.Event()

    async def slow(context: JobContext) -> None:
        async with lanes_module.reading(Path("/nas/slow/a")):
            started.set()

    register_handler("slow_read", slow, name="Reading from the share")
    holding = two_storages.reading(Path("/nas/slow/viewed"))
    await holding.__aenter__()
    job_id = await job_queue.enqueue("slow_read", {})
    pool = WorkerPool(job_queue, concurrency=2, poll_interval=60.0, watchdog=False)
    await pool.start()
    try:
        began = time.monotonic()
        while True:
            job = await job_queue.get(job_id)
            if job is not None and job.state is JobState.QUEUED and job.attempts == 0:
                rows = await job_queue._db.fetch_all(
                    "SELECT storage FROM jobs WHERE id = ?",  # nosemgrep: sift-no-string-built-sql
                    (job_id,),
                )
                if rows[0]["storage"] == NAS.key:
                    break
            assert time.monotonic() - began < EVENTUALLY_SECONDS, "the job never gave way"
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
        assert not started.is_set()
        await holding.__aexit__(None, None, None)
        await asyncio.wait_for(started.wait(), timeout=EVENTUALLY_SECONDS)
        await wait_for_state(job_queue, job_id, JobState.DONE)
    finally:
        await pool.stop()


async def test_the_claim_passes_over_a_full_storage_s_rows_and_takes_them_once_it_has_room(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    kind, other = noop_handler("probe"), noop_handler("thumb")
    waiting = await job_queue.enqueue(kind, {"n": 1}, priority=10)
    unknown = await job_queue.enqueue(other, {"n": 2}, priority=50)
    job = await job_queue.claim(WORKER)
    assert job is not None and job.id == waiting
    assert await job_queue.give_way(waiting, WORKER, NAS.key)
    back = await job_queue.get(waiting)
    assert back is not None and back.state is JobState.QUEUED and back.attempts == 0

    monkeypatch.setattr(queue_claim, "full_storages", lambda: {NAS.key})
    job = await job_queue.claim(WORKER)
    assert job is not None and job.id == unknown, "a row of no known storage is claimed as today"
    assert await job_queue.claim(WORKER) is None, "the full storage's row is passed over"

    monkeypatch.setattr(queue_claim, "full_storages", set)
    job = await job_queue.claim(WORKER)
    assert job is not None and job.id == waiting, "taken as soon as its lane has a place"


async def test_a_storage_with_room_keeps_the_line_s_order(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    kind = noop_handler("probe")
    first = await job_queue.enqueue(kind, {"n": 1}, priority=50)
    urgent = await job_queue.enqueue(kind, {"n": 2}, priority=10)
    later = await job_queue.enqueue(kind, {"n": 3}, priority=50)
    for job_id in (urgent, first):
        job = await job_queue.claim(WORKER)
        assert job is not None and job.id == job_id
    assert await job_queue.give_way(first, WORKER, NAS.key)
    monkeypatch.setattr(queue_claim, "full_storages", set)
    claimed = [await job_queue.claim(WORKER) for _ in range(2)]
    assert [job.id for job in claimed if job is not None] == [first, later]


async def test_a_pause_asked_meanwhile_wins(job_queue: JobQueue) -> None:
    kind = noop_handler("probe")
    await job_queue.enqueue(kind, {"n": 1})
    job = await job_queue.claim(WORKER)
    assert job is not None
    await job_queue.pause(job.id)
    assert await job_queue.give_way(job.id, WORKER, NAS.key)
    paused = await job_queue.get(job.id)
    assert paused is not None and paused.state is JobState.PAUSED
    assert not await job_queue.give_way(job.id, WORKER, NAS.key), "not ours any more"


async def _family(
    job_queue: JobQueue, files: list[bool], reads: list[str], *, seconds: float = 0.0
) -> tuple[str, list[str], list[str]]:

    async def child(context: JobContext) -> None:
        slow = bool(context.payload["slow"])
        folder = Path("/nas/slow") if slow else Path("/disk")
        async with lanes_module.reading(folder / str(context.payload["asset_id"])):
            await asyncio.sleep(seconds)
        reads.append(str(context.payload["asset_id"]))

    register_handler("probe", child, name="Reading a file")
    top = await job_queue.enqueue(noop_handler("scan"), {})
    slow: list[str] = []
    fast: list[str] = []
    for n, on_share in enumerate(files):
        asset = f"{'S' if on_share else 'F'}{n:05d}"
        await job_queue.enqueue("probe", {"asset_id": asset, "slow": on_share}, parent_id=top)
        (slow if on_share else fast).append(asset)
    return top, slow, fast


async def by_name(asset_ids: Sequence[str]) -> dict[str, str]:
    keys = {"S": NAS.key, "F": DISK.key}
    return {one: keys[one[0]] for one in asset_ids if one[0] in keys}


@pytest.mark.integration
async def test_one_family_over_a_share_and_a_drive_finishes_the_drive_s_files_meanwhile(
    job_queue: JobQueue, two_storages: StorageLanes
) -> None:
    reads: list[str] = []
    files = [n % 3 == 0 for n in range(60)]
    top, slow, fast = await _family(job_queue, files, reads)
    await job_queue.enqueue("probe", {"asset_id": "U1", "slow": False}, parent_id=top)
    fast.append("U1")
    viewing = two_storages.reading(Path("/nas/slow/viewed"))
    await viewing.__aenter__()
    pool = WorkerPool(
        job_queue, concurrency=3, poll_interval=60.0, watchdog=False, storages_of=by_name
    )
    await pool.start()
    try:
        began = time.monotonic()
        while not set(fast) <= set(reads):
            waiting = len(set(fast) - set(reads))
            assert time.monotonic() - began < EVENTUALLY_SECONDS, f"{waiting} drive files wait"
            await asyncio.sleep(0.01)
        assert not set(slow) & set(reads)
        await viewing.__aexit__(None, None, None)
        while not set(slow) <= set(reads):
            assert time.monotonic() - began < EVENTUALLY_SECONDS, "the share's files never ran"
            await asyncio.sleep(0.01)
    finally:
        await pool.stop()


async def test_the_claim_stays_a_few_seeks_with_rows_given_way(job_queue: JobQueue) -> None:
    asked = claim_parameters(WORKER, 0, [], (True, "[]"), None, full=[NAS.key])
    explained = "EXPLAIN QUERY PLAN " + _CLAIM  # nosemgrep: sift-no-string-built-sql
    plan = await job_queue._db.fetch_all(explained, asked)  # nosemgrep: sift-no-string-built-sql
    details = [str(row["detail"]) for row in plan]
    assert any("ix_jobs_given_way" in one for one in details), details
    assert any("ix_jobs_claim_heads" in one for one in details), details
    assert not any(one.strip() in {"SCAN jobs", "SCAN gave"} for one in details), details


async def test_versions_23_and_24_add_the_storage_to_a_library_and_run_twice_unchanged(
    tmp_path: Path,
) -> None:
    from sift.kernel.db import Database

    database = Database(tmp_path / "jobs.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute(
                "CREATE TABLE jobs (id TEXT PRIMARY KEY, type TEXT, state TEXT, priority INTEGER,"
                " parent_id TEXT, run_after INTEGER, timing TEXT)"
            )
            await connection.execute(
                "CREATE INDEX ix_jobs_claim_heads ON jobs(type, timing, priority, id)"
                " WHERE state = 'queued' AND run_after IS NULL"
            )
            await connection.execute(
                "INSERT INTO jobs VALUES ('a', 'probe', 'queued', 100, NULL, NULL, NULL)"
            )
        for _ in range(2):
            async with database.write() as connection:
                await schema._to_version_23(connection)
        before = {row["name"] for row in await database.fetch_all("SELECT name FROM sqlite_master")}
        for _ in range(2):
            async with database.write() as connection:
                await schema._to_version_24(connection)
        columns = {row["name"] for row in await database.fetch_all("PRAGMA table_info(jobs)")}
        indexes = {
            row["name"]: row["sql"]
            for row in await database.fetch_all("SELECT name, sql FROM sqlite_master")
        }
        kept = [tuple(row) for row in await database.fetch_all("SELECT id, storage FROM jobs")]
    finally:
        await database.close()
    assert "storage" in columns and kept == [("a", None)]
    assert "storage IS NULL" in indexes["ix_jobs_claim_heads"]
    assert "ix_jobs_siblings_waiting" in before and "ix_jobs_siblings_waiting" not in indexes
    assert "run_after IS NULL" in indexes["ix_jobs_given_way"]


def test_a_job_gives_way_only_from_its_own_task_before_its_first_read() -> None:

    async def run() -> list[str]:
        lanes = StorageLanes(network_reads_at_once=1, seek_penalty=lambda _storage: False)
        said: list[str] = []
        held = asyncio.Event()
        release = asyncio.Event()

        async def holder() -> None:
            async with lanes.reading(Path("/nas/held")):
                held.set()
                await release.wait()

        async def job() -> None:
            with lanes_module.may_give_way():
                try:
                    async with lanes.reading(Path("/nas/x")):
                        said.append("read")
                except GaveWay as gave:
                    said.append(f"gave way on {gave.storage}")

                async def child() -> None:
                    async with lanes.reading(Path("/nas/y")):
                        said.append("child read")

                waiting = asyncio.create_task(child())
                await asyncio.sleep(0.01)
                release.set()
                await waiting

        async def reads_on() -> None:
            again = asyncio.Event()
            with lanes_module.may_give_way():
                async with lanes.reading(Path("/nas/first")):
                    said.append("first read")
                held.clear()
                other = asyncio.create_task(holder_until(again))
                await held.wait()
                asyncio.get_running_loop().call_later(0.01, again.set)
                async with lanes.reading(Path("/nas/second")):
                    said.append("second read")
                await other

        async def holder_until(done: asyncio.Event) -> None:
            async with lanes.reading(Path("/nas/held")):
                held.set()
                await done.wait()

        task = asyncio.create_task(holder())
        await held.wait()
        await job()
        await task
        await reads_on()
        return said

    real = lanes_module.storage_for
    lanes_module.storage_for = lambda path: NAS
    try:
        said = asyncio.run(run())
    finally:
        lanes_module.storage_for = real
    assert said == [f"gave way on {NAS.key}", "child read", "first read", "second read"]


@pytest.mark.parametrize(
    "error",
    [GaveWay(NAS.key), StoppedAnswering(Path("/nas/slow/1"), NAS.key)],
    ids=["a full lane", "a storage that stopped answering"],
)
async def test_a_give_way_the_fence_refuses_is_lost_and_writes_nothing(
    job_queue: JobQueue, error: Exception
) -> None:
    noop_handler("probe")
    first = await job_queue.enqueue("probe", {"asset_id": "S00001"})
    claimed = await job_queue.claim(WORKER)
    assert claimed is not None

    pool = WorkerPool(job_queue, concurrency=1)
    assert await pool._record(claimed, "someone-else", error) == "lost"
    row = await job_queue.get(first)
    assert row is not None and row.state is JobState.RUNNING, "still the holder's"
    assert job_queue.reads_its_file == set()
