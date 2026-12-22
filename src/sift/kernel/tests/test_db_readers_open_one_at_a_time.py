# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read connections past the first few open on need, one at a time, and a borrower that waited
for its turn takes a connection given back meanwhile rather than open another."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import aiosqlite  # nosemgrep: sift-no-database-driver-outside-kernel
import pytest

from sift.kernel.db import DEFAULT_READERS, Database
from sift.testing.eventually import EVENTUALLY_SECONDS


class _CountedOpens:
    """Wraps `Database._open`: how many opens ran together at most, and how many there were."""

    def __init__(self, database: Database) -> None:
        self._open = database._open
        self.running = 0
        self.most = 0
        self.count = 0
        self.gate = asyncio.Event()
        self.gate.set()

    async def __call__(self) -> aiosqlite.Connection:
        self.running += 1
        self.most = max(self.most, self.running)
        self.count += 1
        try:
            await self.gate.wait()
            await asyncio.sleep(0.01)
            return await self._open()
        finally:
            self.running -= 1


@pytest.mark.integration
async def test_many_borrowers_together_open_new_readers_one_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "turns.sqlite3", readers=DEFAULT_READERS + 8)
    await database.connect()
    try:
        opens = _CountedOpens(database)
        monkeypatch.setattr(database, "_open", opens)
        async with contextlib.AsyncExitStack() as held:
            take = [held.enter_async_context(database.read()) for _ in range(database.readers)]
            borrowed = await asyncio.wait_for(asyncio.gather(*take), timeout=EVENTUALLY_SECONDS)
            assert len({id(one) for one in borrowed}) == database.readers
        assert opens.count == 8
        assert opens.most == 1, "new read connections must open one at a time"
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_borrower_waiting_its_turn_takes_a_connection_given_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "back.sqlite3", readers=DEFAULT_READERS + 4)
    await database.connect()
    try:
        opens = _CountedOpens(database)
        monkeypatch.setattr(database, "_open", opens)
        async with contextlib.AsyncExitStack() as later:
            async with contextlib.AsyncExitStack() as booted:
                for _ in range(DEFAULT_READERS):
                    await booted.enter_async_context(database.read())
                opens.gate.clear()
                first = asyncio.create_task(later.enter_async_context(database.read()))
                await asyncio.sleep(0)
                waiting = asyncio.create_task(later.enter_async_context(database.read()))
                await asyncio.sleep(0)
                assert opens.running == 1
            # Every connection the boot opened is given back while the second borrower waits.
            opens.gate.set()
            await asyncio.wait_for(asyncio.gather(first, waiting), timeout=EVENTUALLY_SECONDS)
        assert opens.count == 1, "the waiting borrower took a pooled connection, not a new one"
    finally:
        await database.close()
