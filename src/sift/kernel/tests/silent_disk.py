# SPDX-License-Identifier: AGPL-3.0-or-later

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

ALLOWED = 0.3

_AT_MOST = 6.0


class Patience:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, allowed: float = ALLOWED) -> None:
        self._patch = monkeypatch
        self._allowed = allowed
        self._own = (lanes.FIRST_ANSWER_SECONDS, lanes.NO_PROGRESS_SECONDS)

    def _wait_for(self, first: float, later: float) -> None:
        self._patch.setattr(lanes, "FIRST_ANSWER_SECONDS", first)
        self._patch.setattr(lanes, "NO_PROGRESS_SECONDS", later)

    def short(self) -> None:
        self._wait_for(self._allowed, self._allowed)

    def own(self) -> None:
        self._wait_for(*self._own)


class Released(threading.Event):
    def __init__(self, patience: Patience) -> None:
        super().__init__()
        self.patience = patience

    def clear(self) -> None:
        super().clear()
        self.patience.short()


class SilentDisk:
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
        real = getattr(module, name, None) or getattr(builtins, name)

        def waits(*args: Any, **kwargs: Any) -> Any:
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
        self.release()
        give_up = time.monotonic() + 2 * _AT_MOST
        while lanes.stuck():
            assert time.monotonic() < give_up
            await asyncio.sleep(0.01)
        self._patience.own()
