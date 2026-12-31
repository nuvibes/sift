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

from sift.kernel import lanes, places
from sift.kernel.log import get_logger
from sift.kernel.long_paths import listed, real_path, stat_whole, system_path

log = get_logger(__name__)

#: The most the kept copies may hold together. One copy larger than this is still made for the one
#: asking, and is the first to go.
KEPT_MOST_BYTES = 8 * 1024 * 1024 * 1024

#: A copy used this recently is not removed: it may be about to be opened by the answer that asked.
_IN_USE_SECONDS = 10.0

_KEPT_PREFIX = "kept-"


class _Making:
    """The turns copies of one storage's files are made in. One set a storage, so a drive that
    stops answering part way through a copy holds up nobody else's."""

    __slots__ = ("at_once", "versions")

    def __init__(self) -> None:
        # Copies made side by side each hold a file's worth of disk before the bound is applied.
        self.at_once = threading.BoundedSemaphore(2)
        # One maker at a time per version; versions that share a lock only wait for each other.
        self.versions = tuple(threading.Lock() for _ in range(64))


_MAKING: dict[str, _Making] = {}


def _making_from(source: Path) -> _Making:
    # `setdefault` is one step under the interpreter's lock, so two askers get one set.
    return _MAKING.setdefault(lanes.storage_for(source).key, _Making())


def _version_of(source: Path) -> str:
    """A name for this file as it is now: its path, size and last change."""
    stat = stat_whole(source)
    said = f"{real_path(source)}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()
    return hashlib.blake2b(said, digest_size=16).hexdigest()


def kept_copy(source: Path, scratch: Path) -> Path | None:
    """A copy of `source` with no place in it, made once per version and kept, or None when the
    file carries none. Blocking. Raises `places.CannotRemovePlaces` as `places.remove_places` does.
    """
    version = _version_of(source)
    folder = scratch / f"{_KEPT_PREFIX}{version}"
    copy = folder / source.name
    making = _making_from(source)
    with making.versions[int(version[:8], 16) % len(making.versions)]:
        if os.path.isfile(system_path(copy)):
            os.utime(system_path(copy))
            return copy
        with making.at_once:
            made = places.remove_places(source, scratch)
        if made is None:
            return None
        os.makedirs(system_path(folder), exist_ok=True)
        try:
            # nosemgrep: sift-no-file-removal-outside-delete-trash
            os.replace(system_path(made), system_path(copy))
        finally:
            places.discard(made)
    keep_within(scratch)
    return copy


def _kept_folders(scratch: Path) -> list[Path]:
    try:
        return [one for one, _entry in listed(scratch) if one.name.startswith(_KEPT_PREFIX)]
    except OSError:
        return []


def _kept(scratch: Path) -> list[tuple[float, int, Path]]:
    found: list[tuple[float, int, Path]] = []
    for folder in _kept_folders(scratch):
        # Another asker may be removing this one.
        with contextlib.suppress(OSError):
            for one, _entry in listed(folder):
                stat = os.stat(system_path(one))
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
        if not os.path.exists(system_path(folder)):
            held -= size


def sweep(scratch: Path) -> None:
    """Empty the folder the copies live in, at a start: whatever an earlier run left. Blocking."""
    if not os.path.isdir(system_path(scratch)):
        return
    for one, _entry in listed(scratch):
        if os.path.isdir(system_path(one)) and one.name.startswith(
            (_KEPT_PREFIX, places.COPY_PREFIX)
        ):
            _remove(one)
    log.info("places.swept")


def _remove(folder: Path) -> None:
    # A folder of the door's own under Sift's own cache, by its name; one still open stays.
    shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        system_path(folder), ignore_errors=True
    )


__all__ = ["KEPT_MOST_BYTES", "keep_within", "kept_copy", "sweep"]
