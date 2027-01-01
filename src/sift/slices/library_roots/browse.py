# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import fnmatch
import os
import stat
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.long_paths import real_path, stat_whole, system_path
from sift.kernel.paths import PathEscape, confine, is_writable, mount_is_readonly
from sift.kernel.refused import Answered


@dataclass(frozen=True, slots=True)
class Entry:
    name: str
    path: str


@dataclass(frozen=True, slots=True)
class Listing:
    path: str
    entries: tuple[Entry, ...]
    breadcrumb: tuple[Entry, ...]
    file_count: int
    nothing_granted: bool
    writable: bool
    read_only_mount: bool
    files: tuple[Entry, ...] = ()


class BrowseRefused(Answered):
    status = 400


def _entry(path: Path) -> Entry:
    return Entry(name=path.name or str(path).rstrip("\\/") or str(path), path=str(path))


def _breadcrumb(root: Path, here: Path) -> tuple[Entry, ...]:
    crumbs = [_entry(root)]
    parts = here.relative_to(root).parts if here != root else ()
    for depth in range(len(parts)):
        crumbs.append(_entry(root.joinpath(*parts[: depth + 1])))
    return tuple(crumbs)


@dataclass(frozen=True, slots=True)
class _Contents:
    entries: tuple[Entry, ...]
    files: int
    named: tuple[Entry, ...] = ()


def _read(here: Path, names: Sequence[str] = (), *, shown: Path | None = None) -> _Contents:
    found: list[Entry] = []
    named: list[Entry] = []
    files = 0
    patterns = [name.casefold() for name in names]
    under = shown or here
    try:
        with os.scandir(system_path(here)) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    found.append(_entry(under / entry.name))
                    continue
                files += 1
                if any(fnmatch.fnmatchcase(entry.name.casefold(), one) for one in patterns):
                    named.append(_entry(under / entry.name))
    except OSError:
        return _Contents(entries=(), files=0)
    return _Contents(
        entries=tuple(sorted(found, key=lambda entry: entry.name.casefold())),
        files=files,
        named=tuple(sorted(named, key=lambda entry: entry.name.casefold())),
    )


def _resolve_all(roots: Sequence[Path]) -> list[tuple[Path, Path]]:
    found: list[tuple[Path, Path]] = []
    for root in roots:
        try:
            found.append((root, real_path(root, strict=True)))
        except OSError:
            continue
    return found


def _top(roots: Sequence[Path]) -> Listing:
    entries = tuple(_entry(root) for root in sorted(roots, key=lambda one: str(one).casefold()))
    return Listing(
        path="",
        entries=entries,
        breadcrumb=(),
        file_count=0,
        nothing_granted=not entries,
        writable=False,
        read_only_mount=False,
    )


_KEPT_FROM_SIFT = (
    "Sift doesn't have permission to open that folder. Check the folder's permissions."
)


def _opens(here: Path) -> None:
    try:
        if not stat.S_ISDIR(stat_whole(here).st_mode):
            raise BrowseRefused("That isn't a folder.")
        os.scandir(system_path(here)).close()
    except PermissionError as exc:
        raise BrowseRefused(_KEPT_FROM_SIFT) from exc
    except OSError as exc:
        raise BrowseRefused("Sift can't find that folder.") from exc


def _look(roots: Sequence[Path], requested: Path | None, names: Sequence[str] = ()) -> Listing:
    if requested is None:
        return _top(roots)

    reachable = _resolve_all(roots)

    here: Path | None = None
    for _stored, resolved_root in reachable:
        try:
            here = confine(resolved_root, requested)
            break
        except PathEscape:
            continue

    if here is None:
        raise BrowseRefused(
            "Sift doesn't have access to that folder. Choose it using Browse the computer"
            " running Sift."
        )

    _opens(here)

    root, shown = _as_asked(requested, here, reachable)
    contents = _read(here, names, shown=shown)
    return Listing(
        path=str(shown),
        entries=contents.entries,
        breadcrumb=_breadcrumb(root, shown),
        file_count=contents.files,
        nothing_granted=False,
        writable=is_writable(here),
        read_only_mount=mount_is_readonly(here),
        files=contents.named,
    )


def _as_asked(
    requested: Path, here: Path, reachable: Sequence[tuple[Path, Path]]
) -> tuple[Path, Path]:
    if ".." not in requested.parts:
        for stored, _resolved in reachable:
            if requested == stored or stored in requested.parents:
                return stored, stored / requested.relative_to(stored)
    return _resolved_root_of(here, reachable), here


def _resolved_root_of(here: Path, reachable: Sequence[tuple[Path, Path]]) -> Path:
    for _stored, resolved_root in reachable:
        if here == resolved_root or resolved_root in here.parents:
            return resolved_root
    return here  # pragma: no cover


def _machine_roots() -> list[Path]:
    if sys.platform != "win32":
        return [Path("/")]
    try:
        lettered = os.listdrives()
    except OSError:
        return []
    found: list[Path] = []
    for drive in lettered:
        where = Path(drive)
        if os.path.isdir(system_path(where)):
            found.append(where)
    return found


async def machine_roots() -> list[Path]:
    return await asyncio.to_thread(_machine_roots)


async def look(roots: Sequence[Path], requested: Path | None, names: Sequence[str] = ()) -> Listing:
    return await asyncio.to_thread(_look, roots, requested, names)


__all__ = ["BrowseRefused", "Entry", "Listing", "look", "machine_roots"]
