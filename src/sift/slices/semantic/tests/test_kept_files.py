# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copy "like this file" ranks in memory answers as the vector table does, and stays in step.

Until the copy is whole the table answers; once it is, ranking reads no stored vector at all, and
what it asks of the database is the same at any size of index.
"""

from __future__ import annotations

import asyncio
import math
import random
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel.db import Database, StatementRun, statement_budget
from sift.slices.semantic import kept as machinery
from sift.slices.semantic import store as store_module
from sift.slices.semantic.kept import Allowance, Ranking, Rows
from sift.slices.semantic.kept_files import KeptFiles, kept_for
from sift.slices.semantic.store import DIMENSION, VectorStore
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS

pytestmark = pytest.mark.integration

REVISION = "siglip2-test"


def unit(pick: random.Random) -> list[float]:
    values = [pick.gauss(0.0, 1.0) for _ in range(DIMENSION)]
    length = math.sqrt(sum(value * value for value in values))
    return [value / length for value in values]


@pytest.fixture
async def store(temp_db: Database) -> VectorStore:
    await temp_db.initialize_schema()
    return VectorStore(temp_db)


async def whole(store: VectorStore) -> KeptFiles:
    """The copy, once the read it started is over."""
    kept = kept_for(store._database)
    if kept._loading is not None:
        await kept._loading
    return kept


async def described(store: VectorStore, count: int, seed: int = 7) -> dict[str, list[float]]:
    pick = random.Random(seed)
    vectors = {f"file{n:04d}": unit(pick) for n in range(count)}
    for asset_id, vector in vectors.items():
        await store.put(asset_id, [(0, vector)], revision=REVISION)
    return vectors


async def test_the_copy_ranks_as_the_table_does(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machinery, "LOAD_BATCH", 7)
    vectors = await described(store, 60)
    asked = vectors["file0003"]

    by_table = await store.nearest_files(asked, revision=REVISION, limit=12)
    assert (await whole(store))._held is not None
    by_copy = await store.nearest_files(asked, revision=REVISION, limit=12)

    assert [one for one, _ in by_copy] == [one for one, _ in by_table]
    assert [far for _, far in by_copy] == pytest.approx([far for _, far in by_table], abs=1e-5)
    assert by_copy[0][0] == "file0003" and by_copy[0][1] == pytest.approx(0.0, abs=1e-5)


async def test_writes_after_the_copy_is_whole_are_ranked(store: VectorStore) -> None:
    vectors = await described(store, 20)
    await store.nearest_files(vectors["file0000"], revision=REVISION, limit=5)
    await whole(store)

    await store.put("twin", [(0, vectors["file0000"])], revision=REVISION)
    await store.forget("file0000")
    await store.put("file0001", [(0, vectors["file0002"])], revision=REVISION)
    await store.prune(["file0005"])
    found = dict(await store.nearest_files(vectors["file0000"], revision=REVISION, limit=30))
    moved = await store.nearest_files(vectors["file0002"], revision=REVISION, limit=2)

    assert found["twin"] == pytest.approx(0.0, abs=1e-5)
    assert "file0000" not in found and "file0005" not in found
    assert {one for one, _ in moved} == {"file0001", "file0002"}


async def test_a_viewer_is_ranked_among_their_own_files_however_far_down(
    store: VectorStore,
) -> None:
    vectors = await described(store, 300)
    kept = await whole_after_one_ask(store, vectors["file0000"])
    allowed = {f"file{n:04d}" for n in range(0, 300, 37)}
    asks: list[int | None] = []

    async def among(asset_ids: list[str] | None) -> set[str]:
        asks.append(None if asset_ids is None else len(asset_ids))
        return set(allowed) if asset_ids is None else allowed & set(asset_ids)

    found = await kept.nearest(
        store._database, vectors["file0000"], revision=REVISION, limit=5, among=among
    )
    sized = await kept.nearest(
        store._database,
        vectors["file0000"],
        revision=REVISION,
        limit=5,
        among=among,
        shown=len(allowed),
    )
    everything = await kept.nearest(
        store._database, vectors["file0000"], revision=REVISION, limit=400, among=None
    )

    assert found is not None and sized is not None and everything is not None
    assert found == sized
    assert [one for one, _ in found] == [one for one, _ in everything if one in allowed][:5]
    # Unsized: one ask over every row, then the viewer's files by themselves. Sized from a
    # narrow share: the viewer's files by themselves from the start.
    assert asks == [8, None, None]


async def whole_after_one_ask(store: VectorStore, asked: list[float]) -> KeptFiles:
    await store.nearest_files(asked, revision=REVISION, limit=1)
    return await whole(store)


async def test_a_copy_larger_than_its_allowance_is_never_held(store: VectorStore) -> None:
    vectors = await described(store, 10)
    store.keep_within(64)

    first = await store.nearest_files(vectors["file0001"], revision=REVISION, limit=3)
    kept = await whole(store)
    again = await store.nearest_files(vectors["file0001"], revision=REVISION, limit=3)

    assert kept._held is None and kept._loading is None
    assert again == first


def test_the_allowance_is_a_share_of_the_machine() -> None:
    allowance = Allowance()
    allowance.keep_within(64 << 30)
    assert allowance.budget == (64 << 30) // machinery.MEMORY_SHARE
    allowance.keep_within(None)
    assert allowance.budget == machinery.DEFAULT_BUDGET


async def test_throwing_the_index_away_drops_the_copy(store: VectorStore) -> None:
    vectors = await described(store, 10)
    kept = await whole_after_one_ask(store, vectors["file0000"])

    await store.clear()

    assert kept._held is None
    assert await store.nearest_files(vectors["file0000"], revision=REVISION, limit=3) == ()
    await whole(store)
    await store.put("fresh", [(0, vectors["file0000"])], revision=REVISION)
    assert [
        one for one, _ in await store.nearest_files(vectors["file0000"], revision=REVISION, limit=3)
    ] == ["fresh"]


async def test_another_model_is_read_afresh(store: VectorStore) -> None:
    vectors = await described(store, 5)
    await whole_after_one_ask(store, vectors["file0000"])
    await store.put("other", [(0, vectors["file0000"])], revision="another-model")

    first = await store.nearest_files(vectors["file0000"], revision="another-model", limit=3)
    await whole(store)
    second = await store.nearest_files(vectors["file0000"], revision="another-model", limit=3)

    assert [one for one, _ in first] == [one for one, _ in second] == ["other"]


async def test_too_many_unasked_writes_drop_the_copy(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    vectors = await described(store, 5)
    kept = await whole_after_one_ask(store, vectors["file0000"])
    monkeypatch.setattr(machinery, "PENDING_LIMIT", 2)

    for asset_id in ("a", "b", "c"):
        await store.put(asset_id, [(0, vectors["file0001"])], revision=REVISION)

    assert kept._held is None and not kept._pending
    assert len(await store.nearest_files(vectors["file0001"], revision=REVISION, limit=10)) == 8


async def test_a_copy_that_cannot_be_read_leaves_the_table_answering(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    vectors = await described(store, 5)
    monkeypatch.setattr(KeptFiles, "batch", "SELECT no_such_column FROM semantic_file_keys")

    first = await store.nearest_files(vectors["file0000"], revision=REVISION, limit=2)
    kept = await whole(store)
    again = await store.nearest_files(vectors["file0000"], revision=REVISION, limit=2)

    assert kept._held is None and kept._loading is None
    assert again == first


async def test_an_empty_index_read_whole_takes_its_width_from_the_first_file(
    store: VectorStore,
) -> None:
    await store.ensure_ready()
    pick = random.Random(3)
    asked = unit(pick)
    assert await store.nearest_files(asked, revision=REVISION, limit=2) == ()
    kept = await whole(store)
    assert kept._held is not None and kept._held.size == 0

    await store.put("first", [(0, asked)], revision=REVISION)

    assert [one for one, _ in await store.nearest_files(asked, revision=REVISION, limit=2)] == [
        "first"
    ]


def test_a_dropped_row_is_filled_by_the_last() -> None:
    held = Rows(revision=REVISION, generation=0, width=2)
    for n, asset_id in enumerate("abc"):
        held.add(asset_id, n + 1, 0, np.array([float(n), 1.0], np.float32))
    held.drop("a")
    held.drop("missing")

    assert held.owners == ["c", "b"] and held.rows_of == {"c": [0], "b": [1]}
    assert held.rank(np.array([2.0, 1.0], np.float32), 5) == [("c", 0, 0.0), ("b", 0, 1.0)]


def test_a_file_s_rows_are_replaced_together_wherever_they_sit() -> None:
    held = Rows(revision=REVISION, generation=0, width=1)
    for key, (owner, at) in enumerate([("a", 0), ("b", 0), ("a", 5), ("c", 0), ("a", 9)]):
        held.add(owner, key, at, np.array([float(key)], np.float32))

    held.replace("a", [(7, 3, np.array([7.0], np.float32))])

    assert sorted(held.owners) == ["a", "b", "c"]
    assert {owner: [held.owners[row] for row in rows] for owner, rows in held.rows_of.items()} == {
        "a": ["a"],
        "b": ["b"],
        "c": ["c"],
    }
    assert held.rank(np.array([7.0], np.float32), 1) == [("a", 3, 0.0)]
    assert [owner for owner, _, _ in held.rank(np.array([0.0], np.float32), 3)] == ["b", "c", "a"]


def test_equal_distances_are_ordered_by_their_key() -> None:
    held = Rows(revision=REVISION, generation=0, width=2)
    for asset_id, key in (("late", 9), ("early", 2)):
        held.add(asset_id, key, 0, np.array([1.0, 0.0], np.float32))

    ranked = held.rank(np.array([0.0, 1.0], np.float32), 2)
    assert [owner for owner, _, _ in ranked] == ["early", "late"]
    assert held.rank(np.array([0.0, 1.0], np.float32), 0) == []


async def test_a_write_while_the_files_copy_is_read_is_applied_once_it_is_whole(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    vectors = await described(store, 6)
    kept = kept_for(store._database)
    reached, gate = asyncio.Event(), asyncio.Event()
    reads = kept._batch

    async def read_then_wait(database: Database, revision: str, after: int, limit: int) -> Any:
        rows = await reads(database, revision, after, limit)
        if rows:
            reached.set()
            await gate.wait()
        return rows

    monkeypatch.setattr(kept, "_batch", read_then_wait)
    await store.nearest_files(vectors["file0000"], revision=REVISION, limit=3)
    await reached.wait()
    await store.forget("file0002")
    await store.put("during", [(0, vectors["file0001"])], revision=REVISION)
    gate.set()
    await whole(store)

    assert kept._held is not None
    found = dict(await store.nearest_files(vectors["file0001"], revision=REVISION, limit=10))
    assert "file0002" not in found and found["during"] == pytest.approx(0.0, abs=1e-5)


async def test_a_file_described_by_another_model_leaves_this_models_copy(
    store: VectorStore,
) -> None:
    """A file described by a second set keeps this set's numbers, in the copy as in the store:
    a switch-over writes beside the set searches read, and they read on undisturbed."""
    vectors = await described(store, 30)
    await whole_after_one_ask(store, vectors["file0000"])
    other = unit(random.Random(11))

    await store.put("file0001", [(0, other)], revision="another-model")

    kept = await store.nearest_files(other, revision=REVISION, limit=10)
    rows = await store._database.fetch_all(
        store_module._NEAREST_FILES,
        {"vector": store_module._pack(other), "k": 10, "revision": REVISION},
    )
    assert [one for one, _ in kept] == [str(row["asset_id"]) for row in rows]
    assert len(await store.describes("file0001", revision=REVISION)) == len(other)


def test_a_reset_never_waits_for_a_ranking_and_a_change_meanwhile_is_kept() -> None:
    """A ranking under way answers from the copy it began with; a reset or a write meanwhile
    takes only the moment the shared state is held, and the next ask sees both."""
    begun, release = threading.Event(), threading.Event()

    class Slow(Rows):
        def rank(self, query: Any, want: int, keep: Any = None) -> Any:
            begun.set()
            release.wait(HELD_SECONDS)
            return super().rank(query, want, keep)

    kept = KeptFiles(Allowance())
    held = Slow(revision=REVISION, generation=0, width=1)
    held.add("a", 1, 0, np.array([1.0], np.float32))
    kept._held = held
    answer: list[Any] = []
    ranking = threading.Thread(
        target=lambda: answer.append(kept._rank(np.array([1.0], np.float32), REVISION, 1, None))
    )
    ranking.start()
    assert begun.wait(EVENTUALLY_SECONDS)
    kept.noted("b", REVISION, 2, np.array([1.0], np.float32).tobytes())
    assert list(kept._pending) and ranking.is_alive()
    kept.reset()
    release.set()
    ranking.join(EVENTUALLY_SECONDS)

    assert answer == [Ranking([("a", 0, 0.0)])]
    assert kept._rank(np.array([1.0], np.float32), REVISION, 1, None) is None


# --- the guard: ranking from the copy costs the database the same at any size ------------------


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


async def _asked_at(size: int, tmp_path: Path, heard: list[StatementRun]) -> list[StatementRun]:
    database = Database(tmp_path / f"kept{size}.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        store = VectorStore(database)
        vectors = await described(store, size)
        await whole_after_one_ask(store, vectors["file0000"])
        heard.clear()
        found = await store.nearest_files(vectors["file0001"], revision=REVISION, limit=10)
        assert found[0][0] == "file0001"
        return list(heard)
    finally:
        await database.close()


async def test_ranking_from_the_copy_reads_no_vector_and_does_not_grow_with_the_index(
    tmp_path: Path, hearing: list[StatementRun]
) -> None:
    small = await _asked_at(40, tmp_path, hearing)
    large = await _asked_at(400, tmp_path, hearing)

    assert not any("semantic_files" in run.sql or "semantic_frames" in run.sql for run in large)
    assert [run.name for run in small] == [run.name for run in large]
    assert sum(run.steps for run in large) == sum(run.steps for run in small)


def test_a_dropped_last_row_and_a_growing_copy() -> None:
    held = Rows(revision=REVISION, generation=0, width=2)
    for n in range(1100):
        held.add(f"f{n}", n, 0, np.array([float(n), 0.0], np.float32))
    held.drop("f1099")

    assert held.size == 1099 and len(held.vectors) >= 1100
    assert held.rank(np.array([3.0, 0.0], np.float32), 1)[0][0] == "f3"


def test_nothing_is_noted_while_no_copy_is_held_or_read() -> None:
    copy = KeptFiles(Allowance())
    copy.forgotten("clip")
    copy.noted("clip", REVISION, 1, np.zeros(2, np.float32).tobytes())

    assert not copy._pending


async def test_a_copy_read_across_a_reset_is_thrown_away(store: VectorStore) -> None:
    vectors = await described(store, 5)
    await store.nearest_files(vectors["file0000"], revision=REVISION, limit=1)
    kept = kept_for(store._database)
    kept.reset()
    await whole(store)
    assert kept._held is None

    stale = Rows(revision=REVISION, generation=kept._generation - 1, width=2)
    kept._install(stale)
    assert kept._held is None


async def test_a_description_pooled_on_reading_is_ranked(store: VectorStore) -> None:
    vectors = await described(store, 5)
    async with store._database.write() as connection:
        await connection.execute("DELETE FROM semantic_pooled WHERE asset_id = 'file0004'")
        await connection.execute("DELETE FROM semantic_file_keys WHERE asset_id = 'file0004'")
    kept = await whole_after_one_ask(store, vectors["file0000"])
    assert kept._held is not None and "file0004" not in kept._held.rows_of

    await store.describes("file0004", revision=REVISION)
    found = await store.nearest_files(vectors["file0004"], revision=REVISION, limit=1)

    assert [one for one, _ in found] == ["file0004"]
    assert found[0][1] == pytest.approx(0.0, abs=1e-5)


def test_rounding_in_the_product_never_puts_a_nearer_file_outside_the_page() -> None:
    """Far from the origin the float32 product rounds by more than the gaps between files; the
    distance taken over the candidates is what orders them."""
    asked = np.array([1000.0, 0.0, 0.0], np.float32)
    points = np.array(
        [
            [1000.0172729492188, 0.04108090698719025, 0.01652185432612896],
            [999.934814453125, 0.04526779428124428, 0.022318728268146515],
            [999.97314453125, 0.02905590459704399, 0.018228620290756226],
            [1000.0147094726562, 0.0014211121015250683, 0.027335649356245995],
            [999.9631958007812, -0.008145497180521488, -0.024105966091156006],
            [1000.0299682617188, 0.0019861054606735706, -0.01462283730506897],
        ],
        np.float32,
    )
    held = Rows(revision=REVISION, generation=0, width=3)
    for n, point in enumerate(points):
        held.add(f"p{n}", n, 0, point)

    nearest = int(np.argmin(np.linalg.norm(points.astype(np.float64) - asked, axis=1)))
    assert [owner for owner, _, _ in held.rank(asked, 1)] == [f"p{nearest}"] == ["p3"]


def test_a_distance_is_summed_as_the_table_sums_it_to_the_last_digit() -> None:
    """The table adds the squares in order, one at a time, in single precision; a sum taken in
    another order differs in the last digit and can swap two near files."""
    pick = np.random.default_rng(5)
    points = pick.standard_normal((64, 768)).astype(np.float32)
    asked = pick.standard_normal(768).astype(np.float32)
    held = Rows(revision=REVISION, generation=0, width=768)
    for n, point in enumerate(points):
        held.add(f"p{n}", n, 0, point)

    def summed(point: np.ndarray) -> float:
        total = np.float32(0.0)
        for value in point - asked:
            total = np.float32(total + np.float32(value * value))
        return float(np.sqrt(total))

    by_hand = sorted((summed(point), n) for n, point in enumerate(points))
    assert [(far, int(owner[1:])) for owner, _, far in held.rank(asked, 64)] == by_hand
