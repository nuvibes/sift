# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asking which storage a folder is on has a deadline too: a drive that never says is held."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes, storage_memory
from sift.kernel.content.mounts import Storage
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.anyio

DISK = Storage(key="C:\\", remote=False)
ASKED = Path("//nas/photos/day/one.png")


class _Silent(threading.Event):
    """Set when the share answers; `questions` are the folders asked about meanwhile."""

    def __init__(self) -> None:
        super().__init__()
        self.questions: list[str] = []


@pytest.fixture
def silent(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Silent]:
    """A share that says nothing about itself until the event is set."""
    answers = _Silent()
    learned: set[str] = set()

    async def learn(folder: str) -> None:
        if "nas" in folder:
            answers.questions.append(folder)
            await asyncio.to_thread(answers.wait, EVENTUALLY_SECONDS)
        learned.add(folder)

    monkeypatch.setattr(storage_memory, "learn", learn)
    monkeypatch.setattr(storage_memory, "known", lambda folder: folder in learned)
    monkeypatch.setattr(lanes, "storage_for", lambda path: DISK)
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", 0.3)
    lanes.install(lanes.StorageLanes(network_reads_at_once=2))
    yield answers
    answers.set()
    lanes.install(None)


async def _until(done: object) -> None:
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while not done():  # type: ignore[operator]
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)


async def test_a_share_that_never_says_what_it_is_holds_its_reads_until_it_does(
    silent: _Silent,
) -> None:
    rooms: list[str] = []
    stop_hearing = lanes.on_room(rooms.append)
    asked: list[str] = []
    assert not lanes.stopped_answering(ASKED.parent)

    with pytest.raises(lanes.StoppedAnswering) as gave_up:
        async with lanes.reading(ASKED):
            asked.append("first")
    held = gave_up.value.storage
    assert held in lanes.full_storages(), "work that reads it is passed over"
    assert held.removeprefix("asked:") in lanes.full_storages(), "and what was queued before"
    assert lanes.stopped_answering(ASKED.parent)

    # Another folder of the same share: refused before a second question goes out.
    with pytest.raises(lanes.StoppedAnswering):
        await lanes.read(Path("//nas/photos/night/two.png"), lambda: asked.append("second"))
    assert asked == []
    assert silent.questions == [str(ASKED.parent)]

    assert await lanes.read(Path("C:/disk/day/one.png"), lambda: "read") == "read"

    silent.set()
    await _until(lambda: not lanes.stuck())
    assert set(rooms) == {held}, "the work held for it is told it answers again"
    stop_hearing()
    assert await lanes.read(ASKED, lambda: "read") == "read"


async def test_a_stream_from_a_share_that_never_says_is_not_kept_waiting(
    silent: _Silent,
) -> None:
    async with lanes.watching(ASKED):
        pass
    assert lanes.stopped_answering(ASKED.parent)
    # A second stream asks nothing more of it: one question out, not one per viewer.
    async with lanes.watching(ASKED):
        pass
    assert silent.questions == [str(ASKED.parent)]
    silent.set()
    await _until(lambda: not lanes.stuck())


async def test_a_silent_share_never_seen_holds_only_its_asker_while_another_is_stuck(
    silent: _Silent, monkeypatch: pytest.MonkeyPatch
) -> None:
    def storage_for(path: Path) -> Storage:
        assert storage_memory.known(str(path.parent)), "asked of the system on the loop"
        return Storage(key=path.parts[0], remote=True)

    monkeypatch.setattr(lanes, "storage_for", storage_for)
    monkeypatch.setitem(lanes._STUCK, "another", 1)

    with pytest.raises(lanes.StoppedAnswering):
        await lanes.ask(ASKED, lambda: pytest.fail("asked before its storage was known"))
    assert lanes.stopped_answering(ASKED.parent)
    assert await lanes.ask(Path("//other/photos/one.png"), lambda: "answers") == "answers"
    monkeypatch.setattr(storage_memory, "known", lambda folder: True)
    with pytest.raises(lanes.StoppedAnswering):
        await lanes.ask(ASKED, lambda: pytest.fail("a folder known before is asked meanwhile"))
    silent.set()
    await _until(lambda: not lanes.stopped_answering(ASKED.parent))
