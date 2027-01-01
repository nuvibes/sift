# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from sift.kernel.log import get_logger
from sift.slices.desktop.models import FirewallView

log = get_logger(__name__)

FRESH_SECONDS = 60.0

Ask = Callable[[], Awaitable[FirewallView]]


class KeptFirewall:
    def __init__(self) -> None:
        self._answer: FirewallView | None = None
        self._at = 0.0
        self._first = asyncio.Lock()
        self._behind: asyncio.Task[None] | None = None

    async def read(self, ask: Ask) -> FirewallView:
        answer = self._answer
        if answer is None:
            async with self._first:
                answer = self._answer
                if answer is None:
                    answer = self.keep(await ask())
        elif time.monotonic() - self._at >= FRESH_SECONDS and (
            self._behind is None or self._behind.done()
        ):
            self._behind = asyncio.create_task(self._ask_behind(ask))
        return answer

    async def _ask_behind(self, ask: Ask) -> None:
        try:
            self.keep(await ask())
        except Exception as error:
            log.info("desktop.firewall_reread_failed", reason=type(error).__name__)

    def keep(self, answer: FirewallView) -> FirewallView:
        self._answer, self._at = answer, time.monotonic()
        return answer


_KEPT: dict[str, KeptFirewall] = {}


def kept_for(address: str | None) -> KeptFirewall:
    return _KEPT.setdefault(str(address), KeptFirewall())
