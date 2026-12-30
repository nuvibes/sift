# SPDX-License-Identifier: AGPL-3.0-or-later
"""A waiting job names its file's storage, so the claim passes over what a full lane holds back,
background work has its turn whatever waits before it, and a place freed there wakes a worker."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import lanes as lanes_module
from sift.kernel.content.mounts import Storage
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    JobContext,
    JobQueue,
    WorkerPool,
    giving_way,
    queue_claim,
    register_handler,
)
from sift.kernel.jobs.queue_claim import _CLAIM, HELD_LANE, claim_parameters
from sift.kernel.jobs.queue_settle import BACKGROUND_TURN
from sift.kernel.jobs.tuning import WAITED_ON_PRIORITY
from sift.kernel.lanes import StorageLanes
from sift.kernel.tests.jobs_helpers import WORKER, noop_handler
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = pytest.mark.usefixtures("clean_handlers")

NAS = Storage(key="\\\\nas\\slow\\", remote=True)
DISK = Storage(key="D:\\", remote=False)

#: The workers of the field's shape, a desktop's.
WORKERS = 18


@pytest.fixture
def two_storages(monkeypatch: pytest.MonkeyPatch) -> Iterator[StorageLanes]:
    """A share that reads one file at a time, and a drive that reads two."""
    monkeypatch.setattr(
        lanes_module, "storage_for", lambda path: NAS if "nas" in path.parts else DISK
    )
    lanes = StorageLanes(network_reads_at_once=1, seek_penalty=lambda _storage: True)
    lanes_module.install(lanes)
    yield lanes
    lanes_module.install(None)


async def by_name(asset_ids: Sequence[str]) -> dict[str, str | None]:
    """The share's files start S, the drive's F, one read from the cache C; any other is unknown."""
    keys = {"S": NAS.key, "F": DISK.key, "C": None}
    return {one: keys[one[0]] for one in asset_ids if one[0] in keys}


def _path(asset: str) -> Path:
    return Path("/nas" if asset[0] == "S" else "/disk") / asset


async def _storages(queue: JobQueue) -> dict[str, str | None]:
    rows = await queue._db.fetch_all(
        "SELECT json_extract(payload, '$.asset_id') AS asset, storage FROM jobs WHERE type <> 'press'"
    )
    return {str(row["asset"]): row["storage"] for row in rows}


async def _claimed(queue: JobQueue, **kwargs: Any) -> str | None:
    job = await queue.claim(WORKER, **kwargs)
    return None if job is None else str(job.payload["asset_id"])


@asynccontextmanager
async def _running(pool: WorkerPool) -> AsyncIterator[None]:
    await pool.start()
    try:
        yield
    finally:
        await pool.stop()


@pytest.mark.integration
async def test_a_long_line_behind_a_full_share_costs_a_claim_each_only_while_learning(
    job_queue: JobQueue, two_storages: StorageLanes
) -> None:
    """Two thousand of a full share's files first in line, three hundred of a drive's after them
    and background work last: the drive's are all read, the hand-backs are what the workers claimed
    before the first of them, and the background is reached in its turn."""
    reads: list[str] = []

    async def read(context: JobContext) -> None:
        asset = str(context.payload["asset_id"])
        async with lanes_module.reading(_path(asset)):
            await asyncio.sleep(0.005)
        reads.append(asset)

    register_handler("identify", read, name="Identifying")
    register_handler("describe", read, name="Describing")
    pool = WorkerPool(
        job_queue,
        concurrency=WORKERS,
        poll_interval=60.0,
        watchdog=False,
        storages_of=by_name,
    )
    drive = [f"F{n:05d}" for n in range(300)]
    line = [f"S{n:05d}" for n in range(2000)] + drive
    await job_queue.enqueue_many("identify", [{"asset_id": one} for one in line])
    await job_queue.enqueue_many(
        "describe", [{"asset_id": f"F9{n:04d}"} for n in range(20)], priority=BACKGROUND_PRIORITY
    )
    gave, claimed = [], []
    give_way, claim = job_queue.give_way, job_queue.claim

    async def counted_give_way(*args: Any, **kwargs: Any) -> bool:
        gave.append(args[0])
        return await give_way(*args, **kwargs)

    async def counted_claim(*args: Any, **kwargs: Any) -> Any:
        job = await claim(*args, **kwargs)
        claimed.append(None if job is None else job.priority)
        return job

    job_queue.give_way = counted_give_way  # type: ignore[method-assign]
    job_queue.claim = counted_claim  # type: ignore[method-assign]
    async with two_storages.reading(Path("/nas/viewed")), _running(pool):
        await until(lambda: set(drive) <= set(reads), "every file on the drive read")
        handed_back = len(gave)
        assert not [one for one in reads if one[0] == "S"]
        assert job_queue.held_by.get("identify") == HELD_LANE, "the log names the full lane"
    # Each worker may hand back one of each kind before the first says its kind reads its file.
    assert handed_back <= 3 * WORKERS, f"{handed_back} claims handed back of {len(claimed)}"
    assert BACKGROUND_PRIORITY in claimed[: WORKERS + BACKGROUND_TURN], "the background's turn"


async def test_a_claim_reads_as_much_however_long_the_line_is(job_queue: JobQueue) -> None:
    """The steps of one claim with two storages' rows waiting, one full, some put off to later."""
    kinds = [noop_handler(f"kind_{n}") for n in range(4)]
    job_queue.storages_of = by_name

    async def steps(turn: bool) -> int:
        taken = 0

        def step() -> int:
            nonlocal taken
            taken += 1
            return 0

        asked = claim_parameters(
            WORKER, 5, [], (True, "[]"), None, full=[NAS.key], reads=kinds, turn=turn
        )
        with pytest.raises(ZeroDivisionError):
            async with job_queue._db.write() as connection:
                await connection.set_progress_handler(step, 1)
                try:
                    assert list(await connection.execute_fetchall(_CLAIM, asked))
                finally:
                    await connection.set_progress_handler(None, 1)  # type: ignore[arg-type]
                raise ZeroDivisionError  # the claim is rolled back
        return taken

    async def grow(start: int, end: int) -> None:
        for kind in kinds:
            await job_queue.enqueue_many(
                kind, [{"asset_id": f"{'SFU'[n % 3]}{n:05d}"} for n in range(start, end)]
            )
        # All of the drive's files but the last of each kind are put off to later.
        async with job_queue._db.write() as connection:
            await connection.execute(
                "UPDATE jobs SET run_after = 1000000"
                " WHERE storage = ? AND json_extract(payload, '$.asset_id') <> ?",
                (DISK.key, f"F{end - 2:05d}"),
            )

    await grow(0, 30)
    short = [await steps(turn) for turn in (False, True)]
    await grow(30, 1500)
    long = [await steps(turn) for turn in (False, True)]
    for few, many in zip(short, long, strict=True):
        assert many <= few * 1.2, f"{short} steps with 120 rows, {long} with 6000"


async def test_a_row_is_queued_with_its_file_s_storage(job_queue: JobQueue) -> None:
    kind = noop_handler("probe")
    job_queue.storages_of = by_name
    top = await job_queue.enqueue(kind, {"asset_id": "S1"})
    await job_queue.enqueue(kind, {"asset_id": "F1"}, dedupe=True)
    await job_queue.enqueue_children(top, [(kind, {"asset_id": "S2"}), (kind, {"asset_id": "C1"})])
    await job_queue.enqueue_many(kind, [{"asset_id": "S3"}, {"asset_id": "U1"}])
    await job_queue.enqueue_many(kind, [{"asset_id": "F2"}], requested_by="someone")
    assert await _storages(job_queue) == {
        "S1": NAS.key,
        "F1": DISK.key,
        "S2": NAS.key,
        "C1": None,
        "S3": NAS.key,
        "U1": None,
        "F2": DISK.key,
    }


async def test_a_lookup_that_fails_never_fails_the_enqueue(job_queue: JobQueue) -> None:
    kind = noop_handler("probe")

    async def unreadable(_assets: Sequence[str]) -> Mapping[str, str | None]:
        raise OSError("the library could not be read")

    job_queue.storages_of = unreadable
    with capture_logs() as logs:
        await job_queue.enqueue(kind, {"asset_id": "S1"})
        await job_queue.enqueue(kind, {"folder": "no file, nothing to look up"})
    assert await _storages(job_queue) == {"S1": None, "None": None}
    assert [one["event"] for one in logs].count("jobs.storages_unknown") == 1


async def test_only_a_kind_that_reads_its_file_waits_for_its_storage(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asking a stash-box about a file on a full share opens nothing there, so it is not held."""
    job_queue.storages_of = by_name
    reads, asks = noop_handler("probe"), noop_handler("look_up")
    for n in range(3):
        await job_queue.enqueue(reads, {"asset_id": f"S{n}"})
    await job_queue.enqueue(asks, {"asset_id": "S9"}, run_after=1)
    await job_queue.enqueue(asks, {"asset_id": "S8"})
    monkeypatch.setattr(queue_claim, "full_storages", lambda: {NAS.key})
    job = await job_queue.claim(WORKER, limits={asks: 0})
    assert job is not None and await job_queue.give_way(job.id, WORKER, NAS.key)
    assert [await _claimed(job_queue) for _ in range(3)] == ["S9", "S8", None]
    assert job_queue.held_by == {reads: HELD_LANE}
    assert await _claimed(job_queue, limits={reads: 0}) is None
    assert job_queue.held_by[reads] != HELD_LANE, "paused says more than the full lane"


async def test_the_best_row_of_a_freed_storage_goes_first(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More urgent work on a full share is not overtaken for its place by less urgent work there."""
    job_queue.storages_of = by_name
    kind, other = noop_handler("probe"), noop_handler("thumb")
    job_queue.reads_its_file = {kind, other}
    await job_queue.enqueue(kind, {"asset_id": "S1"})
    await job_queue.enqueue(other, {"asset_id": "S2"}, priority=60)
    await job_queue.enqueue(other, {"asset_id": "F1"})
    monkeypatch.setattr(queue_claim, "full_storages", lambda: {NAS.key})
    assert [await _claimed(job_queue) for _ in range(2)] == ["F1", None]
    monkeypatch.setattr(queue_claim, "full_storages", set)
    assert [await _claimed(job_queue) for _ in range(2)] == ["S2", "S1"]


@pytest.mark.parametrize("stored", [False, True], ids=["storage unknown", "storage known"])
async def test_background_work_has_one_claim_in_a_few_and_never_before_a_press(
    job_queue: JobQueue, stored: bool
) -> None:
    """One kind holds all three urgencies, so its background rows are behind its own better ones."""
    if stored:
        job_queue.storages_of = by_name
    kind = noop_handler("probe")
    for name, priority, many in (
        ("Fb", BACKGROUND_PRIORITY, 3),
        ("Fo", 100, 3 * BACKGROUND_TURN),
        ("Fp", WAITED_ON_PRIORITY, 2),
    ):
        await job_queue.enqueue_many(
            kind, [{"asset_id": f"{name}{n}"} for n in range(many)], priority=priority
        )
    order = [str(await _claimed(job_queue))[1] for _ in range(2 + 2 * BACKGROUND_TURN)]
    ordinary = ["o"] * (BACKGROUND_TURN - 1)
    assert order == ["p", "p", *ordinary, "b", *ordinary, "b"]

    # A press that lands on the background's turn still goes first, and the turn is kept.
    job_queue._since_background = BACKGROUND_TURN - 1
    await job_queue.enqueue(kind, {"asset_id": "Fp9"}, priority=WAITED_ON_PRIORITY)
    assert [str(await _claimed(job_queue))[1] for _ in range(2)] == ["p", "b"]


async def test_background_work_that_gave_way_keeps_its_turn(job_queue: JobQueue) -> None:
    kind = noop_handler("probe")
    await job_queue.enqueue_many(kind, [{"asset_id": f"o{n}"} for n in range(3)])
    await job_queue.enqueue(kind, {"asset_id": "b"}, priority=BACKGROUND_PRIORITY)
    job_queue._since_background = BACKGROUND_TURN - 1
    job = await job_queue.claim(WORKER)
    assert job is not None and job.payload["asset_id"] == "b"
    assert await job_queue.give_way(job.id, WORKER, DISK.key)
    assert await _claimed(job_queue) == "b"
    assert await _claimed(job_queue) == "o0"


@pytest.mark.integration
async def test_every_place_freed_wakes_a_worker_while_rows_wait_for_it(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three places come back one after another with every worker idle for a minute: three jobs
    run together, so the second and third places woke a worker as the first did."""
    monkeypatch.setattr(lanes_module, "storage_for", lambda _path: NAS)
    lanes = StorageLanes(network_reads_at_once=3)
    lanes_module.install(lanes)
    inside: set[str] = set()
    done = asyncio.Event()

    async def read(context: JobContext) -> None:
        async with lanes_module.reading(_path(str(context.payload["asset_id"]))):
            inside.add(str(context.payload["asset_id"]))
            await done.wait()

    register_handler("identify", read, name="Identifying")
    pool = WorkerPool(
        job_queue, concurrency=6, poll_interval=60.0, watchdog=False, storages_of=by_name
    )
    await job_queue.enqueue_many("identify", [{"asset_id": f"S{n}"} for n in range(9)])
    viewing = [lanes.reading(Path(f"/nas/viewed{n}")) for n in range(3)]
    for one in viewing:
        await one.__aenter__()
    try:
        async with _running(pool):
            await until(lambda: pool._waking.idle_workers == 6, "every worker idle")
            for one in viewing:
                await one.__aexit__(None, None, None)
            await until(lambda: len(inside) == 3, "three jobs in the three places")
            done.set()
            await until(lambda: len(inside) == 9, "the rest after them")
    finally:
        lanes_module.install(None)


async def test_a_running_job_waits_in_a_lane_by_its_own_priority(
    job_queue: JobQueue, two_storages: StorageLanes
) -> None:
    """Three jobs past their first read wait for the share's one place: the most urgent has it."""
    order: list[str] = []

    async def read(context: JobContext) -> None:
        asset = str(context.payload["asset_id"])
        async with lanes_module.reading(_path("F")):
            pass
        if asset == "c":
            await until(lambda: lane.waiting == 2, "the less urgent two waiting first")
        async with lanes_module.reading(_path("S")):
            order.append(asset)

    register_handler("identify", read, name="Identifying")
    for asset, priority in (("a", 100), ("b", 100), ("c", WAITED_ON_PRIORITY)):
        await job_queue.enqueue("identify", {"asset_id": asset}, priority=priority)
    lane = two_storages.lane_for(_path("S"))
    pool = WorkerPool(job_queue, concurrency=3, poll_interval=60.0, watchdog=False)
    async with two_storages.reading(_path("S")), _running(pool):
        await until(lambda: lane.waiting == 3, "all three waiting in the lane")
        lane.give_back()
        await until(lambda: len(order) == 3, "all three read")
        await lane.take(lanes_module.ORDINARY)
    assert order[0] == "c"


# --- the walk that keeps the storages true


async def _rows(queue: JobQueue, assets: Sequence[str]) -> None:
    kind = noop_handler("probe")
    await queue.enqueue_many(kind, [{"asset_id": one} for one in assets])


async def test_rows_queued_without_a_storage_are_given_it_and_a_moved_file_s_is_corrected(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(giving_way, "STRETCH", 3)
    monkeypatch.setattr(giving_way, "WRITTEN_TOGETHER", 1)
    await _rows(job_queue, ["S1", "S2", "F1", "F2", "C1", "U1"])
    await job_queue.enqueue(noop_handler("scan"), {"root_id": "R1"})
    after: str | None = ""
    laps = 0
    while after is not None:
        after = await giving_way.write_storages(job_queue, by_name, after)
        laps += 1
    assert laps == 3
    known = {"S1": NAS.key, "S2": NAS.key, "F1": DISK.key, "F2": DISK.key}
    assert await _storages(job_queue) == {**known, "C1": None, "U1": None, "None": None}

    async def moved(assets: Sequence[str]) -> dict[str, str | None]:
        return {one: DISK.key for one in assets if one == "S1"} | dict.fromkeys(
            {"F1"} & set(assets)
        )

    monkeypatch.setattr(giving_way, "STRETCH", 100)
    written: list[int] = []
    write = job_queue.write_storage

    async def noted(job_ids: Sequence[str], storage: str | None) -> int:
        written.append(await write(job_ids, storage))
        return written[-1]

    job_queue.write_storage = noted  # type: ignore[method-assign]
    assert await giving_way.write_storages(job_queue, moved, "") is None
    found = await _storages(job_queue)
    assert (found["S1"], found["S2"], found["F1"]) == (DISK.key, NAS.key, None)
    assert await giving_way.write_storages(job_queue, moved, "") is None
    assert written == [1, 1], "a row already right is not written again"


async def test_a_row_claimed_meanwhile_keeps_what_its_own_read_found(job_queue: JobQueue) -> None:
    await _rows(job_queue, ["S1"])
    job = await job_queue.claim(WORKER)
    assert job is not None
    assert await job_queue.write_storage([job.id], NAS.key) == 0


async def test_the_walk_fills_the_line_then_looks_again_and_outlives_a_failure(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(giving_way, "STRETCH", 2)
    await _rows(job_queue, ["S1", "S2", "S3", "F1", "F2"])
    stop = asyncio.Event()
    asked = 0

    async def fails_once(assets: Sequence[str]) -> Mapping[str, str | None]:
        nonlocal asked
        asked += 1
        if asked == 2:
            raise OSError("the library could not be read")
        if asked == 7:
            stop.set()
        return await by_name(assets)

    with capture_logs() as logs:
        await asyncio.wait_for(
            giving_way.keep_storages(job_queue, fails_once, stop, every=0.01), EVENTUALLY_SECONDS
        )
    said = [one["event"] for one in logs if one["event"].startswith("jobs.storages")]
    assert said == ["jobs.storages_not_written", "jobs.storages_written"]
    assert None not in (await _storages(job_queue)).values()


async def test_the_pool_fills_the_rows_an_older_version_queued(job_queue: JobQueue) -> None:
    await _rows(job_queue, [f"S{n}" for n in range(5)])
    pool = WorkerPool(
        job_queue, concurrency=1, limits={"probe": 0}, watchdog=False, storages_of=by_name
    )
    async with _running(pool):
        began = time.monotonic()
        while None in (await _storages(job_queue)).values():
            assert time.monotonic() - began < EVENTUALLY_SECONDS
            await asyncio.sleep(0.01)
    assert pool._storages_task is None
