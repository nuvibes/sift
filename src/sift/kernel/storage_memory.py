# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which storage each folder is on, asked of the operating system once per storage, not per folder.

A folder is on its parent's storage unless it is a link or another volume's mount point, which one
look at the folder tells; on a share not even that, as the client does not follow the server's
links. So a walk of a library resolves its root once and nothing below it. An answer is kept for
`KEPT_SECONDS`, since a drive letter can be mapped to another share while Sift runs, and an answer
the system could not give is never kept.
"""

from __future__ import annotations

import asyncio
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.content.mounts import Storage, storage_of_known
from sift.kernel.long_paths import system_path

#: How long a folder's answer stands before the system is asked again.
KEPT_SECONDS = 300.0

#: Past this many folders the memory starts again rather than grow without end.
_KEPT_MOST = 65536

_LINKED = stat.S_ISLNK
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)


@dataclass(frozen=True, slots=True)
class _Kept:
    storage: Storage
    at: float
    #: The folder's device, which a child on the same volume shares; None on a share.
    device: int | None
    #: Whether the system said so; an assumed answer is never kept.
    known: bool


_KEPT: dict[str, _Kept] = {}


def _fresh(folder: str, now: float) -> _Kept | None:
    kept = _KEPT.get(folder)
    return kept if kept is not None and now - kept.at < KEPT_SECONDS else None


def _keep(folder: str, kept: _Kept) -> _Kept:
    if not kept.known:
        return kept
    if len(_KEPT) >= _KEPT_MOST:
        _KEPT.clear()
    _KEPT[folder] = kept
    return kept


def _inherited(folder: Path, above: _Kept, now: float) -> _Kept | None:
    """The parent's answer, where the folder cannot lead anywhere else; None where it might."""
    if above.storage.remote:
        return _Kept(above.storage, now, None, above.known)
    try:
        found = os.lstat(system_path(folder))
    except OSError:
        return None
    if _LINKED(found.st_mode) or getattr(found, "st_file_attributes", 0) & _REPARSE_POINT:
        return None
    if above.device is None or found.st_dev != above.device:
        return None
    return _Kept(above.storage, now, found.st_dev, above.known)


def _learned(folder: str, now: float) -> _Kept:
    path = Path(folder)
    if path.parent != path:
        parent = str(path.parent)
        above = _fresh(parent, now) or _learned(parent, now)
        inherited = _inherited(path, above, now)
        if inherited is not None:
            return _keep(folder, inherited)
    storage, known = storage_of_known(path)
    try:
        device = None if storage.remote else os.lstat(system_path(path)).st_dev
    except OSError:
        device = None
    return _keep(folder, _Kept(storage, now, device, known))


def storage_of_folder(folder: str) -> Storage:
    """Which storage a folder is on. Blocking on a first sight: async code asks `learn` first."""
    now = time.monotonic()
    kept = _fresh(folder, now)
    return (kept or _learned(folder, now)).storage


def known(folder: str) -> bool:
    """Whether the answer for `folder` is in hand, so asking costs no call to the system."""
    return _fresh(folder, time.monotonic()) is not None


async def learn(folder: str) -> None:
    """Have the answer for `folder` ready, asking the system on a thread rather than the loop."""
    if _fresh(folder, time.monotonic()) is None:
        await asyncio.to_thread(storage_of_folder, folder)


def forget() -> None:
    """Ask the system again from now on."""
    _KEPT.clear()
