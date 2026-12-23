# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the disk Sift works on has room for new background work."""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from sift.kernel.log import get_logger

log = get_logger(__name__)

#: Below this much free space no new background work starts; a press still runs.
ROOM_FLOOR_BYTES = 5_000_000_000

#: How often the disk is read. A claim asks many times a second, and the answer between two reads
#: is the last one read.
READ_EVERY_SECONDS = 30.0


def _free_bytes(folder: Path) -> int:
    """Bytes free on the disk `folder` is on, or will be made on. Blocking."""
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    return shutil.disk_usage(folder).free


class RoomOnDisk:
    """The least free space over Sift's working folders, read at most every `READ_EVERY_SECONDS`."""

    def __init__(
        self,
        folders: Sequence[Path],
        *,
        free_bytes: Callable[[Path], int] = _free_bytes,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._folders = tuple(folders)
        self._free_bytes = free_bytes
        self._clock = clock
        self._read: tuple[float, bool] | None = None

    async def has_room(self) -> bool:
        """Whether every working folder's disk has `ROOM_FLOOR_BYTES` free; unreadable is room."""
        now = self._clock()
        if self._read is not None and now - self._read[0] < READ_EVERY_SECONDS:
            return self._read[1]
        try:
            least = min(
                [await asyncio.to_thread(self._free_bytes, folder) for folder in self._folders]
            )
        except (OSError, ValueError) as exc:
            log.warning("room.unreadable", error=str(exc))
            least = ROOM_FLOOR_BYTES
        room = least >= ROOM_FLOOR_BYTES
        if self._read is not None and self._read[1] != room:
            log.info("room.changed", room=room, free_bytes=least)
        self._read = (now, room)
        return room
