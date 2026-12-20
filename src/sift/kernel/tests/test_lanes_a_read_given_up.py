# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read given up on: its storage refuses new reads at once and keeps the place taken until the
blocked thread returns; every other storage reads on."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes, storage_memory
from sift.kernel.content.mounts import Storage

NAS = Storage(key="\\\\nas\\photos\\", remote=True)
DISK = Storage(key="C:\\", remote=False)


@pytest.fixture(autouse=True)
def _known(monkeypatch: pytest.MonkeyPatch) -> Iterator[lanes.StorageLanes]:
    async def learn(folder: str) -> None:
        return None

    monkeypatch.setattr(lanes, "storage_for", lambda path: NAS if "nas" in path.parts else DISK)
    monkeypatch.setattr(storage_memory, "learn", learn)
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", 0.2)
    installed = lanes.StorageLanes(network_reads_at_once=2)
    lanes.install(installed)
    yield installed
    lanes.install(None)


async def test_a_read_given_up_holds_its_storage_until_it_returns(
    _known: lanes.StorageLanes,
) -> None:
    released = threading.Event()
    hung = Path("/nas/day/one.png")
    try:
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.read(hung, lambda: released.wait(5.0))
        lane = _known.lane_for(hung)
        assert lane.active == 1, "the blocked thread keeps its place"

        began = time.monotonic()
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.read(Path("/nas/day/two.png"), lambda: "read")
        assert time.monotonic() - began < 0.1, "refused at once, not after another wait"

        assert await lanes.read(Path("/disk/day/one.png"), lambda: "read") == "read"
    finally:
        released.set()

    for _ in range(100):
        if lane.active == 0:
            break
        await asyncio.sleep(0.01)
    assert lane.active == 0
    assert await lanes.read(Path("/nas/day/two.png"), lambda: "read") == "read"
