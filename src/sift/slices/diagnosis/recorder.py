# SPDX-License-Identifier: AGPL-3.0-or-later
"""One recording at a time: Start opens the window, Stop (or five minutes) closes it.

Outside a recording nothing here runs: no listener on the log, no sampler, no tagging."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sift.kernel.ids import new_id
from sift.kernel.log import get_logger, hold_detailed, listen, set_write_sink, tag_requests
from sift.slices.diagnosis.capture import Listener, Reader, Window

log = get_logger(__name__)

#: A recording ends by itself after this long, and says so.
MOST_SECONDS = 300.0

#: How often what nothing logs continuously is read.
SAMPLE_SECONDS = 1.0

#: After a recording ends by itself, how long the browser that started it has to send its half.
GRACE_SECONDS = 30.0


class AlreadyRecording(Exception):
    """Another recording is running on this installation."""


class NotRecording(Exception):
    """No recording is running, or not the one named."""


@dataclass
class Running:
    id: str
    started_at: datetime
    window: Window
    listener: Listener
    ends_at: float
    sampler: asyncio.Task[None]
    ender: asyncio.Task[None] = field(init=False)
    closed: bool = False
    ended_by_itself: bool = False
    seconds: float = 0.0


#: Called with a finished recording's whole document; what it returns is the answer to Stop.
Finisher = Callable[[dict[str, Any]], Awaitable[Any]]


class Recorder:
    """The installation's one recording, and the switches it holds while it runs."""

    def __init__(self, *, most_seconds: float = MOST_SECONDS, grace: float = GRACE_SECONDS) -> None:
        self._most = most_seconds
        self._grace = grace
        self._running: Running | None = None

    @property
    def running(self) -> Running | None:
        return self._running

    @property
    def most_seconds(self) -> float:
        return self._most

    def start(
        self, reader: Reader, finish: Finisher, routes: frozenset[str] = frozenset()
    ) -> Running:
        if self._running is not None:
            raise AlreadyRecording
        window = Window(routes=routes)
        listener = Listener(window)
        running = Running(
            id=new_id(),
            started_at=datetime.now(UTC),
            window=window,
            listener=listener,
            ends_at=time.monotonic() + self._most,
            sampler=asyncio.get_running_loop().create_task(
                _sample(window, reader), name="diagnosis.sampler"
            ),
        )
        self._running = running
        listen(listener, True)
        hold_detailed(True)
        tag_requests(True)
        set_write_sink(window.wrote)
        log.info("diagnosis.started", recording=running.id)
        running.ender = asyncio.get_running_loop().create_task(
            self._end_by_itself(running, finish), name="diagnosis.ender"
        )
        return running

    def _close(self, running: Running) -> None:
        """The server's half ends: every switch put back as it was."""
        if running.closed:
            return
        running.closed = True
        running.seconds = round(running.window.at_ms() / 1000, 1)
        listen(running.listener, False)
        set_write_sink(None)
        tag_requests(False)
        hold_detailed(False)
        running.sampler.cancel()
        log.info("diagnosis.window_closed", recording=running.id, seconds=running.seconds)

    async def _end_by_itself(self, running: Running, finish: Finisher) -> None:
        await asyncio.sleep(max(0.0, running.ends_at - time.monotonic()))
        running.ended_by_itself = True
        self._close(running)
        # The browser that pressed Start stops at the same moment and sends its half.
        await asyncio.sleep(self._grace)
        # Still the one running: Stop and shutdown both cancel this task when they take it.
        self._running = None
        await finish(document(running, None))

    async def stop(
        self, recording_id: str, browser: dict[str, Any] | None, finish: Finisher
    ) -> Any:
        running = self._running
        if running is None or running.id != recording_id:
            raise NotRecording
        self._running = None
        self._close(running)
        running.ender.cancel()
        return await finish(document(running, browser))

    async def abandon(self) -> None:
        """At shutdown: the switches put back, nothing kept."""
        running, self._running = self._running, None
        if running is None:
            return
        self._close(running)
        for task in (running.sampler, running.ender):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def document(running: Running, browser: dict[str, Any] | None) -> dict[str, Any]:
    """The whole recording, as kept: ids, route templates, statement names and figures only."""
    return {
        "id": running.id,
        "started_at": running.started_at.isoformat(),
        "seconds": running.seconds,
        "ended_by_itself": running.ended_by_itself,
        "server": running.window.as_dict(),
        "browser": browser,
    }


async def _sample(window: Window, reader: Reader) -> None:
    while True:
        await asyncio.sleep(SAMPLE_SECONDS)
        try:
            window.sampled(reader())
        except Exception:
            window.dropped += 1


RECORDER = Recorder()
