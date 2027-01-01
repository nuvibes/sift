# SPDX-License-Identifier: AGPL-3.0-or-later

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
    @property
    def ending(self: _Side) -> bool:
        return self.reason is not None and not self.finished.is_set()

    def ping_frame(self: _Side) -> dict[str, int]:
        frame = {"busy" if self.landing_now() else "ping": 1, "last": 1}
        receiving = self.receiving_half()
        if receiving is not None and receiving.diff is not None:
            frame["added"] = len(receiving.done_files)
        return frame

    def heard_added(self: _Side, said: object) -> None:
        sending = self.sending_half()
        if (
            sending is None
            or not isinstance(said, int)
            or isinstance(said, bool)
            or not 0 <= said <= len(sending.wanted)
        ):
            return
        sending.peer_added = max(sending.peer_added or 0, said)
