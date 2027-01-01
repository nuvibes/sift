# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import AsyncIterator, Iterator

from sift.testing.eventually import EVENTUALLY_SECONDS, until

_ONE_TOO_MANY_SECONDS = 0.02


class Together:
    def __init__(self, wanted: int) -> None:
        self.wanted = wanted
        self.now = 0
        self.most = 0
        self._lock = threading.Lock()
        self._met = threading.Event()

    def _in(self) -> None:
        with self._lock:
            self.now += 1
            self.most = max(self.most, self.now)
            if self.most >= self.wanted:
                self._met.set()

    def _out(self) -> None:
        with self._lock:
            self.now -= 1

    def _short(self) -> str:
        return f"{self.wanted} in together (the most was {self.most})"

    @contextlib.contextmanager
    def on_a_thread(self) -> Iterator[None]:
        self._in()
        try:
            assert self._met.wait(EVENTUALLY_SECONDS), f"never happened: {self._short()}"
            time.sleep(_ONE_TOO_MANY_SECONDS)
            yield
        finally:
            self._out()

    @contextlib.asynccontextmanager
    async def on_the_loop(self) -> AsyncIterator[None]:
        self._in()
        try:
            await until(self._met.is_set, self._short())
            await asyncio.sleep(_ONE_TOO_MANY_SECONDS)
            yield
        finally:
            self._out()
