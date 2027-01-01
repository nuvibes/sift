# SPDX-License-Identifier: AGPL-3.0-or-later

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

MANIFEST_MEMBER = "manifest.json"
DATABASE_MEMBER = "sift.sqlite3"

_COPY_CHUNK = 8 * 1024

REPORT_EVERY = 1.0


@dataclass(frozen=True)
class Carried:
    name: str
    label: str
    path: Path
    always: bool


class PackingStopped(Exception):
    pass


class Packing:
    def __init__(self, stopped: Callable[[], bool] = lambda: False) -> None:
        self._stopped = stopped
        self._abandoned = False
        self.done = 0
        self.total = 0

    def fraction(self) -> float:
        return self.done / self.total if self.total else 0.0

    def abandon(self) -> None:
        self._abandoned = True

    def step(self, written: int) -> None:
        if self._abandoned or self._stopped():
            raise PackingStopped
        self.done += written


def _files_under(folder: Path) -> list[Path]:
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
    try:
        return os.stat(system_path(file)).st_size
    except OSError:
        return 0


def _add(archive: zipfile.ZipFile, file: Path, name: str, packing: Packing) -> None:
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
                    continue
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.rename(system_path(partial), system_path(destination))
    finally:
        with suppress(FileNotFoundError):
            os.unlink(system_path(partial))  # nosemgrep: sift-no-file-removal-outside-delete-trash


async def _packed(
    writing: Awaitable[None], packing: Packing, report: Callable[[float], Awaitable[None]] | None
) -> None:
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
