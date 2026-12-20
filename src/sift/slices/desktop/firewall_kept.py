# SPDX-License-Identifier: AGPL-3.0-or-later
"""The firewall's last answer, so a screen never waits on the app starting PowerShell to read it.

The app's read takes over a second each time. A read answers what is kept and, once that is a
minute old, asks the app again behind its answer; only the first read of a launch waits.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from sift.kernel.log import get_logger
from sift.slices.desktop.models import FirewallView

log = get_logger(__name__)

#: How old the kept answer may get before a read asks the app again, behind the answer it gives.
FRESH_SECONDS = 60.0

Ask = Callable[[], Awaitable[FirewallView]]


class KeptFirewall:
    """One app's last firewall answer and when it was given."""

    def __init__(self) -> None:
        self._answer: FirewallView | None = None
        self._at = 0.0
        self._first = asyncio.Lock()
        self._behind: asyncio.Task[None] | None = None

    async def read(self, ask: Ask) -> FirewallView:
        """The kept answer, asked again behind it once it is `FRESH_SECONDS` old."""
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
            # The last answer stands; the next read asks again.
            log.info("desktop.firewall_reread_failed", reason=type(error).__name__)

    def keep(self, answer: FirewallView) -> FirewallView:
        """Keep what the app answered, a read or the state after opening the port."""
        self._answer, self._at = answer, time.monotonic()
        return answer


#: By the app's address: a new launch of the app is another app.
_KEPT: dict[str, KeptFirewall] = {}


def kept_for(address: str | None) -> KeptFirewall:
    """The kept answer of the app at `address`."""
    return _KEPT.setdefault(str(address), KeptFirewall())
