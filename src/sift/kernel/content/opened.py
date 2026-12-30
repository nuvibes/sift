# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file opened once for its path check, its size and its bytes.

Each of those asked on its own is a wait on a share, behind whatever else the share is sending.
"""

from __future__ import annotations

import asyncio
import errno
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.content.identity_paths import _confine_to_root, _resolved_root
from sift.kernel.long_paths import system_path
from sift.kernel.paths import O_NONBLOCK
from sift.kernel.threads import on_serving_thread

_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)

_READ_ONLY = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0) | O_NONBLOCK


class OpenedFile:
    """A plain file held open: where it is, what the open file says of itself, and its bytes."""

    __slots__ = ("_handle", "path", "reading", "stat")

    def __init__(self, path: Path, descriptor: int) -> None:
        self.path = path
        self._handle = os.fdopen(descriptor, "rb")
        self.stat = os.fstat(descriptor)
        #: Whether a read is still out, which a close waits for.
        self.reading = False

    @property
    def plain(self) -> bool:
        """An ordinary file, and not a link or any other reparse point."""
        attributes = getattr(self.stat, "st_file_attributes", 0)
        return stat.S_ISREG(self.stat.st_mode) and not attributes & _REPARSE_POINT

    def read(self, offset: int, wanted: int) -> bytes:
        """Up to `wanted` bytes from `offset`. Blocking."""
        self.reading = True
        try:
            self._handle.seek(offset)
            return self._handle.read(wanted)
        finally:
            self.reading = False

    def close(self) -> None:
        """Waits for a read still out, and on a share for the share. Blocking."""
        self._handle.close()

    def let_go(self) -> asyncio.Future[None]:
        """Close it on a thread, as a close on the loop would hold it. Need not be waited for."""
        return asyncio.get_running_loop().run_in_executor(None, self.close)


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    from sift.kernel.uncached import kernel32

    _GENERIC_READ = 0x80000000
    _SHARE_READ_WRITE = 0x3
    _OPEN_EXISTING = 3
    #: A link at the end of the path is opened as the link, never as what it leads to.
    _OPEN_REPARSE_POINT = 0x00200000

    def _descriptor_of_itself(path: Path) -> int:
        handle = kernel32().CreateFileW(
            system_path(path),
            _GENERIC_READ,
            _SHARE_READ_WRITE,
            None,
            _OPEN_EXISTING,
            _OPEN_REPARSE_POINT,
            None,
        )
        if handle is None or handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return msvcrt.open_osfhandle(handle, _READ_ONLY)

else:  # pragma: no cover (the branch Windows does not take)

    def _descriptor_of_itself(path: Path) -> int:
        return os.open(system_path(path), _READ_ONLY | os.O_NOFOLLOW)


def _itself(path: Path) -> OpenedFile | None:
    """The file at `path`, opened without following a link; None for anything but a plain file."""
    try:
        opened = OpenedFile(path, _descriptor_of_itself(path))
    except OSError:
        return None
    if opened.plain:
        return opened
    opened.close()
    return None


def open_path(path: Path) -> OpenedFile:
    """The file at a path already checked. Blocking; `FileNotFoundError` for what is no file."""
    opened = OpenedFile(path, os.open(system_path(path), _READ_ONLY))
    if not stat.S_ISREG(opened.stat.st_mode):
        opened.close()
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    return opened


def open_in_root(candidate: Path, root: Path, location_id: str) -> OpenedFile:
    """The file at `candidate`, refused exactly as `_confine_to_root` refuses it. Blocking.

    On a share a plain file is checked on its own open handle, so what was checked is what is
    read. Anything else there, and every local file, is judged by that check and then opened."""
    real_root, remote = _resolved_root(str(root))
    if remote:
        itself = _itself(real_root.joinpath(*candidate.relative_to(root).parts))
        if itself is not None:
            return itself
    return open_path(_confine_to_root(candidate, root, location_id))


async def open_to_watch(path: Path, opening: Callable[[], OpenedFile]) -> OpenedFile:
    """What `opening` opens, for somebody waiting to watch it: the storage of `path` gives way
    first, and is given up on where it does not answer (`lanes.answer`)."""
    running: list[asyncio.Future[OpenedFile]] = []

    def start() -> asyncio.Future[OpenedFile]:
        # Here, once the storage is known: asked before, it is looked up on the loop.
        lanes.looked_at(path)
        running.append(asyncio.ensure_future(on_serving_thread(opening)))
        return running[0]

    try:
        return await lanes.answer(path, start)
    except BaseException:
        for one in running:
            one.add_done_callback(_unclaimed)
        raise


def _unclaimed(done: asyncio.Future[OpenedFile]) -> None:
    """A file that opened after the wait for it ended is closed."""
    if not done.cancelled() and done.exception() is None:
        done.result().let_go()
