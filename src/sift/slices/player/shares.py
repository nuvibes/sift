# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each User's share of the conversions somebody is waiting on.

Conversions are built a few at a time, in the order they were asked for. A User asking for many
at once would otherwise fill that order and everybody else would wait behind all of them, so a
User holds only as many places as are built together, and the rest of theirs wait here.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass


@dataclass(slots=True)
class _Held:
    gate: asyncio.Semaphore
    wanting: int = 0


class Shares:
    """So many conversions a User may have asked for at once; their next waits for one to end."""

    def __init__(self, at_once: Callable[[], int]) -> None:
        self._at_once = at_once
        self._by_user: dict[str, _Held] = {}

    @asynccontextmanager
    async def turn(self, who: str) -> AsyncIterator[None]:
        """Hold one of this User's places for as long as the block runs, in the order asked."""
        held = self._by_user.get(who)
        if held is None:
            held = self._by_user[who] = _Held(asyncio.Semaphore(max(1, self._at_once())))
        held.wanting += 1
        try:
            async with held.gate:
                yield
        finally:
            held.wanting -= 1
            if not held.wanting:
                del self._by_user[who]
