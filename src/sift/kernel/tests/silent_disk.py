# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folders that are storages of their own, any of which can be made to stop answering one call."""

from __future__ import annotations

import asyncio
import builtins
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.content.mounts import Storage

#: How long an unanswered question is waited for here, in seconds.
ALLOWED = 0.3

#: A call left waiting comes back by itself after this, so a test of code that never gives up ends.
_AT_MOST = 6.0


class Patience:
    """The two waits a storage is given: the product's own, and `allowed` while a hang is planted.

    An honest call that is slow on a busy disk is not a storage that stopped answering, so a test
    shortens the waits when it plants its hang and not before.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, allowed: float = ALLOWED) -> None:
        self._patch = monkeypatch
        self._allowed = allowed
        self._own = (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS)

    def _wait_for(self, first: float, later: float) -> None:
        self._patch.setattr(lanes, "FIRST_ANSWER_SECONDS", first)
        self._patch.setattr(lanes, "NO_PROGRESS_SECONDS", later)

    def short(self) -> None:
        """A hang is planted: an unanswered question is given up quickly."""
        self._wait_for(self._allowed, self._allowed)

    def own(self) -> None:
        """Every planted call has come back: the product's own waits again."""
        self._wait_for(*self._own)


class Released(threading.Event):
    """Set when what a test made block may answer; it carries the waits that go with the hang."""

    def __init__(self, patience: Patience) -> None:
        super().__init__()
        self.patience = patience

    def clear(self) -> None:
        """What a test planted blocks again."""
        super().clear()
        self.patience.short()


class SilentDisk:
    """Each named folder is its own storage; `hangs` makes one call about one folder wait until
    `answers` is called.

    A question is waited for `ALLOWED` only while a hang is planted. Before `hangs` and after
    `answers` the waits are the product's own: an honest call that is slow on a busy disk is not
    a storage that stopped answering.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **folders: Path) -> None:
        self._patch = monkeypatch
        self._released = threading.Event()

        def storage_for(path: Path) -> Storage:
            for name, folder in folders.items():
                if path == folder or folder in path.parents:
                    return Storage(key=name, remote=False)
            return Storage(key="else", remote=False)

        monkeypatch.setattr(lanes, "storage_for", storage_for)
        self._patience = Patience(monkeypatch)

    def hangs(self, module: Any, name: str, *, about: Path, after: bool = False) -> None:
        """`module.name` waits when its first argument is in `about`; `after`, once it is done."""
        real = getattr(module, name, None) or getattr(builtins, name)

        def waits(*args: Any, **kwargs: Any) -> Any:
            # As the call itself would: a path that hears it is handed over says so.
            path = Path(os.fspath(args[0])) if args and isinstance(args[0], str | Path) else None
            mine = path is not None and (path == about or about in path.parents)
            if mine and not after:
                self._released.wait(_AT_MOST)
            answer = real(*args, **kwargs)
            if mine and after:
                self._released.wait(_AT_MOST)
            return answer

        self._patch.setattr(module, name, waits, raising=False)
        self._patience.short()

    def release(self) -> None:
        self._released.set()

    async def answers(self) -> None:
        """Every call left waiting comes back, and no storage is held for one any more."""
        self.release()
        give_up = time.monotonic() + 2 * _AT_MOST
        while lanes.stuck():
            assert time.monotonic() < give_up
            await asyncio.sleep(0.01)
        self._patience.own()
