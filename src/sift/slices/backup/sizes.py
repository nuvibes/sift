# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sizes of the folders a backup carries, measured off every request.

A faces folder can hold several hundred thousand pictures, and walking it on a cold disk takes
seconds. So the walk runs behind the screen, one folder at a time and never two together, and the
screen is answered immediately with the figures known so far.
"""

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

#: How long a folder's figures stand before the next ask walks it again.
SIZES_STAND_SECONDS = 300.0


@dataclass(frozen=True, slots=True)
class Measured:
    """What one carried folder held when it was last walked, and when."""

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
    """A folder to size, by the name its figures are kept under."""

    name: str
    path: Path


class _Closes(Protocol):
    def stop_on_close(self, task: asyncio.Task[None]) -> None: ...


def _entry_size(entry: os.DirEntry[str]) -> int:
    """One listed file's size. Windows answers from the listing itself, with no read of the file."""
    return entry.stat().st_size


def _measure(folder: Path, stop: threading.Event) -> tuple[int, int]:
    """How many files a folder holds and how many bytes, skipping what is taken away meanwhile.

    One listing per directory and nothing sorted: a folder of several hundred thousand small files
    is measured in the time it takes to list it. Ends early, with a part, once `stop` is set.
    """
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
                    # A link or a junction is not followed: it can lead outside, or back up.
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        waiting.append(os.path.join(here, entry.name))
                    # Neither is a pipe or a socket, which holds no bytes to copy.
                    elif entry.is_file():  # pragma: no branch
                        size += _entry_size(entry)
                        count += 1
                except OSError:
                    continue
    return count, size


class CarriedSizes:
    """The carried folders' last figures, and the one walk that brings them up to date."""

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
        # Moved on by a restore, so a walk begun before it keeps nothing of the old folders.
        self._round = 0

    def known(self, name: str) -> Measured | None:
        """The figures for one folder, or None before its first walk."""
        return self._known.get(name)

    def total(self, folders: Sequence[_Folder]) -> int | None:
        """The bytes the folders held at their last walks, or None while any has none."""
        known = [self._known.get(one.name) for one in folders]
        sized = [one.bytes for one in known if one is not None]
        return sum(sized) if len(sized) == len(known) else None

    @property
    def measuring(self) -> bool:
        """Whether the folders are being walked now."""
        return self._walk is not None

    def ask(self, *, again: bool = False) -> None:
        """Walk the folders when a figure is missing or old, or `again`; never two walks."""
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
            # The library's close ends it, as it ends any work no request waits on.
            self._closes.stop_on_close(walk)

    def _ended(self, walk: asyncio.Task[None]) -> None:
        # A callback, not a `finally`: a walk cancelled before its first step runs none. No second
        # walk starts while this one is held, so the one ending is always the one held.
        self._walk = None
        if not walk.cancelled() and walk.exception() is not None:
            log.error("backup.sizes_failed", error=repr(walk.exception()))

    async def settled(self) -> None:
        """Return once no walk runs."""
        while (walk := self._walk) is not None and not walk.done():
            await asyncio.wait([walk])

    def forget(self) -> None:
        """Drop every figure: the folders were replaced. A walk running goes round again."""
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
            # The thread stops at its next directory rather than walking on after the close.
            stop.set()
            raise
