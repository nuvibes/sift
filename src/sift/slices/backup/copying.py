# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a duplicate copies: every file under a folder, never through a link or a junction, and
how big a snapshot of a live database can be."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

#: Cache folders holding work in flight rather than pictures, left out of a duplicate.
_IN_FLIGHT = frozenset({"transcode", "incoming", "jobs"})
_IN_FLIGHT_PREFIX = "sift-download-"

#: Enough to spare thread hand-offs; few enough that progress and Cancel are heard each second.
_COPY_BATCH = 200


@dataclass(frozen=True)
class CopiedFolder:
    """One folder a duplicate copies, from here to there."""

    source: Path
    target: Path


def _walk(folder: Path) -> Iterator[tuple[Path, int]]:
    """Every file under a folder with its size, never following a link or a junction. Blocking."""
    if not folder.is_dir():
        return
    stack = [folder]
    while stack:
        here = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(Path(entry.path))
            # Neither is a pipe or a socket, never copied: copying a pipe waits for ever.
            elif entry.is_file(follow_symlinks=False):  # pragma: no branch
                yield Path(entry.path), entry.stat(follow_symlinks=False).st_size


def _database_bytes(database: Path) -> int:
    """How big a snapshot of a live database can be: the file and its write-ahead log."""
    total = 0
    for one in (database, database.with_name(database.name + "-wal")):
        try:
            total += one.stat().st_size
        except OSError:
            continue
    return total


def _copy_files(files: list[tuple[Path, Path]]) -> int:
    """Copy each (from, to), keeping modification times. Blocking. Answers the bytes copied."""
    copied = 0
    for source, target in files:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += target.stat().st_size
    return copied
