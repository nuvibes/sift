# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.long_paths import listed, system_path

_IN_FLIGHT = frozenset({"transcode", "incoming", "jobs"})
_IN_FLIGHT_PREFIX = "sift-download-"

_COPY_BATCH = 200


@dataclass(frozen=True)
class CopiedFolder:
    source: Path
    target: Path


def _walk(folder: Path) -> Iterator[tuple[Path, int]]:
    if not os.path.isdir(system_path(folder)):
        return
    stack = [folder]
    while stack:
        here = stack.pop()
        try:
            entries = listed(here)
        except OSError:
            continue
        for path, entry in entries:
            if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                continue
            if entry.is_dir(follow_symlinks=False):
                stack.append(path)
            elif entry.is_file(follow_symlinks=False):  # pragma: no branch
                yield path, entry.stat(follow_symlinks=False).st_size


def _database_bytes(database: Path) -> int:
    total = 0
    for one in (database, database.with_name(database.name + "-wal")):
        try:
            total += os.stat(system_path(one)).st_size
        except OSError:
            continue
    return total


def _copy_files(files: list[tuple[Path, Path]]) -> int:
    copied = 0
    for source, target in files:
        os.makedirs(system_path(target.parent), exist_ok=True)
        shutil.copy2(system_path(source), system_path(target))
        copied += os.stat(system_path(target)).st_size
    return copied
