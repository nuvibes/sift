# SPDX-License-Identifier: AGPL-3.0-or-later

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
    def __init__(self, at_once: Callable[[], int]) -> None:
        self._at_once = at_once
        self._by_user: dict[str, _Held] = {}

    @asynccontextmanager
    async def turn(self, who: str) -> AsyncIterator[None]:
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
