# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import stat
import struct
from collections.abc import Callable
from pathlib import Path

from blake3 import blake3

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.ingress import IngressResult
from sift.kernel.landing import register_landing
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import system_path
from sift.kernel.paths import O_NONBLOCK

log = get_logger(__name__)

CHUNK_BYTES = 4 * 1024 * 1024

# quirk: A file cut short while it is mapped into memory kills the process with SIGBUS
_THREADS = 1


class FileStillChanging(Exception):
    pass


def _unwatched() -> None: ...


def _digest_settled(
    path: Path, expected_size: int, moved: Callable[[], object] = _unwatched
) -> str:
    fd = os.open(system_path(path), os.O_RDONLY | O_NONBLOCK)
    before = os.fstat(fd)

    if not stat.S_ISREG(before.st_mode):
        os.close(fd)
        raise FileStillChanging(f"{path.name} is not a regular file")

    if before.st_size != expected_size:
        os.close(fd)
        raise FileStillChanging(
            f"{path.name} was {expected_size} bytes when it was checked and is {before.st_size} now"
        )

    hasher = blake3(max_threads=_THREADS)
    read = 0

    with os.fdopen(fd, "rb") as handle:
        while read < expected_size:
            chunk = handle.read(min(CHUNK_BYTES, expected_size - read))
            if not chunk:
                break
            moved()
            hasher.update(chunk)
            read += len(chunk)
        after = os.fstat(fd)

    if (
        read != expected_size
        or after.st_size != before.st_size
        or after.st_mtime_ns != before.st_mtime_ns
    ):
        raise FileStillChanging(f"{path.name} is still being written to")

    return hasher.hexdigest()


IDENTITY_VERSION = b"sift-identity-v1"

IDENTITY_END_BYTES = 1024 * 1024

IDENTITY_SAMPLES = 12
IDENTITY_SAMPLE_BYTES = 128 * 1024

IDENTITY_WHOLE_BELOW = 2 * IDENTITY_END_BYTES + IDENTITY_SAMPLES * IDENTITY_SAMPLE_BYTES


def identity_ranges(size: int) -> list[tuple[int, int]]:
    if size <= IDENTITY_WHOLE_BELOW:
        return [(0, size)]
    middle_start = IDENTITY_END_BYTES
    middle_end = size - IDENTITY_END_BYTES
    room = middle_end - middle_start - IDENTITY_SAMPLE_BYTES
    ranges = [(0, IDENTITY_END_BYTES)]
    for index in range(IDENTITY_SAMPLES):
        ranges.append(
            (middle_start + room * index // (IDENTITY_SAMPLES - 1), IDENTITY_SAMPLE_BYTES)
        )
    ranges.append((middle_end, IDENTITY_END_BYTES))
    return ranges


def _identity_settled(
    path: Path, expected_size: int, moved: Callable[[], object] = _unwatched
) -> str:
    fd = os.open(system_path(path), os.O_RDONLY | O_NONBLOCK)
    before = os.fstat(fd)

    if not stat.S_ISREG(before.st_mode):
        os.close(fd)
        raise FileStillChanging(f"{path.name} is not a regular file")

    if before.st_size != expected_size:
        os.close(fd)
        raise FileStillChanging(
            f"{path.name} was {expected_size} bytes when it was checked and is {before.st_size} now"
        )

    hasher = blake3(max_threads=_THREADS)
    hasher.update(IDENTITY_VERSION)
    hasher.update(struct.pack("<Q", expected_size))

    with os.fdopen(fd, "rb") as handle:
        for offset, length in identity_ranges(expected_size):
            handle.seek(offset)
            read = 0
            while read < length:
                chunk = handle.read(min(CHUNK_BYTES, length - read))
                if not chunk:
                    raise FileStillChanging(f"{path.name} is still being written to")
                moved()
                hasher.update(chunk)
                read += len(chunk)
        after = os.fstat(fd)

    if after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns:
        raise FileStillChanging(f"{path.name} is still being written to")

    return hasher.hexdigest()


async def identity_file(checked: IngressResult) -> str:
    with timing_hook("content.identity", file_size=checked.size, file_type=checked.media.name):
        return await lanes.read_moving(
            checked.path, lambda moved: _identity_settled(checked.path, checked.size, moved)
        )


async def hash_file(checked: IngressResult) -> str:
    with timing_hook("content.hash", file_size=checked.size, file_type=checked.media.name):
        return await lanes.read_moving(
            checked.path, lambda moved: _digest_settled(checked.path, checked.size, moved)
        )


CACHE_DIGEST_CHARS = 16


def _digest_cache_file(path: Path) -> str | None:
    try:
        fd = os.open(system_path(path), os.O_RDONLY | O_NONBLOCK)
    except OSError:
        return None

    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None

    hasher = blake3(max_threads=_THREADS)
    try:
        with os.fdopen(fd, "rb") as handle:
            while chunk := handle.read(CHUNK_BYTES):
                hasher.update(chunk)
    except OSError:
        return None
    return hasher.hexdigest()[:CACHE_DIGEST_CHARS]


async def digest_cache_file(path: Path) -> str | None:
    with timing_hook("content.cache_digest"):
        return await asyncio.to_thread(_digest_cache_file, path)


OSHASH_CHUNK = 64 * 1024


def oshash(head: bytes, tail: bytes, size: int) -> str:
    if size <= 8:
        raise ValueError("a file of eight bytes or fewer has no oshash")
    if len(head) % 8 or len(tail) % 8:
        raise ValueError("each end must be a whole number of 8-byte words")

    total = size
    for buffer in (head, tail):
        for at in range(0, len(buffer), 8):
            total += struct.unpack_from("<Q", buffer, at)[0]
    return f"{total & 0xFFFFFFFFFFFFFFFF:016x}"


def _read_both_ends(path: Path) -> str | None:
    with open(system_path(path), "rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        if size <= 8:
            return None
        chunk = OSHASH_CHUNK if size >= OSHASH_CHUNK else (size // 8) * 8
        head = handle.read(chunk)
        handle.seek(-chunk, os.SEEK_END)
        tail = handle.read(chunk)
    return oshash(head, tail, size)


async def oshash_file(path: Path) -> str | None:
    with timing_hook("content.oshash"):
        return await lanes.read(path, lambda: _read_both_ends(path))


async def whole_digest_of(path: Path, expected_size: int) -> str:
    with timing_hook("content.whole_digest", file_size=expected_size):
        return await lanes.read_moving(
            path, lambda moved: _digest_settled(path, expected_size, moved)
        )


def fingerprint(text: str) -> str:
    return blake3(text.encode("utf-8")).hexdigest()[:8]


_RECORD_WHOLE_DIGEST = (
    "UPDATE assets SET whole_digest = ? WHERE identity = ? AND whole_digest IS NULL"
)


def _digest_of_whole(path: Path, moved: Callable[[], object]) -> str:
    return _digest_settled(path, os.stat(system_path(path)).st_size, moved)


async def record_whole_digest(database: Database, path: Path, identity: str) -> str:
    with timing_hook("content.whole_digest"):
        digest = await lanes.read_moving(path, lambda moved: _digest_of_whole(path, moved))
    async with database.write() as connection:
        await connection.execute(_RECORD_WHOLE_DIGEST, (digest, identity))
    return digest


class WholeDigestLanding:
    name = "whole-digest"

    def __init__(self, database: Database) -> None:
        self._database = database

    async def landed(
        self, path: Path, identity: str, settings: Settings, *, root_id: str | None = None
    ) -> None:
        digest = await record_whole_digest(self._database, path, identity)
        log.info("content.whole_digest.recorded", identity=identity, digest=digest[:16])


register_landing(WholeDigestLanding.name, WholeDigestLanding)
