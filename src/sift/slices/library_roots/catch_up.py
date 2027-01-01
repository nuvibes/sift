# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.content import (
    FolderRow,
)
from sift.kernel.log import get_logger
from sift.kernel.long_paths import stat_whole, system_path
from sift.kernel.paths import PathEscape, confine
from sift.slices.library_roots.walking import (
    WORTH_OPENING as WORTH_OPENING,
)
from sift.slices.library_roots.walking import _given_up

if TYPE_CHECKING:
    from sift.slices.library_roots.sweeping import _Item

log = get_logger(__name__)


def _folders_that_moved(
    base: Path, folders: Sequence[FolderRow], moved_on: lanes.Moved | None = None
) -> tuple[list[tuple[FolderRow, float]], set[str]]:
    moved: list[tuple[FolderRow, float]] = []
    walk: set[str] = set()
    for folder in folders:
        if _given_up(moved_on, base / folder.rel_path):
            break
        try:
            directory = confine(base, base / folder.rel_path) if folder.rel_path else base
        except PathEscape:
            continue
        try:
            now = stat_whole(directory).st_mtime
        except OSError:
            if folder.parent_id is not None:
                walk.add(folder.parent_id)
            continue
        if folder.seen_mtime is not None and now == folder.seen_mtime:
            continue
        moved.append((folder, now))
    return moved, walk


def how_far_apart(moved: Sequence[tuple[FolderRow, float]]) -> dict[str, float | int]:
    apart = sorted(
        abs(now - folder.seen_mtime) for folder, now in moved if folder.seen_mtime is not None
    )
    said: dict[str, float | int] = {"never_recorded": len(moved) - len(apart)}
    if apart:
        said["apart_least_s"] = round(apart[0], 3)
        said["apart_median_s"] = round(apart[len(apart) // 2], 3)
        said["apart_most_s"] = round(apart[-1], 3)
    return said


def _differences(
    base: Path, folder: FolderRow, recorded: set[_Item], known: set[str]
) -> tuple[set[str], bool]:
    try:
        directory = confine(base, base / folder.rel_path) if folder.rel_path else base
        entries = list(os.scandir(system_path(directory)))
    except (OSError, PathEscape):
        return set(), False

    sizes: dict[str, int | None] = {name: size for name, size in recorded}
    listed: dict[str, int] = {}
    structural = False
    for entry in entries:
        try:
            if entry.is_junction():
                continue
            if entry.is_dir(follow_symlinks=False):
                inside = f"{folder.rel_path}/{entry.name}" if folder.rel_path else entry.name
                if inside not in known:
                    structural = True
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            if Path(entry.name).suffix.lower() not in WORTH_OPENING:
                continue
            listed[entry.name] = entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue

    differing = {
        name
        for name, size in listed.items()
        if name not in sizes or (sizes[name] is not None and sizes[name] != size)
    }
    differing |= {name for name in sizes if name not in listed}

    prefix = f"{folder.rel_path}/" if folder.rel_path else ""
    return {prefix + name for name in differing}, structural
