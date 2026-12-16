# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copies without their place that Sift hands out, kept one per version of a file.

A file asked for again is answered from the copy already made, so how often it is asked for costs
no disk. Every copy lives under one folder of Sift's own cache, bounded in total: past the bound the
copies used longest ago are removed. The folder is emptied when Sift starts.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import threading
import time
from pathlib import Path

from sift.kernel import places
from sift.kernel.log import get_logger

log = get_logger(__name__)

#: The most the kept copies may hold together. One copy larger than this is still made for the one
#: asking, and is the first to go.
KEPT_MOST_BYTES = 8 * 1024 * 1024 * 1024

#: A copy used this recently is not removed: it may be about to be opened by the answer that asked.
_IN_USE_SECONDS = 10.0

#: Copies made side by side each hold a file's worth of disk before the bound is applied.
_MAKING_AT_ONCE = threading.BoundedSemaphore(2)

_KEPT_PREFIX = "kept-"
#: One maker at a time per version; versions that share a lock only wait for each other.
_MAKING = tuple(threading.Lock() for _ in range(64))


def _version_of(source: Path) -> str:
    """A name for this file as it is now: its path, size and last change."""
    stat = source.stat()
    said = f"{source.resolve()}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()
    return hashlib.blake2b(said, digest_size=16).hexdigest()


def kept_copy(source: Path, scratch: Path) -> Path | None:
    """A copy of `source` with no place in it, made once per version and kept, or None when the
    file carries none. Blocking. Raises `places.CannotRemovePlaces` as `places.remove_places` does.
    """
    version = _version_of(source)
    folder = scratch / f"{_KEPT_PREFIX}{version}"
    copy = folder / source.name
    with _MAKING[int(version[:8], 16) % len(_MAKING)]:
        if copy.is_file():
            os.utime(copy)
            return copy
        with _MAKING_AT_ONCE:
            made = places.remove_places(source, scratch)
        if made is None:
            return None
        folder.mkdir(parents=True, exist_ok=True)
        try:
            made.replace(copy)
        finally:
            places.discard(made)
    keep_within(scratch)
    return copy


def _kept(scratch: Path) -> list[tuple[float, int, Path]]:
    found: list[tuple[float, int, Path]] = []
    for folder in scratch.glob(f"{_KEPT_PREFIX}*"):
        # Another asker may be removing this one.
        with contextlib.suppress(OSError):
            for one in folder.iterdir():
                stat = one.stat()
                found.append((stat.st_mtime, stat.st_size, folder))
    return sorted(found)


def keep_within(scratch: Path, most: int | None = None) -> None:
    """Remove the copies used longest ago until the rest fit within the bound. Blocking."""
    bound = KEPT_MOST_BYTES if most is None else most
    kept = _kept(scratch)
    held = sum(size for _used, size, _folder in kept)
    now = time.time()
    for used, size, folder in kept:
        if held <= bound:
            break
        if now - used < _IN_USE_SECONDS:
            continue
        _remove(folder)
        if not folder.exists():
            held -= size


def sweep(scratch: Path) -> None:
    """Empty the folder the copies live in, at a start: whatever an earlier run left. Blocking."""
    if not scratch.is_dir():
        return
    for one in scratch.iterdir():
        if one.is_dir() and one.name.startswith((_KEPT_PREFIX, places.COPY_PREFIX)):
            _remove(one)
    log.info("places.swept")


def _remove(folder: Path) -> None:
    # A folder of the door's own under Sift's own cache, by its name; one still open stays.
    shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        folder, ignore_errors=True
    )


__all__ = ["KEPT_MOST_BYTES", "keep_within", "kept_copy", "sweep"]
