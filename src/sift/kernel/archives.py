# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import os
import stat
import uuid
import zipfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.long_paths import open_whole, system_path
from sift.kernel.paths import O_NONBLOCK, PathEscape, confine

__all__ = [
    "ARCHIVE_EXTENSIONS",
    "ArchiveRefused",
    "CopyChanged",
    "Member",
    "OpenArchive",
    "copy_settled",
    "extract_member",
    "inspect",
    "is_archive",
]

ARCHIVE_EXTENSIONS = frozenset({".zip"})

MAX_MEMBERS = 10_000

MAX_TOTAL_BYTES = 32 * 1024**3

MAX_MEMBER_BYTES = 1024**3

MAX_RATIO = 200

_CHUNK = 1 << 20

COPY_CHUNK = 4 * 1024 * 1024

PART_SUFFIX = ".part"

_PLACE_TRIES = 3


class ArchiveRefused(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Member:
    path: str
    size_bytes: int

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


def is_archive(path: Path) -> bool:
    return path.suffix.lower() in ARCHIVE_EXTENSIONS


def inspect(archive: Path, *, wanted: frozenset[str]) -> list[Member]:
    try:
        with zipfile.ZipFile(system_path(archive)) as opened:
            entries = opened.infolist()
    except (zipfile.BadZipFile, OSError) as broken:
        raise ArchiveRefused("this .zip file is damaged or isn't a .zip file") from broken

    if len(entries) > MAX_MEMBERS:
        raise ArchiveRefused(
            f"this .zip file has {len(entries)} files, which is more than Sift can import from"
            " one .zip file"
        )

    packed = 0
    unpacked = 0
    found: list[Member] = []
    for entry in entries:
        if entry.flag_bits & 0x1:
            raise ArchiveRefused("this .zip file needs a password, so Sift can't open it")
        if entry.file_size > MAX_MEMBER_BYTES:
            raise ArchiveRefused(
                f"{entry.filename}, inside this .zip file, is too big for Sift to import"
            )
        packed += entry.compress_size
        unpacked += entry.file_size
        if unpacked > MAX_TOTAL_BYTES:
            raise ArchiveRefused("this .zip file is too large for Sift to extract")
        if entry.is_dir():
            continue
        name = _safe_name(entry.filename, archive)
        if _extension_of(name) in wanted:
            found.append(Member(path=name, size_bytes=entry.file_size))

    if packed > 0 and unpacked / packed > MAX_RATIO:
        raise ArchiveRefused(
            "this .zip file is much larger once extracted than it should be, so Sift didn't open it"
        )

    return found


def _cache_place(destination: Path, cache_dir: Path) -> Path:
    for attempt in range(1, _PLACE_TRIES + 1):
        try:
            os.makedirs(system_path(destination.parent), exist_ok=True)
            return confine(cache_dir, destination)
        except (PathEscape, OSError) as failed:
            going = not isinstance(failed, PathEscape) or isinstance(failed.__cause__, OSError)
            if not going or attempt == _PLACE_TRIES:
                raise ArchiveRefused("that isn't a location inside the cache") from failed
    raise AssertionError("unreachable")  # pragma: no cover


def _part_of(target: Path) -> Path:
    return target.with_name(f"{target.name}.{uuid.uuid4().hex}{PART_SUFFIX}")


class OpenArchive:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._zip: zipfile.ZipFile | None = None

    def zip(self) -> zipfile.ZipFile:
        if self._zip is None:
            self._zip = zipfile.ZipFile(system_path(self.path))
        return self._zip

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()
            self._zip = None


def _unwatched() -> None: ...


def extract_member(
    archive: Path,
    member: str,
    destination: Path,
    *,
    cache_dir: Path,
    opened: OpenArchive | None = None,
    moved: Callable[[], object] = _unwatched,
) -> int:
    _safe_name(member, archive)
    target = _cache_place(destination, cache_dir)
    part = _part_of(target)
    written = 0
    try:
        with contextlib.ExitStack() as closing:
            if opened is None:
                zipped = closing.enter_context(zipfile.ZipFile(system_path(archive)))
            else:
                zipped = opened.zip()
            declared = zipped.getinfo(member).file_size
            with zipped.open(member) as inside, open_whole(part, "wb") as out:
                for chunk in iter(lambda: inside.read(_CHUNK), b""):
                    moved()
                    written += len(chunk)
                    if written > MAX_MEMBER_BYTES:
                        raise ArchiveRefused("this file is larger than the .zip file says it is")
                    out.write(chunk)
        if written != declared:
            raise ArchiveRefused("this file isn't the size the .zip file says it is")
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.replace(system_path(part), system_path(target))
    except (KeyError, zipfile.BadZipFile, OSError) as broken:
        with suppress(FileNotFoundError):
            os.unlink(system_path(part))  # nosemgrep: sift-no-file-removal-outside-delete-trash
        raise ArchiveRefused("Sift couldn't extract this file from the .zip file") from broken
    except ArchiveRefused:
        with suppress(FileNotFoundError):
            os.unlink(system_path(part))  # nosemgrep: sift-no-file-removal-outside-delete-trash
        raise
    return written


class CopyChanged(OSError):
    pass


def copy_settled(
    source: Path, destination: Path, *, size: int, moved: Callable[[], object] = _unwatched
) -> int:
    # quirk: Opening a named pipe waits for a writer for ever unless it is opened non-blocking
    fd = os.open(system_path(source), os.O_RDONLY | O_NONBLOCK | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise CopyChanged(f"{source.name} is not a regular file")
        if before.st_size != size:
            raise CopyChanged(f"{source.name} changed since it was listed")
        part = _part_of(destination)
        copied = 0
        try:
            with open_whole(part, "wb") as out:
                while copied < size:
                    chunk = handle.read(min(COPY_CHUNK, size - copied))
                    if not chunk:
                        break
                    moved()
                    out.write(chunk)
                    copied += len(chunk)
            after = os.fstat(handle.fileno())
            if (
                copied != size
                or after.st_size != before.st_size
                or after.st_mtime_ns != before.st_mtime_ns
            ):
                raise CopyChanged(f"{source.name} is still being written to")
            # nosemgrep: sift-no-file-removal-outside-delete-trash
            os.replace(system_path(part), system_path(destination))
        except BaseException:
            with suppress(FileNotFoundError):
                os.unlink(system_path(part))  # nosemgrep: sift-no-file-removal-outside-delete-trash
            raise
    return copied


def _safe_name(raw: str, archive: Path) -> str:
    name = raw.replace("\\", "/")
    if name.startswith("/") or ":" in name.split("/")[0]:
        raise ArchiveRefused(f"{archive.name} names a file outside itself")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ArchiveRefused(f"{archive.name} names a file outside itself")
    if not parts:
        raise ArchiveRefused(f"{archive.name} holds a file with no name")
    return "/".join(parts)


def _extension_of(name: str) -> str:
    _, dot, extension = name.rpartition(".")
    return f".{extension.lower()}" if dot else ""
