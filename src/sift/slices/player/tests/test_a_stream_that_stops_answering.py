# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stream whose storage stops answering ends where it stopped rather than hanging the request,
and its file is closed off the loop once the read still out returns."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes
from sift.kernel.content.opened import OpenedFile, open_path
from sift.kernel.tests.silent_disk import Patience, Released
from sift.slices.player import service, tuning
from sift.testing.eventually import EVENTUALLY_SECONDS


class _Blocks(OpenedFile):
    """A file whose second read blocks until released."""

    def __init__(self, path: Path, released: Released) -> None:
        super().__init__(path, os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0)))
        self.released = released
        self.reads = 0
        self.closed = threading.Event()
        self.closed_on: threading.Thread | None = None

    def read(self, offset: int, wanted: int) -> bytes:
        self.reads += 1
        self.reading = True
        if self.reads > 1:
            self.released.wait(EVENTUALLY_SECONDS)
        self.reading = False
        # The next read hangs; this one had the product's own wait.
        self.released.patience.short()
        return b"x" * wanted

    def close(self) -> None:
        super().close()
        self.closed_on = threading.current_thread()
        self.closed.set()


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch) -> Iterator[Released]:
    event = Released(Patience(monkeypatch))
    yield event
    event.set()


async def test_a_stream_that_stops_answering_ends_and_closes_its_file_once_the_read_returns(
    released: Released, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    handle = _Blocks(clip, released)
    monkeypatch.setattr(service, "open_path", lambda path: handle)
    size = 4 * tuning.STREAM_CHUNK_BYTES
    span = service.ByteRange(start=0, end=size - 1, size=size)

    sent = [chunk async for chunk in service.read_range(clip, span)]

    assert len(sent) == 1, "the response ends where the storage stopped answering"
    released.set()
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while not handle.closed.is_set() or lanes.stuck():
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)
    assert handle.closed_on is not threading.current_thread(), "a close would wait on the loop"


async def test_a_stream_whose_file_does_not_open_sends_nothing(
    released: Released, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")

    def hangs(path: Path) -> OpenedFile:
        released.wait(EVENTUALLY_SECONDS)
        return open_path(path)

    monkeypatch.setattr(service, "open_path", hangs)
    released.patience.short()
    span = service.ByteRange(start=0, end=9, size=10)

    assert [chunk async for chunk in service.read_range(clip, span)] == []
    released.set()
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while lanes.stuck():
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)
