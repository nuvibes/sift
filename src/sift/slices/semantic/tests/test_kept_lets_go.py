# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copies kept of a database go when the database does: nothing they hold leads back to it."""

from __future__ import annotations

import gc
import weakref
from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.slices.semantic import kept_files, kept_prints
from sift.slices.semantic.kept import Allowance
from sift.slices.semantic.store import DIMENSION, VectorStore

pytestmark = pytest.mark.integration

REVISION = "siglip2-test"


async def test_a_database_dropped_after_a_store_was_made_on_it_leaves_no_copies(
    tmp_path: Path,
) -> None:
    gc.collect()
    before = len(kept_files._KEPT)
    database = Database(tmp_path / "dropped.sqlite3")
    store = VectorStore(database)
    assert len(kept_files._KEPT) == before + 1
    gone = weakref.ref(database)

    del store, database
    gc.collect()

    assert gone() is None
    assert len(kept_files._KEPT) == before


async def test_a_closed_database_whose_copies_were_read_leaves_none(tmp_path: Path) -> None:
    gc.collect()
    before = len(kept_files._KEPT)
    database = Database(tmp_path / "read.sqlite3")
    await database.connect()
    await database.initialize_schema()
    store = VectorStore(database)
    vector = [1.0] + [0.0] * (DIMENSION - 1)
    await store.put("clip", [(0, vector)], revision=REVISION)
    await store.start_copies(REVISION)
    await kept_files.kept_for(database).read_through()
    await kept_files.frames_kept_for(database).read_through()
    assert kept_files.frames_kept_for(database)._held is not None
    await database.close()
    gone = weakref.ref(database)

    del store, database
    gc.collect()

    assert gone() is None
    assert len(kept_files._KEPT) == before


async def test_a_read_stopped_before_its_first_step_leaves_nothing_behind(tmp_path: Path) -> None:
    database = Database(tmp_path / "stopped.sqlite3")
    await database.connect()
    await database.initialize_schema()
    files = kept_files.kept_for(database)
    prints = kept_prints.KeptPrints(Allowance())
    files.start(database, REVISION)
    prints.start(database)
    assert files._loading is not None and prints._loading is not None

    await database.close()

    assert files._loading is None
    assert prints._loading is None
