# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Callable

MAX_OPEN_SESSIONS = 256


class VaultUnlockStore:
    def __init__(
        self, max_open: int = MAX_OPEN_SESSIONS, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._open: dict[str, float] = {}
        self._max_open = max_open
        self._clock = clock

    def unlock(self, token_hash: str) -> None:
        self._open.pop(token_hash, None)
        self._open[token_hash] = self._clock()
        while len(self._open) > self._max_open:
            self._open.pop(next(iter(self._open)))

    def lock(self, token_hash: str) -> None:
        self._open.pop(token_hash, None)

    def lock_all(self) -> None:
        self._open.clear()

    def carry(self, old_hash: str, new_hash: str) -> None:
        used = self._open.pop(old_hash, None)
        if used is not None:
            self._open[new_hash] = used

    def is_unlocked(self, token_hash: str) -> bool:
        return token_hash in self._open

    def still_open(self, token_hash: str, *, idle_seconds: int, use: bool) -> bool:
        used = self._open.get(token_hash)
        if used is None:
            return False
        now = self._clock()
        if idle_seconds > 0 and now - used >= idle_seconds:
            self.lock(token_hash)
            return False
        if use:
            self._open[token_hash] = now
        return True
