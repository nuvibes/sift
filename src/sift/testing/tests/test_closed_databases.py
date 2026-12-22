# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test's application is let go once its database is closed, whatever Smart Search kept of it."""

from __future__ import annotations

import gc
import weakref
from pathlib import Path

from sift.kernel.db import Database
from sift.slices.semantic import kept_files
from sift.slices.semantic.store import VectorStore
from sift.testing.fixtures import let_closed_databases_go


async def test_a_closed_database_is_not_held_and_an_open_one_keeps_its_copies(
    tmp_path: Path, temp_db: Database
) -> None:
    VectorStore(temp_db)
    copies = kept_files.frames_kept_for(temp_db)
    closed = Database(tmp_path / "closed.sqlite3")
    await closed.connect()
    VectorStore(closed)
    await closed.close()
    gone = weakref.ref(closed)
    del closed

    let_closed_databases_go()
    gc.collect()
    assert gone() is None
    assert kept_files.frames_kept_for(temp_db) is copies
