# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which live sessions have unlocked the vault: in memory, keyed by hashed token, empty at restart.

Only the event loop touches it, with no await between read and write, so it needs no lock.
"""

from __future__ import annotations

import time
from collections.abc import Callable

#: Sessions holding an open vault; past it the oldest is dropped, which costs a PIN, never a reveal.
MAX_OPEN_SESSIONS = 256


class VaultUnlockStore:
    """The sessions whose vault is open, by when each was last used; oldest unlocked first."""

    def __init__(
        self, max_open: int = MAX_OPEN_SESSIONS, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._open: dict[str, float] = {}
        self._max_open = max_open
        self._clock = clock

    def unlock(self, token_hash: str) -> None:
        """Open the vault for one session, after the PIN; the browser in use is evicted last."""
        self._open.pop(token_hash, None)
        self._open[token_hash] = self._clock()
        while len(self._open) > self._max_open:
            # `next(iter(...))` is the oldest key: dicts iterate in insertion order.
            self._open.pop(next(iter(self._open)))

    def lock(self, token_hash: str) -> None:
        """Close it again; locking a session never unlocked is not an error, since every lock
        trigger fires regardless."""
        self._open.pop(token_hash, None)

    def lock_all(self) -> None:
        self._open.clear()

    def carry(self, old_hash: str, new_hash: str) -> None:
        used = self._open.pop(old_hash, None)
        if used is not None:
            self._open[new_hash] = used

    def is_unlocked(self, token_hash: str) -> bool:
        """Whether this session has the vault open; never one unlocked before a restart."""
        return token_hash in self._open

    def still_open(self, token_hash: str, *, idle_seconds: int, use: bool) -> bool:
        """Open and used within `idle_seconds` (zero is never); `use` marks it used now."""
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
