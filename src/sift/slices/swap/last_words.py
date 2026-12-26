# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the two sides still say once a swap is over, before the connection goes.

A side that receives adds what it holds whole after an End, so the count its last ping carried is
not what it kept. It says so once it has added them: `last`, with the files it received whole and
how many it added. The side that sends waits for it before it writes its receipt.

`bye` says a side waits for nothing more. A side that said `done` keeps its tunnel until the other
side's `bye`, joining again if the connection drops first, so a finished swap never looks lost on
the other screen. Each side always says its own, as a quick swap can end before a ping has told it
that the other knows these words, and an older Sift passes it over. Only a side whose ping carried
`last` is waited for.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from sift.kernel.log import get_logger
from sift.slices.swap.handshake import (
    DISK_FULL,
    ENDED_BY_THEM,
    ENDED_BY_YOU,
    REASON_DONE,
)

if TYPE_CHECKING:
    from sift.slices.swap.live import _Live

log = get_logger(__name__)

#: The ends said to the other side, or by it, on a connection that still works.
PARTING_REASONS = (ENDED_BY_YOU, ENDED_BY_THEM, DISK_FULL)

#: The longest wait for the other side's last word: past what it gives itself to add the files
#: (`receiving.LAND_AFTER_END_SECONDS`).
LAST_WORD_SECONDS = 16 * 60.0

#: The longest a side that said `done` waits for the other's `bye`: every dial of a guest cut off.
DONE_HEARD_SECONDS = 120.0

#: How long a side with nothing left to learn waits, so its own last words leave the tunnel.
BYE_SECONDS = 2.0


class LastWords:
    """One session's words after the end: what it has said and heard of them."""

    def __init__(self, live: _Live) -> None:
        self.live = live
        #: The other side's pings say it knows `last` and `bye`.
        self.known = False
        self.last_in = asyncio.Event()
        self.bye_in = asyncio.Event()
        #: The task reading the control connection.
        self.listener: asyncio.Task[Any] | None = None
        #: Everything is done here: whatever ends the session now, it ends as done.
        self.finishing = False
        #: The connections are gone, so the tunnel may go too.
        self.over = asyncio.Event()
        self._ending: asyncio.Task[None] | None = None

    def hear(self, frame: Mapping[str, Any]) -> bool:
        """Whether the frame was one of these words."""
        if "last" in frame:
            said, sending = frame["last"], self.live.sending_half()
            if isinstance(said, dict) and sending is not None:
                self.live.heard_added(said.get("added"))
                sending.received_whole(said.get("files"))
            self.last_in.set()
            return True
        if frame.get("bye") == 1:
            self.bye_in.set()
            return True
        return False

    def can_part(self) -> bool:
        """Whether files were agreed on and the other side is there to say what became of them."""
        live = self.live
        receiving, sending = live.receiving_half(), live.sending_half()
        return (
            self.known
            and live.control is not None
            and live.cut_at is None
            and self.listener is not None
            and not self.listener.done()
            and not self.called_off()
            and (
                (receiving is not None and receiving.diff is not None)
                or (sending is not None and sending.answered)
            )
        )

    def called_off(self) -> bool:
        """Sift stopping, or the session's task cancelled: nothing more is waited for."""
        asked = getattr(self.live.context, "called_off", None)
        return bool(asked()) if callable(asked) else False

    def ended_by_them(self, reason: str) -> None:
        """The other side's end, beside the reading: its last words come on the same connection."""
        self._ending = asyncio.ensure_future(self.live.end(reason, tell=False))

    async def finish(self) -> None:
        """Everything both sides wanted has landed: end once the other side has heard so."""
        live = self.live
        self.finishing = True
        try:
            await self._send_word({"bye": 1})
            if self.known:
                most = BYE_SECONDS if live.receiving_half() is None else DONE_HEARD_SECONDS
                await self._until(self.bye_in, most)
        except asyncio.CancelledError:
            await asyncio.shield(live.end(REASON_DONE))
            raise
        await live.end(REASON_DONE)

    async def part(self) -> None:
        """After an End, with what was received added: say what became of the other side's files,
        and hear what became of this side's."""
        receiving, sending = self.live.receiving_half(), self.live.sending_half()
        if receiving is not None and receiving.diff is not None:
            files = sorted(receiving.verified)
            await self._send_word({"last": {"added": len(receiving.done_files), "files": files}})
        if sending is not None and sending.answered:
            await self._until(self.last_in, LAST_WORD_SECONDS)
            log.info("swap.last_word", swap=self.live.short_id, heard=self.last_in.is_set())
        await self._send_word({"bye": 1})
        await self._until(self.bye_in, BYE_SECONDS)

    async def _send_word(self, word: Mapping[str, Any]) -> None:
        control = self.live.control
        if control is not None:
            # A lost connection, a TLS error and a send that takes too long are all an OSError.
            with contextlib.suppress(OSError):
                await asyncio.wait_for(control.send(word), self.live.owner.watchdog_seconds)

    async def _until(self, word: asyncio.Event, most: float) -> None:
        """Wait for a word, `most` seconds at the longest. Before the end a dropped connection is
        joined again; after it, a closed or silent one has nothing more to say."""
        live = self.live
        clock = asyncio.get_running_loop().time
        deadline = clock() + most
        ended = live.ended.is_set()
        while not word.is_set() and clock() < deadline and not self.called_off():
            if not ended and live.ended.is_set():
                return
            if ended and (
                self.bye_in.is_set()
                or self.listener is None
                or self.listener.done()
                or live.watchdog.silent()
            ):
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(word.wait(), min(0.25, max(0.0, deadline - clock())))
