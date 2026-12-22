# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copy a file's Similar compares is read behind the start, so the first ask finds it held,
and a stop during its build ends it within the time an exit gives leftover threads."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.wiring import DATABASE, part_of_app
from sift.main import LEFTOVER_THREADS_SECONDS
from sift.slices.semantic import kept_prints
from sift.slices.semantic.kept import Allowance
from sift.slices.semantic.kept_files import prints_kept_for
from sift.testing.authz import booted
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.integration

_ADD = (
    "INSERT INTO assets (id, identity, identity_version, media_type, added_at, phash)"
    " VALUES (?, ?, 1, 'image', 0, ?)"
)


async def _add(database: Database, count: int) -> list[str]:
    ids = [new_id() for _ in range(count)]
    async with database.write() as connection:
        await connection.executemany(
            _ADD, [(one, f"digest-{one}", f"{index:016x}") for index, one in enumerate(ids)]
        )
    return ids


def test_the_first_similar_after_the_start_finds_the_copy_held(tmp_path: Path) -> None:
    with booted(tmp_path) as client:
        database = part_of_app(client.app, DATABASE)  # type: ignore[arg-type]
        kept = prints_kept_for(database)
        deadline = time.monotonic() + 30
        # The read holds the copy a moment before it ends, so both are waited for.
        while (kept._held is None or kept._loading is not None) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert kept._held is not None, "the copy was not read behind the start"
        assert kept._loading is None, "the read behind the start did not end"
        (one,) = client.portal.call(_add, database, 1)  # type: ignore[union-attr]

        found = client.portal.call(kept.near, database, one)  # type: ignore[union-attr]

        assert found is not None
        assert kept._loading is None


async def test_a_stop_during_the_build_ends_it_within_the_exits_allowance(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    await _add(temp_db, 400)
    building = threading.Event()
    ended: list[float] = []
    over = asyncio.Event()
    loop = asyncio.get_running_loop()
    real_put = kept_prints.Held.put
    real_built = kept_prints._built

    def slow_put(held: kept_prints.Held, slot: int, name: str, value: str | None) -> None:
        building.set()
        time.sleep(0.01)
        real_put(held, slot, name, value)

    def timed_built(*args: Any) -> kept_prints.Held:
        try:
            return real_built(*args)
        finally:
            ended.append(time.monotonic())
            loop.call_soon_threadsafe(over.set)

    monkeypatch.setattr(kept_prints.Held, "put", slow_put)
    monkeypatch.setattr(kept_prints, "_built", timed_built)
    monkeypatch.setattr(kept_prints, "BUILD_LOOKS_EVERY", 1)
    kept = kept_prints.KeptPrints(Allowance())
    kept.start(temp_db)
    await asyncio.to_thread(building.wait, EVENTUALLY_SECONDS)

    stopped = time.monotonic()
    await temp_db.close()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(over.wait(), LEFTOVER_THREADS_SECONDS)

    assert ended, "the build was still running when the exit would have cut it short"
    assert ended[0] - stopped < LEFTOVER_THREADS_SECONDS
    assert kept._held is None
    assert kept._loading is None
