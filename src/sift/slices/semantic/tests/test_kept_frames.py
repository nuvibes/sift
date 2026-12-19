# SPDX-License-Identifier: AGPL-3.0-or-later
"""Search by look ranks every frame from a copy in memory, exactly as the vector table does.

The plain table of frame numbers is written with the vector table in one transaction and never
differs from it; an index made before it is copied in the background, a batch a write. Once the
copy is whole a search reads no stored vector, and what it asks of the database is the same at any
size of index.
"""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel.db import Database, StatementRun, statement_budget
from sift.slices.semantic import kept as machinery
from sift.slices.semantic import store as store_module
from sift.slices.semantic.kept import Allowance
from sift.slices.semantic.kept_files import KeptFrames, frames_kept_for, kept_for
from sift.slices.semantic.schema import COMPONENT, VERSION
from sift.slices.semantic.store import DIMENSION, Neighbour, VectorStore, frame_vectors_filled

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


async def whole(store: VectorStore) -> KeptFrames:
    """The frames' copy, once the read it started is over."""
    kept = frames_kept_for(store._database)
    if kept._loading is not None:
        await kept._loading
    return kept


async def described(store: VectorStore, count: int, seed: int = 7) -> dict[str, list[list[float]]]:
    """`count` files of one to three frames each."""
    pick = random.Random(seed)
    files = {f"file{n:04d}": [unit(pick) for _ in range(1 + n % 3)] for n in range(count)}
    for asset_id, frames in files.items():
        await store.put(
            asset_id, [(1000 * at, vector) for at, vector in enumerate(frames)], revision=REVISION
        )
    return files


async def by_table(store: VectorStore, vector: list[float], limit: int) -> list[Neighbour]:
    """The vector table's answer, the copy set aside and refused for the while."""
    kept = frames_kept_for(store._database)
    held, refused = kept._held, kept._refused
    kept._held, kept._refused = None, (kept._generation, REVISION)
    try:
        return await store.nearest(vector, revision=REVISION, limit=limit)
    finally:
        kept._held, kept._refused = held, refused


def tied(found: list[Neighbour]) -> list[tuple[float, str, int]]:
    """An answer in order, files at exactly one distance in either order (the table's own order
    among exact ties is not the key's)."""
    return sorted((round(one.distance, 5), one.asset_id, one.at_ms) for one in found)


_PLAIN = (
    "SELECT frame, asset_id, revision, at_ms, vector FROM semantic_frame_vectors ORDER BY frame"
)
_INDEXED = (
    "SELECT rowid, asset_id, revision, at_ms, embedding FROM semantic_frames"
    " WHERE rowid IN (SELECT frame FROM semantic_frame_keys) ORDER BY rowid"
)


async def assert_in_step(database: Database) -> None:
    """The plain table holds exactly the vector table's frames, key for key, number for number."""
    plain = [tuple(row) for row in await database.fetch_all(_PLAIN)]
    keyed = await database.fetch_one("SELECT COUNT(*) AS n FROM semantic_frame_keys")
    indexed = [tuple(row) for row in await database.fetch_all(_INDEXED)]
    assert keyed is not None and int(keyed["n"]) == len(indexed)
    assert plain == indexed


# --- the same answer ---------------------------------------------------------------------------


async def test_the_copy_ranks_frames_as_the_table_does(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(machinery, "LOAD_BATCH", 7)
    files = await described(store, 60)
    asked = files["file0004"][1]

    first = await store.nearest(asked, revision=REVISION, limit=12)
    assert (await whole(store))._held is not None
    by_copy = await store.nearest(asked, revision=REVISION, limit=12)

    assert [(one.asset_id, one.at_ms) for one in by_copy] == [
        (one.asset_id, one.at_ms) for one in first
    ]
    assert [one.distance for one in by_copy] == pytest.approx(
        [one.distance for one in first], abs=1e-5
    )
    assert (by_copy[0].asset_id, by_copy[0].at_ms) == ("file0004", 1000)


async def test_every_write_is_ranked_and_the_plain_table_never_differs(
    store: VectorStore,
) -> None:
    files = await described(store, 30)
    await store.nearest(files["file0000"][0], revision=REVISION, limit=5)
    await whole(store)

    await store.put(
        "twin", [(5, files["file0000"][0]), (9, files["file0001"][0])], revision=REVISION
    )
    await store.forget("file0000")
    await store.put("file0002", [(7, files["file0003"][0])], revision=REVISION)
    await store.prune(["file0005", "file0006"])
    await store.put("blank", [], revision=REVISION)
    with pytest.raises(ValueError):
        # Refused on its second frame: the whole write rolls back, the first frame with it.
        await store.put("broken", [(0, files["file0007"][0]), (1, [0.0])], revision=REVISION)
    await assert_in_step(store._database)

    for asked in (files["file0000"][0], files["file0003"][0], files["file0008"][2]):
        ranked = await store.nearest(asked, revision=REVISION, limit=40)
        assert tied(ranked) == tied(await by_table(store, asked, 40))
    found = {
        one.asset_id: one
        for one in await store.nearest(files["file0000"][0], revision=REVISION, limit=40)
    }
    assert found["twin"].at_ms == 5 and found["twin"].distance == pytest.approx(0.0, abs=1e-5)
    assert not {"file0000", "file0005", "file0006", "broken", "blank"} & set(found)
    moved = await store.nearest(files["file0003"][0], revision=REVISION, limit=2)
    assert {(one.asset_id, one.at_ms) for one in moved} == {("file0002", 7), ("file0003", 0)}


async def test_a_clear_and_another_model_leave_the_tables_in_step(store: VectorStore) -> None:
    files = await described(store, 8)
    await store.put("other", [(3, files["file0001"][0])], revision="another-model")
    await store.nearest(files["file0001"][0], revision=REVISION, limit=3)
    kept = await whole(store)

    assert await store.clear_revision("another-model") == 1
    await assert_in_step(store._database)
    await store.clear()
    await assert_in_step(store._database)

    assert kept._held is None
    assert await store.nearest(files["file0001"][0], revision=REVISION, limit=3) == []
    await whole(store)
    await store.put("fresh", [(4, files["file0001"][0])], revision=REVISION)
    found = await store.nearest(files["file0001"][0], revision=REVISION, limit=3)
    assert [(one.asset_id, one.at_ms) for one in found] == [("fresh", 4)]


async def test_a_viewer_is_ranked_among_the_frames_of_their_own_files(store: VectorStore) -> None:
    files = await described(store, 200)
    asked = files["file0000"][0]
    await store.nearest(asked, revision=REVISION, limit=1)
    kept = await whole(store)
    allowed = {f"file{n:04d}" for n in range(0, 200, 23)}
    asks: list[int | None] = []

    async def among(asset_ids: list[str] | None) -> set[str]:
        asks.append(None if asset_ids is None else len(asset_ids))
        return set(allowed) if asset_ids is None else allowed & set(asset_ids)

    found = await kept.nearest(store._database, asked, revision=REVISION, frames=6, among=among)
    everything = await kept.nearest(
        store._database, asked, revision=REVISION, frames=999, among=None
    )

    assert found is not None and everything is not None
    assert found == [one for one in everything if one[0] in allowed][:6]
    # Widened a few times, never once per frame.
    assert len(asks) <= 4


async def test_a_write_while_the_copy_is_read_is_applied_once_it_is_whole(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = await described(store, 6)
    kept = frames_kept_for(store._database)
    reached, gate = asyncio.Event(), asyncio.Event()
    reads = kept._batch

    async def read_then_wait(database: Database, revision: str, after: int, limit: int) -> Any:
        rows = await reads(database, revision, after, limit)
        if rows:
            reached.set()
            await gate.wait()
        return rows

    monkeypatch.setattr(kept, "_batch", read_then_wait)
    await store.nearest(files["file0000"][0], revision=REVISION, limit=3)
    await reached.wait()
    await store.forget("file0002")
    await store.put("during", [(8, files["file0001"][0])], revision=REVISION)
    gate.set()
    await whole(store)

    assert kept._held is not None
    found = {
        one.asset_id: one
        for one in await store.nearest(files["file0001"][0], revision=REVISION, limit=10)
    }
    assert "file0002" not in found and found["during"].at_ms == 8


async def test_a_file_described_by_another_model_leaves_this_models_frames(
    store: VectorStore,
) -> None:
    files = await described(store, 30)
    await store.nearest(files["file0000"][0], revision=REVISION, limit=1)
    await whole(store)
    other = unit(random.Random(11))

    await store.put("file0001", [(0, other)], revision="another-model")

    found = await store.nearest(other, revision=REVISION, limit=10)
    assert tied(found) == tied(await by_table(store, other, 10))
    assert len(await store.describes("file0001", revision=REVISION)) == len(other)


# --- the allowance, shared with the files' copy --------------------------------------------------


def test_the_frames_are_given_room_first_and_the_files_take_what_is_left() -> None:
    allowance = Allowance()
    allowance.budget = 1000
    counted = {"files": 3, "frames": 6}

    assert allowance.room("frames", counted, 100) == 1000
    assert allowance.room("files", counted, 100) == 400
    # Frames that do not fit leave the whole allowance to the files.
    assert allowance.room("files", {"files": 3, "frames": 11}, 100) == 1000


async def test_both_copies_share_one_allowance(store: VectorStore) -> None:
    files = await described(store, 6)
    frames = sum(len(one) for one in files.values())
    row = DIMENSION * 4 + machinery.ROW_EXTRA
    # Room for the frames and not for the files beside them.
    store.keep_within((frames * row + row) * machinery.MEMORY_SHARE)
    asked = files["file0003"][0]

    await store.nearest(asked, revision=REVISION, limit=3)
    await store.nearest_files(asked, revision=REVISION, limit=3)
    frames_copy = await whole(store)
    files_copy = kept_for(store._database)
    if files_copy._loading is not None:
        await files_copy._loading

    assert frames_copy._held is not None and frames_copy._held.size == frames
    assert files_copy._held is None
    assert [one for one, _ in await store.nearest_files(asked, revision=REVISION, limit=1)] == [
        "file0003"
    ]


async def test_a_frames_copy_over_its_allowance_leaves_the_table_answering(
    store: VectorStore,
) -> None:
    files = await described(store, 5)
    store.keep_within(64)

    first = await store.nearest(files["file0002"][0], revision=REVISION, limit=3)
    kept = await whole(store)
    again = await store.nearest(files["file0002"][0], revision=REVISION, limit=3)

    assert kept._held is None and kept._loading is None
    assert again == first


# --- an index made before the plain table ------------------------------------------------------


async def _made_before_the_plain_table(database: Database) -> None:
    async with database.write() as connection:
        await connection.execute("DROP TABLE semantic_frame_vectors")
        await connection.execute("DROP TABLE semantic_frame_vectors_owed")
        await connection.execute(
            "UPDATE schema_version SET version = 5 WHERE component = ?", (COMPONENT,)
        )
    await database.initialize_schema()


async def test_an_index_made_before_the_plain_table_is_copied_in_the_background(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_module, "FILL_BATCH", 4)
    files = await described(store, 12)
    database = store._database
    await _made_before_the_plain_table(database)

    assert await database.schema_version(COMPONENT) == VERSION
    assert await database.fetch_all(_PLAIN) == []
    # Written meanwhile: the new frame goes straight in, and a forgotten one is never copied back.
    await store.put("late", [(2, files["file0001"][0])], revision=REVISION)
    await store.forget("file0003")

    asked = files["file0005"][1]
    first = await store.nearest(asked, revision=REVISION, limit=8)
    kept = await whole(store)

    await assert_in_step(database)
    assert await database.fetch_all("SELECT * FROM semantic_frame_vectors_owed") == []
    assert kept._held is not None
    again = await store.nearest(asked, revision=REVISION, limit=8)
    assert [(one.asset_id, one.at_ms) for one in again] == [
        (one.asset_id, one.at_ms) for one in first
    ]


async def test_the_copy_reads_frame_by_frame_where_the_layout_is_not_known(
    store: VectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await described(store, 5)
    database = store._database
    await _made_before_the_plain_table(database)
    monkeypatch.setattr(store_module, "_MOMENTS_LAYOUT", "SELECT 0")

    assert await frame_vectors_filled(database)

    await assert_in_step(database)


async def test_an_empty_index_owes_nothing(store: VectorStore) -> None:
    database = store._database
    await _made_before_the_plain_table(database)

    assert await database.fetch_all("SELECT * FROM semantic_frame_vectors_owed") == []
    assert await frame_vectors_filled(database)


# --- the guard: a search from the copy costs the database the same at any size ------------------


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


async def _asked_at(size: int, tmp_path: Path, heard: list[StatementRun]) -> list[StatementRun]:
    database = Database(tmp_path / f"frames{size}.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        store = VectorStore(database)
        files = await described(store, size)
        await store.nearest(files["file0000"][0], revision=REVISION, limit=1)
        await whole(store)
        heard.clear()
        found = await store.nearest(files["file0001"][1], revision=REVISION, limit=10)
        assert (found[0].asset_id, found[0].at_ms) == ("file0001", 1000)
        return list(heard)
    finally:
        await database.close()


async def test_a_look_search_from_the_copy_reads_no_vector_and_does_not_grow_with_the_index(
    tmp_path: Path, hearing: list[StatementRun]
) -> None:
    small = await _asked_at(40, tmp_path, hearing)
    large = await _asked_at(400, tmp_path, hearing)

    assert not any(
        "semantic_frames" in run.sql or "semantic_frame_vectors" in run.sql for run in large
    )
    assert [run.name for run in small] == [run.name for run in large]
    assert sum(run.steps for run in large) == sum(run.steps for run in small)


def test_nothing_is_noted_while_no_frames_copy_is_held_or_read() -> None:
    kept = KeptFrames(Allowance())
    kept.forgotten("clip")
    kept.noted("clip", REVISION, [(1, 0, np.zeros(2, np.float32).tobytes())])

    assert not kept._pending


async def test_a_frames_copy_told_of_no_fill_is_never_read(store: VectorStore) -> None:
    """Without the store's fill to wait on, nothing says the plain table is whole."""
    await described(store, 3)
    kept = KeptFrames(Allowance())

    kept._load(store._database, REVISION)
    assert kept._loading is not None
    await kept._loading

    assert kept._held is None and kept._refused == (kept._generation, REVISION)


async def test_a_copy_dropped_while_a_viewers_files_are_gathered_answers_once_read_again(
    store: VectorStore,
) -> None:
    """A viewer who sees few files is ranked among them alone; a copy dropped while those are
    gathered answers nothing, and the next ask, once it is read again, answers whole."""
    files = await described(store, 50)
    asked = files["file0000"][0]
    await store.nearest(asked, revision=REVISION, limit=1)
    kept = await whole(store)
    allowed = {"file0000", "file0007"}
    dropping = [True]

    async def among(asset_ids: list[str] | None) -> set[str]:
        assert asset_ids is None
        if dropping.pop() if dropping else False:
            kept.reset()
        return allowed

    dropped = await kept.nearest(
        store._database, asked, revision=REVISION, frames=3, among=among, shown=2
    )

    assert dropped is None and kept._loading is not None
    await whole(store)
    found = await kept.nearest(
        store._database, asked, revision=REVISION, frames=3, among=among, shown=2
    )
    assert found is not None and {one for one, _, _ in found} == allowed
