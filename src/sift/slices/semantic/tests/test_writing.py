# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several files' descriptions go in one write, each with its record, and each fails alone."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Iterator
from typing import Any

import pytest

from sift.kernel import db as kernel_db
from sift.kernel.db import Database, DatabaseError
from sift.kernel.db_judged import in_one_trip
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import JobCost, costing
from sift.slices.semantic import writing
from sift.slices.semantic.records import Records
from sift.slices.semantic.store import VectorStore
from sift.slices.semantic.tests.test_kept_files import unit
from sift.slices.semantic.writing import DescriptionWriter
from sift.testing.eventually import until

pytestmark = pytest.mark.integration

REVISION = "siglip2-test"
FILES = [f"file{n:02d}" for n in range(12)]


@pytest.fixture
async def writer(temp_db: Database) -> DescriptionWriter:
    await temp_db.initialize_schema()
    for asset_id in FILES:
        await temp_db.execute(
            "INSERT INTO assets (id, identity, media_type, size_bytes, added_at)"
            " VALUES (?, ?, 'image', 1, 1700000000)",
            (asset_id, f"digest-{asset_id}"),
        )
    store = VectorStore(temp_db)
    await store.ensure_ready()
    return DescriptionWriter(store)


@pytest.fixture
def writes(writer: DescriptionWriter, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """One entry a write block, once the index is ready."""
    seen: list[float] = []
    monkeypatch.setattr(
        kernel_db, "report_write_block", lambda _a, got, end: seen.append(end - got)
    )
    yield seen


def keep(writer: DescriptionWriter, asset_id: str, frames: int = 1) -> asyncio.Task[None]:
    pick = random.Random(asset_id)
    numbers = [(n * 1000, unit(pick)) for n in range(frames)]
    return asyncio.create_task(writer.keep(asset_id, numbers, revision=REVISION, at_ms=5))


async def queued(writer: DescriptionWriter, files: int) -> None:
    await until(lambda: len(writer._queue) == files, f"{files} files queued")


async def held(database: Database) -> tuple[set[str], set[str]]:
    """The files with numbers, and the files on record as described."""
    numbers = await database.fetch_all("SELECT DISTINCT asset_id FROM semantic_frame_keys")
    return {str(one["asset_id"]) for one in numbers}, await Records(database).settled_ids(REVISION)


async def test_files_that_waited_for_the_writer_go_in_one_write(
    writer: DescriptionWriter, writes: list[float], temp_db: Database
) -> None:
    async with temp_db.write():
        tasks = [keep(writer, one) for one in FILES[:6]]
        await queued(writer, 6)
    await asyncio.gather(*tasks)

    assert len(writes) == 2, "the write held above, and one for the six files"
    assert await held(temp_db) == (set(FILES[:6]), set(FILES[:6]))


async def test_a_write_carries_no_more_than_its_page(
    writer: DescriptionWriter, writes: list[float], temp_db: Database
) -> None:
    writer._pacer = PagePacer(4, most=4)
    async with temp_db.write():
        tasks = [keep(writer, one, frames=2) for one in FILES[:6]]
        await queued(writer, 6)
    await asyncio.gather(*tasks)

    assert len(writes) >= 1 + 3, "twelve frames, at most four a write"


async def test_a_long_file_is_measured_by_what_a_page_of_it_costs(
    writer: DescriptionWriter, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[tuple[float, int | None]] = []
    monkeypatch.setattr(
        writer._pacer, "held", lambda ms, *, carried=None: told.append((ms, carried))
    )
    monkeypatch.setattr(writing, "timed_writes", lambda: _Held(40.0))
    await keep(writer, FILES[0], frames=2 * writing.FIRST_FRAMES)

    assert told == [(20.0, 2 * writing.FIRST_FRAMES)]


class _Held:
    def __init__(self, ms: float) -> None:
        self.ms = ms

    def __enter__(self) -> _Held:
        return self

    def __exit__(self, *_: object) -> None:
        return None


async def test_a_file_that_left_the_library_fails_alone_and_leaves_nothing(
    writer: DescriptionWriter, temp_db: Database
) -> None:
    async with temp_db.write():
        good, gone, after = keep(writer, FILES[0]), keep(writer, "gone"), keep(writer, FILES[1])
        await queued(writer, 3)
    ended = await asyncio.gather(good, gone, after, return_exceptions=True)

    assert ended[0] is None and ended[2] is None
    assert isinstance(ended[1], Exception) and "FOREIGN KEY" in str(ended[1])
    assert await held(temp_db) == ({FILES[0], FILES[1]}, {FILES[0], FILES[1]})


async def test_a_stopped_task_takes_its_file_out_of_the_queue(
    writer: DescriptionWriter, writes: list[float], temp_db: Database
) -> None:
    async with temp_db.write():
        stopped, kept = keep(writer, FILES[0]), keep(writer, FILES[1])
        await queued(writer, 2)
        stopped.cancel()
        await queued(writer, 1)
    await kept

    assert stopped.cancelled()
    assert await held(temp_db) == ({FILES[1]}, {FILES[1]})


async def test_a_queue_emptied_before_its_turn_writes_nothing(
    writer: DescriptionWriter, temp_db: Database
) -> None:
    async with temp_db.write():
        stopped = keep(writer, FILES[0])
        await queued(writer, 1)
        stopped.cancel()
        await queued(writer, 0)
    assert writer._writing is not None
    await writer._writing

    assert await held(temp_db) == (set(), set())
    await keep(writer, FILES[0])


async def test_each_task_is_told_its_own_wait_and_its_own_part_of_the_hold(
    writer: DescriptionWriter, writes: list[float], temp_db: Database
) -> None:
    costs = [JobCost(), JobCost()]
    async with temp_db.write():
        tasks = []
        for cost, one in zip(costs, FILES, strict=False):
            with costing(cost):
                tasks.append(keep(writer, one, frames=20))
        await queued(writer, 2)
        writer._pacer = PagePacer(100, most=100)
        await asyncio.sleep(0.05)
    await asyncio.gather(*tasks)

    said = [cost.summary() for cost in costs]
    assert [one["writes"] for one in said] == [1, 1]
    assert all(one["writer_wait_ms"] >= 40 for one in said)
    # The parts add up to the one hold, so two tasks never count the same milliseconds.
    together = sum(one["writer_held_ms"] for one in said)
    assert 0 < together <= writes[-1] * 1000 + 2


async def test_a_library_that_refuses_writes_fails_every_file(
    writer: DescriptionWriter, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused() -> None:
        raise DatabaseError("damaged")

    with monkeypatch.context() as patched:
        patched.setattr(temp_db.damage, "refuse", refused)
        ended = await asyncio.gather(
            *(keep(writer, one) for one in FILES[:3]), return_exceptions=True
        )

    assert [str(one) for one in ended] == ["damaged"] * 3


async def test_a_close_leaves_no_task_waiting(writer: DescriptionWriter, temp_db: Database) -> None:
    async with temp_db.write():
        waiting = keep(writer, FILES[0])
        await queued(writer, 1)
        assert writer._writing is not None
        writer._writing.cancel()
        with pytest.raises(DatabaseError, match="closed"):
            await waiting


@pytest.mark.parametrize("fails", [False, True], ids=["kept", "refused"])
async def test_a_task_stopped_while_its_file_is_written_leaves_the_write_to_end(
    writer: DescriptionWriter, temp_db: Database, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    tasks: list[asyncio.Task[None]] = []

    async def stopped_meanwhile(*args: Any) -> None:
        await in_one_trip(*args)
        tasks[0].cancel()
        await until(tasks[0].done, "the task stopped")
        if fails:
            raise DatabaseError("damaged")

    monkeypatch.setattr(writing, "in_one_trip", stopped_meanwhile)
    tasks.append(keep(writer, FILES[0]))
    await asyncio.wait(tasks)
    assert writer._writing is not None
    await writer._writing

    assert tasks[0].cancelled()
    written = set() if fails else {FILES[0]}
    assert await held(temp_db) == (written, written)
