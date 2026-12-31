# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writing a backup's archive: whole or not at all, counted in bytes, stoppable between pieces."""

from __future__ import annotations

import asyncio
import json
import os
import zipfile
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sift.kernel.long_paths import listed, open_whole, system_path
from sift.slices.backup.naming import PARTIAL_SUFFIX

#: The members every archive holds; the database also carries its own stamp.
MANIFEST_MEMBER = "manifest.json"
DATABASE_MEMBER = "sift.sqlite3"

#: What `zipfile.ZipFile.write` copies a member in, so the archive comes out the same.
_COPY_CHUNK = 8 * 1024

#: How often a running archive's share packed is told, in seconds.
REPORT_EVERY = 1.0


@dataclass(frozen=True)
class Carried:
    """One folder a backup carries; `name` is what a restore matches on, so it never changes."""

    name: str
    label: str
    path: Path
    always: bool


class PackingStopped(Exception):
    """The archive was asked to stop before it was whole; its partial file is gone."""


class Packing:
    """How far an archive has got, in bytes of the total it listed before writing; and a stop
    asked of it, read between pieces. Written by the packing thread, read by the loop."""

    def __init__(self, stopped: Callable[[], bool] = lambda: False) -> None:
        self._stopped = stopped
        self._abandoned = False
        self.done = 0
        self.total = 0

    def fraction(self) -> float:
        return self.done / self.total if self.total else 0.0

    def abandon(self) -> None:
        """Stop at the next piece whatever `stopped` says: nobody is waiting for it any more."""
        self._abandoned = True

    def step(self, written: int) -> None:
        if self._abandoned or self._stopped():
            raise PackingStopped
        self.done += written


def _files_under(folder: Path) -> list[Path]:
    """Every file under a folder, sorted, off the event loop; empty for a folder not there."""
    if not os.path.isdir(system_path(folder)):
        return []
    found: list[Path] = []
    waiting = [folder]
    while waiting:
        for path, entry in listed(waiting.pop()):
            if entry.is_dir(follow_symlinks=False):
                waiting.append(path)
            elif os.path.isfile(system_path(path)):
                found.append(path)
    return sorted(found)


def _size_or_zero(file: Path) -> int:
    """A listed file's size; one taken away since the listing counts nothing."""
    try:
        return os.stat(system_path(file)).st_size
    except OSError:
        return 0


def _add(archive: zipfile.ZipFile, file: Path, name: str, packing: Packing) -> None:
    """One member, as `ZipFile.write` adds it, counted and stoppable between pieces."""
    member = zipfile.ZipInfo.from_file(system_path(file), name)
    member.compress_type = zipfile.ZIP_DEFLATED
    with open_whole(file, "rb") as source, archive.open(member, "w") as sink:
        while chunk := source.read(_COPY_CHUNK):
            sink.write(chunk)
            packing.step(len(chunk))


def _pack(
    destination: Path,
    snapshot: Path,
    carried: Sequence[Carried],
    manifest: dict[str, Any],
    packing: Packing | None = None,
) -> None:
    """Write the archive under a name no listing matches, renamed once whole; never over one."""
    if os.path.exists(system_path(destination)):
        raise FileExistsError(destination)
    packing = packing or Packing()
    members = [(snapshot, DATABASE_MEMBER)] + [
        (file, one.name + "/" + file.relative_to(one.path).as_posix())
        for one in carried
        for file in _files_under(one.path)
    ]
    packing.total = sum(_size_or_zero(file) for file, _ in members)
    partial = destination.with_name(destination.name + PARTIAL_SUFFIX)
    try:
        with zipfile.ZipFile(system_path(partial), "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST_MEMBER, json.dumps(manifest, indent=1, sort_keys=True))
            for file, name in members:
                try:
                    _add(archive, file, name, packing)
                except FileNotFoundError:
                    # Taken away since the listing.
                    continue
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.rename(system_path(partial), system_path(destination))
    finally:
        with suppress(FileNotFoundError):
            os.unlink(system_path(partial))  # nosemgrep: sift-no-file-removal-outside-delete-trash


async def _packed(
    writing: Awaitable[None], packing: Packing, report: Callable[[float], Awaitable[None]] | None
) -> None:
    """Await the packing thread, telling `report` its share as it goes. Cancelled, the thread is
    stopped and waited for, so nothing is still writing once this has returned."""
    work = asyncio.ensure_future(writing)
    try:
        while not (await asyncio.wait({work}, timeout=REPORT_EVERY))[0]:
            if report is not None:
                await report(min(packing.fraction(), 0.99))
    except asyncio.CancelledError:
        packing.abandon()
        await asyncio.gather(work, return_exceptions=True)
        raise
    work.result()
