# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sent and added, said between the two sides while a swap runs.

A file is sent once the other side has checked it whole, and added once it is in that library;
the side that sends calls the swap finished only when every file is added. The side that receives
says how many it has added in each ping (`busy` or `ping`, with `added`), and again in its `done`.
An older Sift says neither: its pings carry no count and its `done` says `received`, which is read
as the same number. A count this side cannot read is passed over, never an end.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:

    class _Side(Protocol):
        reason: str | None
        finished: asyncio.Event

        def landing_now(self) -> bool: ...
        def receiving_half(self) -> Any: ...
        def sending_half(self) -> Any: ...


class AddedFacts:
    """What a session says and hears about files added (mixed into `live._Live`)."""

    @property
    def ending(self: _Side) -> bool:
        """Whether the session has been ended and is still adding what it received whole."""
        return self.reason is not None and not self.finished.is_set()

    def ping_frame(self: _Side) -> dict[str, int]:
        """A ping, `busy` while this side lands what it received, with how many of the files it
        took are added so far. A file let go because Hidden holds it counts as added: the other
        side is told nothing about Hidden. `last`: this Sift says a last word (`last_words`)."""
        frame = {"busy" if self.landing_now() else "ping": 1, "last": 1}
        receiving = self.receiving_half()
        if receiving is not None and receiving.diff is not None:
            frame["added"] = len(receiving.done_files)
        return frame

    def heard_added(self: _Side, said: object) -> None:
        """The other side's count of this side's files it has added, kept where it is a count
        within what it wanted."""
        sending = self.sending_half()
        if (
            sending is None
            or not isinstance(said, int)
            or isinstance(said, bool)
            or not 0 <= said <= len(sending.wanted)
        ):
            return
        sending.peer_added = max(sending.peer_added or 0, said)
