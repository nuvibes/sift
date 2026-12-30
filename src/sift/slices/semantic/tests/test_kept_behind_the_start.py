# SPDX-License-Identifier: AGPL-3.0-or-later
"""Search by look's copies are read behind the start, so the first search after a start ranks
from memory rather than the vector table; refused before any read where they do not fit."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.log import job_cost
from sift.slices.semantic import kept as machinery
from sift.slices.semantic.kept import Allowance, Rows
from sift.slices.semantic.kept_files import KeptFrames, frames_kept_for, kept_for
from sift.slices.semantic.service import SemanticService
from sift.slices.semantic.store import DIMENSION, VectorStore
from sift.slices.semantic.tests.test_kept_frames import REVISION, described, unit
from sift.testing.authz import booted
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.integration


@pytest.fixture
async def store(temp_db: Database) -> VectorStore:
    await temp_db.initialize_schema()
    return VectorStore(temp_db)


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


async def _read_through(store: VectorStore) -> None:
    await frames_kept_for(store._database).read_through()
    await kept_for(store._database).read_through()


def _vectors(heard: list[StatementRun]) -> list[str]:
    return [
        run.sql
        for run in heard
        if any(
            name in run.sql
            for name in ("semantic_frames", "semantic_frame_vectors", "semantic_files ")
        )
    ]


async def _first_search_after_start(
    size: int, tmp_path: Path, heard: list[StatementRun]
) -> list[StatementRun]:
    database = Database(tmp_path / f"start{size}.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        store = VectorStore(database)
        files = await described(store, size)
        await store.start_copies(REVISION)
        await _read_through(store)
        heard.clear()
        found = await store.nearest(files["file0001"][1], revision=REVISION, limit=10)
        alike = await store.nearest_files(files["file0002"][0], revision=REVISION, limit=3)
        assert (found[0].asset_id, found[0].at_ms) == ("file0001", 1000)
        assert alike[0][0] == "file0002"
        return list(heard)
    finally:
        await database.close()


async def test_the_first_search_after_the_start_reads_no_vector_at_any_size(
    tmp_path: Path, hearing: list[StatementRun]
) -> None:
    small = await _first_search_after_start(30, tmp_path, hearing)
    large = await _first_search_after_start(300, tmp_path, hearing)

    assert _vectors(large) == []
    assert [run.name for run in small] == [run.name for run in large]
    assert sum(run.steps for run in large) == sum(run.steps for run in small)


@pytest.mark.parametrize(("copied", "waits"), [(8, True), (4, False)])
async def test_a_search_while_the_copy_is_read_reads_no_row_twice_once_most_is_held(
    hearing: list[StatementRun],
    store: VectorStore,
    monkeypatch: pytest.MonkeyPatch,
    copied: int,
    waits: bool,
) -> None:
    """Ten rows, two a batch: with eight copied the search waits for the last two, and with four
    the table is the quicker answer."""
    monkeypatch.setattr(machinery, "LOAD_BATCH", 2)
    pick = random.Random(9)
    vectors = [unit(pick) for _ in range(10)]
    for n, vector in enumerate(vectors):
        await store.put(f"file{n:04d}", [(n, vector)], revision=REVISION)
    expected = await store._nearest_frames_by_table(vectors[3], REVISION, 5, None)
    kept = frames_kept_for(store._database)
    reached, gate = asyncio.Event(), asyncio.Event()
    reads = kept._batch

    async def held_up(database: Database, revision: str, after: int, limit: int) -> Any:
        if after == copied:
            reached.set()
            await gate.wait()
        return await reads(database, revision, after, limit)

    monkeypatch.setattr(kept, "_batch", held_up)
    await store.start_copies(REVISION)
    await reached.wait()
    # A file described again and one new, while the copy is read: both are in either answer.
    await store.put("late", [(77, vectors[3])], revision=REVISION)
    await store.put("file0003", [(3, vectors[3])], revision=REVISION)
    hearing.clear()
    search = asyncio.create_task(store.nearest(vectors[3], revision=REVISION, limit=3))
    if waits:
        await asyncio.sleep(0.05)
        assert not search.done()
    else:
        await asyncio.wait_for(search, EVENTUALLY_SECONDS)
    gate.set()
    found = await search

    by_table = [run for run in hearing if "MATCH" in run.sql]
    assert len(by_table) == (0 if waits else 1)
    assert {one.asset_id for one in found[:2]} == {"late", "file0003"}
    assert found[2].asset_id == expected[1][0]
    await _read_through(store)


async def test_a_search_stopped_while_it_waits_leaves_the_copy_being_read(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machinery, "LOAD_BATCH", 2)
    files = await described(store, 4)
    kept = frames_kept_for(store._database)
    reached, gate = asyncio.Event(), asyncio.Event()
    reads = kept._batch

    async def held_up(database: Database, revision: str, after: int, limit: int) -> Any:
        rows = await reads(database, revision, after, limit)
        if not rows:
            reached.set()
            await gate.wait()
        return rows

    monkeypatch.setattr(kept, "_batch", held_up)
    await store.start_copies(REVISION)
    await reached.wait()
    asked = files["file0001"][0]
    search = asyncio.create_task(store.nearest(asked, revision=REVISION, limit=3))
    await asyncio.sleep(0.05)
    search.cancel()
    with pytest.raises(asyncio.CancelledError):
        await search
    assert kept._loading is not None
    gate.set()
    await _read_through(store)

    assert kept._held is not None and kept._read_so_far is None


async def test_nothing_is_read_where_this_model_described_nothing(store: VectorStore) -> None:
    await store.start_copies(REVISION)
    assert frames_kept_for(store._database)._loading is None

    await described(store, 3)
    await store.start_copies("another-model")

    assert frames_kept_for(store._database)._loading is None
    assert kept_for(store._database)._loading is None


async def test_nothing_is_read_once_every_described_file_is_forgotten(store: VectorStore) -> None:
    await store.put("only", [(0, unit(random.Random(5)))], revision=REVISION)
    await store.forget("only")

    await store.start_copies(REVISION)

    assert frames_kept_for(store._database)._loading is None


async def test_a_start_after_the_copy_is_whole_reads_nothing_again(store: VectorStore) -> None:
    await described(store, 4)
    await store.start_copies(REVISION)
    await _read_through(store)
    held = frames_kept_for(store._database)._held

    await store.start_copies(REVISION)

    assert frames_kept_for(store._database)._loading is None
    assert frames_kept_for(store._database)._held is held


async def test_copies_that_do_not_fit_are_refused_after_the_first_batch(
    store: VectorStore, monkeypatch: Any
) -> None:
    monkeypatch.setattr(machinery, "LOAD_BATCH", 2)
    files = await described(store, 6)
    # Room for two rows of the twelve frames: the batch that says the width is the only read.
    store.keep_within(2 * (DIMENSION * 4 + machinery.ROW_EXTRA) * machinery.MEMORY_SHARE)
    batches: list[int] = []
    real = KeptFrames._batch

    async def counted(self: KeptFrames, *args: Any) -> Any:
        batches.append(1)
        return await real(self, *args)

    monkeypatch.setattr(KeptFrames, "_batch", counted)

    await store.start_copies(REVISION)
    await _read_through(store)

    frames = frames_kept_for(store._database)
    assert frames._held is None and frames._refused == (frames._generation, REVISION)
    assert len(batches) == 1
    # The table answers instead.
    found = await store.nearest(files["file0003"][0], revision=REVISION, limit=1)
    assert found[0].asset_id == "file0003"


async def test_a_refusal_reserves_nothing(store: VectorStore, monkeypatch: Any) -> None:
    await described(store, 6)
    store.keep_within(2 * (DIMENSION * 4 + machinery.ROW_EXTRA) * machinery.MEMORY_SHARE)
    reserved: list[int] = []
    real = Rows.reserve

    def counting(rows: Rows, wanted: int) -> None:
        reserved.append(wanted)
        real(rows, wanted)

    monkeypatch.setattr(Rows, "reserve", counting)
    await store.start_copies(REVISION)
    await _read_through(store)

    # The files' count is not kept in this fixture, so their copy reserves nothing either.
    assert max(reserved, default=0) == 0


async def test_the_read_runs_as_background_work_held_until_close(
    store: VectorStore, monkeypatch: Any
) -> None:
    await described(store, 3)
    costs: list[object] = []
    real = KeptFrames._batch

    async def watched(self: KeptFrames, *args: Any) -> Any:
        costs.append(job_cost())
        return await real(self, *args)

    monkeypatch.setattr(KeptFrames, "_batch", watched)
    await store.start_copies(REVISION)
    loading = frames_kept_for(store._database)._loading
    assert loading is not None and loading in store._database._held_until_close
    await _read_through(store)

    assert costs and all(cost is not None for cost in costs)


def test_rows_added_together_equal_rows_added_one_by_one() -> None:
    pick = random.Random(3)
    vectors = np.asarray([unit(pick) for _ in range(9)], np.float32)
    owners = [f"f{n % 4}" for n in range(9)]
    one = Rows(revision=REVISION, generation=0, width=DIMENSION)
    for n in range(9):
        one.add(owners[n], 10 + n, 100 * n, vectors[n])
    many = Rows(revision=REVISION, generation=0, width=DIMENSION)
    many.add_many(
        owners[:4], np.arange(10, 14, dtype=np.int64), np.arange(0, 400, 100), vectors[:4]
    )
    many.add_many(
        owners[4:], np.arange(14, 19, dtype=np.int64), np.arange(400, 900, 100), vectors[4:]
    )

    assert many.owners == one.owners and many.rows_of == one.rows_of
    size = one.size
    assert np.array_equal(many.vectors[:size], one.vectors[:size])
    assert np.array_equal(many.keys[:size], one.keys[:size])
    assert np.array_equal(many.moments[:size], one.moments[:size])
    assert np.allclose(many.squares[:size], one.squares[:size], rtol=1e-6)


class _Store:
    available = True

    def __init__(self) -> None:
        self.started: list[str] = []

    async def start_copies(self, revision: str) -> None:
        self.started.append(revision)


@pytest.mark.parametrize(("reading", "started"), [(None, []), ("rev", ["rev"])])
async def test_the_service_starts_the_copies_only_while_switched_on(
    reading: str | None, started: list[str]
) -> None:
    service = object.__new__(SemanticService)
    fake = _Store()
    service._store = fake  # type: ignore[assignment]

    async def _reading() -> str | None:
        return reading

    service._reading = _reading  # type: ignore[method-assign]
    await service.start_copies()

    assert fake.started == started


def test_the_start_asks_for_the_copies(tmp_path: Path, monkeypatch: Any) -> None:
    asked: list[bool] = []

    async def noted(self: SemanticService) -> None:
        asked.append(True)

    monkeypatch.setattr(SemanticService, "start_copies", noted)
    with booted(tmp_path):
        deadline = time.monotonic() + 30
        while not asked and time.monotonic() < deadline:
            time.sleep(0.05)

    assert asked == [True]


def test_a_start_whose_copies_fail_goes_on(tmp_path: Path, monkeypatch: Any) -> None:
    asked: list[bool] = []

    async def failing(self: SemanticService) -> None:
        asked.append(True)
        raise RuntimeError("unreadable")

    monkeypatch.setattr(SemanticService, "start_copies", failing)
    with booted(tmp_path) as client:
        deadline = time.monotonic() + 30
        while not asked and time.monotonic() < deadline:
            time.sleep(0.05)
        assert client.get("/health").status_code == 200

    assert asked == [True]


def test_a_copy_never_started_reads_nothing() -> None:
    kept = KeptFrames(Allowance())
    assert kept._loading is None and kept._held is None
