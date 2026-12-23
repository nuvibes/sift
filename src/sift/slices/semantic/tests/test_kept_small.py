# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library whose numbers do not fit in memory whole is ranked from a copy a quarter the size,
the nearest rows read again so their distances and their order are the exact ones."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from sift.kernel.db import Database, StatementRun, statement_budget
from sift.slices.semantic import kept as machinery
from sift.slices.semantic import kept_small
from sift.slices.semantic.kept import Allowance, Kept, Rows, small_row_bytes
from sift.slices.semantic.kept_files import frames_kept_for, kept_for
from sift.slices.semantic.kept_small import SmallRows
from sift.slices.semantic.store import DIMENSION, VectorStore

pytestmark = pytest.mark.integration

REVISION = "siglip2-test"
WHOLE = DIMENSION * 4 + machinery.ROW_EXTRA
SMALL = small_row_bytes(DIMENSION)


def described_like(count: int, seed: int = 3) -> npt.NDArray[np.float32]:
    """Unit vectors in clusters around one shared direction, as pictures are described."""
    pick = np.random.default_rng(seed)
    clusters = pick.standard_normal((40, DIMENSION)) * 0.8
    points = (
        pick.standard_normal(DIMENSION)
        + clusters[pick.integers(0, 40, count)]
        + 0.6 * pick.standard_normal((count, DIMENSION))
    )
    return (points / np.linalg.norm(points, axis=1, keepdims=True)).astype(np.float32)


def both(vectors: npt.NDArray[np.float32]) -> tuple[Rows, SmallRows]:
    """The same descriptions held whole and small, two rows to a file."""
    held = (
        Rows(revision=REVISION, generation=0, width=DIMENSION),
        SmallRows(revision=REVISION, generation=0, width=DIMENSION),
    )
    count = len(vectors)
    for one in held:
        one.add_many(
            [f"file{n // 2}" for n in range(count)],
            np.arange(1, count + 1, dtype=np.int64),
            np.arange(count, dtype=np.int64),
            vectors,
        )
    return held


@pytest.fixture
async def store(temp_db: Database) -> VectorStore:
    await temp_db.initialize_schema()
    return VectorStore(temp_db)


async def filled(store: VectorStore, count: int) -> npt.NDArray[np.float32]:
    """`count` files of one frame each, with room for them small and not whole."""
    vectors = described_like(count)
    for n, vector in enumerate(vectors):
        await store.put(f"file{n:04d}", [(n, vector.tolist())], revision=REVISION)
    # The files' count is kept by the records, which this fixture has none of.
    async with store._database.write() as connection:
        await connection.execute("UPDATE semantic_counts SET files = ?", (count,))
    store.keep_within((2 * count * SMALL + SMALL) * machinery.MEMORY_SHARE)
    return vectors


async def small_and_whole(store: VectorStore) -> None:
    """Both copies read, each of them small."""
    await store.start_copies(REVISION)
    copies: tuple[Kept, Kept] = (frames_kept_for(store._database), kept_for(store._database))
    for copy in copies:
        await copy.read_through()
        assert isinstance(copy._held, SmallRows)


def exact(vectors: npt.NDArray[np.float32], asked: npt.NDArray[np.float32]) -> list[int]:
    far = np.linalg.norm(vectors.astype(np.float64) - asked, axis=1)
    return [int(n) for n in np.argsort(far, kind="stable")]


# --- how near a rough ranking comes ------------------------------------------------------------


def test_a_rough_ranking_holds_the_exact_page_at_the_depth_it_is_taken() -> None:
    vectors = described_like(20_000)
    whole, small = both(vectors)
    pick = np.random.default_rng(8)
    shared = vectors.mean(axis=0)
    share = {100: 0.0, 1600: 0.0}
    for _ in range(40):
        # A phrase: a little of what one picture shows, the rest a direction of its own.
        own = pick.standard_normal(DIMENSION)
        asked = 0.3 * (vectors[pick.integers(len(vectors))] - shared)
        asked = (asked + own / np.linalg.norm(own)).astype(np.float32)
        for want in share:
            page = {moment for _, moment, _ in whole.rank(asked, want)}
            rough = small.ranking(asked, small.depth(want)).near
            share[want] += len(page & {moment for _, moment, _ in rough}) / want / 40

    assert share[100] >= 0.99 and share[1600] >= 0.98


def test_several_readers_find_what_one_does(monkeypatch: pytest.MonkeyPatch) -> None:
    vectors = described_like(1_100)
    small = both(vectors)[1]
    alone = small._products(vectors[4])
    monkeypatch.setattr(kept_small, "ROWS_A_READER", 300)
    monkeypatch.setattr(kept_small, "READERS", 3)

    together = small._products(vectors[4])

    assert together == pytest.approx(alone, abs=1e-3)
    assert alone / kept_small.SCALE == pytest.approx(vectors @ vectors[4], abs=0.02)


def test_a_small_ranking_keeps_to_the_marked_rows_and_an_empty_one_finds_nothing() -> None:
    vectors = described_like(60)
    small = both(vectors)[1]
    keep = small.rows_among({"file3", "file9"})

    found = small.ranking(vectors[0], 400, keep)

    assert {owner for owner, _, _ in found.near} == {"file3", "file9"}
    assert found.keys is not None and sorted(found.keys) == [7, 8, 19, 20]
    nobody = small.ranking(vectors[0], 400, small.rows_among(set()))
    assert (nobody.near, nobody.keys) == ([], [])


def test_a_small_row_added_alone_or_moved_is_held_as_the_rest() -> None:
    vectors = described_like(6)
    small = SmallRows(revision=REVISION, generation=0, width=0)
    for n, vector in enumerate(vectors):
        small.add(f"file{n}", n + 1, n, vector)
    small.drop("file0")

    assert small.vectors.dtype == np.int8 and small.size == 5
    assert small.ranking(vectors[5], 1).near[0][:2] == ("file5", 5)


# --- through the store -------------------------------------------------------------------------


async def test_a_small_copy_answers_with_the_exact_distances_in_the_exact_order(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept_small, "LEAST_DEEP", 1)
    vectors = await filled(store, 90)
    asked = vectors[11] + 0.02 * vectors[40]
    by_table = await store.nearest(asked.tolist(), revision=REVISION, limit=5)
    files_by_table = await store.nearest_files(asked.tolist(), revision=REVISION, limit=5)
    await small_and_whole(store)

    found = await store.nearest(asked.tolist(), revision=REVISION, limit=5)
    files = await store.nearest_files(asked.tolist(), revision=REVISION, limit=5)

    order = [f"file{n:04d}" for n in exact(vectors, asked)[:5]]
    assert [one.asset_id for one in found] == [one for one, _ in files] == order
    assert [one.distance for one in found] == [one.distance for one in by_table]
    assert [far for _, far in files] == [far for _, far in files_by_table]


async def test_a_small_copy_follows_every_write(store: VectorStore) -> None:
    vectors = await filled(store, 40)
    await small_and_whole(store)

    await store.put("twin", [(5, vectors[2].tolist())], revision=REVISION)
    await store.forget("file0002")
    await store.put("file0003", [(9, vectors[8].tolist())], revision=REVISION)
    found = await store.nearest(vectors[2].tolist(), revision=REVISION, limit=60)
    moved = await store.nearest(vectors[8].tolist(), revision=REVISION, limit=2)

    assert (found[0].asset_id, found[0].at_ms) == ("twin", 5)
    assert len(found) == 40 and "file0002" not in {one.asset_id for one in found}
    assert {(one.asset_id, one.at_ms) for one in moved} == {("file0003", 9), ("file0008", 8)}
    assert isinstance(frames_kept_for(store._database)._held, SmallRows)


async def test_a_row_gone_or_written_for_another_file_since_the_ranking_is_left_out(
    store: VectorStore,
) -> None:
    vectors = await filled(store, 6)
    await small_and_whole(store)
    async with store._database.write() as connection:
        await connection.execute("DELETE FROM semantic_frame_vectors WHERE frame = 1")
        await connection.execute(
            "UPDATE semantic_frame_vectors SET asset_id = 'another' WHERE frame = 2"
        )

    found = await store.nearest(vectors[0].tolist(), revision=REVISION, limit=6)
    assert {one.asset_id for one in found} == {f"file{n:04d}" for n in range(2, 6)}

    async with store._database.write() as connection:
        await connection.execute("DELETE FROM semantic_frame_vectors")
    assert await store.nearest(vectors[0].tolist(), revision=REVISION, limit=6) == []


@pytest.mark.parametrize("shown", [None, 3])
async def test_a_viewers_files_alone_are_read_again(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch, shown: int | None
) -> None:
    """Whether the viewer's files are found in one ranking of every file or ranked by themselves,
    the numbers of a file they may not see are never read."""
    monkeypatch.setattr(kept_small, "LEAST_DEEP", 3)
    vectors = await filled(store, 60)
    await small_and_whole(store)
    kept = frames_kept_for(store._database)
    theirs = {f"file{n:04d}" for n in (7, 23, 41)}
    read: list[set[str]] = []
    reads = store._database.fetch_all

    async def reading(sql: Any, params: Any = ()) -> Any:
        rows = await reads(sql, params)
        read.append({str(row["owner"]) for row in rows})
        return rows

    async def among(asset_ids: list[str] | None) -> set[str]:
        return set(theirs) if asset_ids is None else theirs & set(asset_ids)

    monkeypatch.setattr(store._database, "fetch_all", reading)
    found = await kept.nearest(
        store._database,
        vectors[0].tolist(),
        revision=REVISION,
        frames=60,
        among=among,
        shown=shown,
    )

    assert found is not None and read == [theirs]
    assert [one for one, _, _ in found] == [
        name for name in (f"file{n:04d}" for n in exact(vectors, vectors[0])) if name in theirs
    ]


async def test_a_viewer_shown_none_of_the_index_is_answered_without_a_read(
    store: VectorStore,
) -> None:
    vectors = await filled(store, 5)
    await small_and_whole(store)

    async def among(asset_ids: list[str] | None) -> set[str]:
        return set()

    kept = frames_kept_for(store._database)
    assert (
        await kept.nearest(
            store._database, vectors[0].tolist(), revision=REVISION, frames=4, among=among
        )
        == []
    )


# --- the room each form takes ------------------------------------------------------------------


def test_a_copy_that_fits_only_small_leaves_the_next_what_it_does_not_take() -> None:
    allowance = Allowance()
    allowance.budget = 1000
    counted = {"files": 3, "frames": 20}

    # Whole would be 2000, small is 600.
    assert allowance.room("files", counted, 100, 30) == 400
    assert allowance.room("files", {"files": 3, "frames": 6}, 100, 30) == 400
    assert allowance.room("files", {"files": 3, "frames": 60}, 100, 30) == 1000


async def test_the_numbers_are_held_whole_wherever_they_fit(store: VectorStore) -> None:
    await filled(store, 8)
    store.keep_within(8 * WHOLE * machinery.MEMORY_SHARE)
    await store.start_copies(REVISION)
    frames = frames_kept_for(store._database)
    await frames.read_through()

    assert type(frames._held) is Rows


# --- the guard: a small copy reads the same of the database at any size ------------------------


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


async def _asked_at(size: int, tmp_path: Path, heard: list[StatementRun]) -> tuple[int, int]:
    """The steps one search costs from the small copy, and from the vector table."""
    database = Database(tmp_path / f"small{size}.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        store = VectorStore(database)
        vectors = await filled(store, size)
        heard.clear()
        await store._nearest_frames_by_table(vectors[1].tolist(), REVISION, 40, None)
        table = sum(run.steps for run in heard)
        await small_and_whole(store)
        heard.clear()
        found = await store.nearest(vectors[1].tolist(), revision=REVISION, limit=5)
        assert found[0].asset_id == "file0001"
        assert not any("semantic_frames" in run.sql for run in heard)
        return sum(run.steps for run in heard), table
    finally:
        await database.close()


async def test_a_search_from_a_small_copy_costs_the_database_the_same_at_any_size(
    tmp_path: Path, hearing: list[StatementRun], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept_small, "LEAST_DEEP", 1)
    few, _ = await _asked_at(80, tmp_path, hearing)
    many, _ = await _asked_at(400, tmp_path, hearing)

    # Sixty rows read again by key: a few steps each, whatever the index holds.
    assert few == many and many <= math.ceil(40 * kept_small.DEEPER) * 20
