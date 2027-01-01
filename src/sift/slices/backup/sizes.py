# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path

log = get_logger(__name__)

SIZES_STAND_SECONDS = 300.0


@dataclass(frozen=True, slots=True)
class Measured:
    files: int
    bytes: int
    at: float


class _Folder(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def path(self) -> Path: ...


@dataclass(frozen=True, slots=True)
class Folder:
    name: str
    path: Path


class _Closes(Protocol):
    def stop_on_close(self, task: asyncio.Task[None]) -> None: ...


def _entry_size(entry: os.DirEntry[str]) -> int:
    return entry.stat().st_size


def _measure(folder: Path, stop: threading.Event) -> tuple[int, int]:
    count = size = 0
    waiting = [str(folder)]
    while waiting and not stop.is_set():
        try:
            here = waiting.pop()
            listing = os.scandir(system_path(here))
        except OSError:
            continue
        with listing:
            for entry in listing:
                try:
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        waiting.append(os.path.join(here, entry.name))
                    elif entry.is_file():  # pragma: no branch
                        size += _entry_size(entry)
                        count += 1
                except OSError:
                    continue
    return count, size


class CarriedSizes:
    def __init__(
        self,
        folders: Callable[[], Sequence[_Folder]],
        closes: _Closes,
        clock: Callable[[], float],
    ) -> None:
        self._folders = folders
        self._closes = closes
        self._clock = clock
        self._known: dict[str, Measured] = {}
        self._walk: asyncio.Task[None] | None = None
        self._again = False
        self._round = 0

    def known(self, name: str) -> Measured | None:
        return self._known.get(name)

    def total(self, folders: Sequence[_Folder]) -> int | None:
        known = [self._known.get(one.name) for one in folders]
        sized = [one.bytes for one in known if one is not None]
        return sum(sized) if len(sized) == len(known) else None

    @property
    def measuring(self) -> bool:
        return self._walk is not None

    def ask(self, *, again: bool = False) -> None:
        if self._walk is not None:
            self._again = self._again or again
            return
        now = self._clock()
        stale = again or any(
            (known := self._known.get(one.name)) is None or now - known.at >= SIZES_STAND_SECONDS
            for one in self._folders()
        )
        if stale:
            walk = asyncio.create_task(self._walk_all(), name="backup.sizes")
            walk.add_done_callback(self._ended)
            self._walk = walk
            self._closes.stop_on_close(walk)

    def _ended(self, walk: asyncio.Task[None]) -> None:
        # quirk: An asyncio task cancelled before its first step never enters its body, so no finally in it runs
        self._walk = None
        if not walk.cancelled() and walk.exception() is not None:
            log.error("backup.sizes_failed", error=repr(walk.exception()))

    async def settled(self) -> None:
        while (walk := self._walk) is not None and not walk.done():
            await asyncio.wait([walk])

    def forget(self) -> None:
        self._round += 1
        self._known.clear()
        self._again = self._walk is not None

    async def _walk_all(self) -> None:
        stop = threading.Event()
        try:
            while True:
                self._again = False
                for one in self._folders():
                    begun = self._round
                    files, size = await asyncio.to_thread(_measure, one.path, stop)
                    if begun == self._round:
                        self._known[one.name] = Measured(files, size, self._clock())
                if not self._again:
                    return
        except asyncio.CancelledError:
            stop.set()
            raise
