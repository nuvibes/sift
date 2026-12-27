# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copies kept of a database go when the database does: nothing they hold leads back to it."""

from __future__ import annotations

import asyncio
import gc
import sys
import weakref
from pathlib import Path

import pytest

from sift.kernel.access import visibility_by_media, visibility_refill
from sift.kernel.db import Database
from sift.slices.semantic import kept_files, kept_prints
from sift.slices.semantic.kept import Allowance
from sift.slices.semantic.store import DIMENSION, VectorStore

pytestmark = pytest.mark.integration

REVISION = "siglip2-test"


def _holders(thing: object, deep: int = 3, seen: set[int] | None = None) -> list[str]:
    """What still refers to `thing`, and what refers to that, for a failure to name."""
    seen = set() if seen is None else seen
    referrers = gc.get_referrers(thing)
    seen |= {id(referrers), id(sys._getframe())}
    found = []
    for holder in referrers:
        # This search's own lists and frames, and the test that is asking, hold it too.
        if id(holder) in seen or type(holder).__name__ in ("frame", "list_iterator"):
            continue
        seen.add(id(holder))
        found.append(f"{'  ' * (3 - deep)}{type(holder).__name__}: {repr(holder)[:160]}")
        if deep > 1:
            found += _holders(holder, deep - 1, seen)
    return found


def _still_held(database: Database) -> str:
    tasks = [repr(one)[:200] for one in asyncio.all_tasks() if one is not asyncio.current_task()]
    return "\n".join(["held by:", *_holders(database)[:40], "tasks not ended:", *tasks])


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

    held = gone()
    assert held is None, _still_held(held)
    assert len(kept_files._KEPT) == before


async def test_a_closed_database_goes_while_its_write_connection_is_still_held(
    tmp_path: Path,
) -> None:
    """A connection's thread holds the connection a moment past its close, on a busy machine a long
    one: held here by name, so the order never rests on which thread runs first."""
    database = Database(tmp_path / "writer.sqlite3")
    await database.connect()
    await database.initialize_schema()
    await database.after_boot_settled()
    writer = database._require_writer()
    assert visibility_refill.database_of(writer) is database
    await database.close()
    gone = weakref.ref(database)

    del database
    gc.collect()

    held = gone()
    assert held is None, _still_held(held)
    assert visibility_refill.database_of(writer) is None


async def test_a_wake_that_comes_after_the_close_does_nothing(tmp_path: Path) -> None:
    """A write's last step may ask for the pages or the fills after its database has gone: it finds
    none and asks the closed connection nothing, so no error is logged for it."""
    database = Database(tmp_path / "late.sqlite3")
    await database.connect()
    await database.initialize_schema()
    await database.after_boot_settled()
    writer = database._require_writer()
    await database.close()
    del database
    gc.collect()

    await visibility_refill.wake(writer)
    await visibility_by_media.wake_columns(writer)


async def test_a_read_stopped_before_its_first_step_leaves_nothing_behind(tmp_path: Path) -> None:
    database = Database(tmp_path / "stopped.sqlite3")
    await database.connect()
    await database.initialize_schema()
    files = kept_files.kept_for(database)
    prints = kept_prints.KeptPrints(Allowance())
    files.start(database, REVISION)
    prints.start(database)
    assert None not in (files._loading, prints._loading)

    await database.close()

    assert (files._loading, prints._loading) == (None, None)
