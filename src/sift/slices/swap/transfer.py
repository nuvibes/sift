# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import errno
import math
import os
import shutil
import struct
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from blake3 import blake3

from sift.kernel import lanes, media, places
from sift.kernel.config import Settings
from sift.kernel.ingress import ALLOWED_MEDIA, MediaType, classify, read_ends
from sift.kernel.long_paths import (
    drop_scratch,
    mode_of,
    open_whole,
    plain_path,
    read_bytes,
    stat_whole,
    system_path,
    system_tree,
    tool_path,
    write_bytes,
)
from sift.kernel.storage_waits import HeardPath, heard
from sift.kernel.subprocess import Priority
from sift.slices.swap.heif_strip import CannotStrip as CannotStrip
from sift.slices.swap.heif_strip import _boxes as _boxes
from sift.slices.swap.heif_strip import strip_heif as strip_heif

CHUNK_SIZE = 4 * 1024 * 1024

RECORD_EVERY = 64
RECORD_SECONDS = 5.0

MAX_RETRIES = 3

_PICTURE_CAP = 512 * 1024 * 1024

_MUXERS = {"mp4": "mp4", "mov": "mov", "mkv": "matroska", "webm": "webm"}

STRIP_FLAGS: tuple[str, ...] = (
    "-map",
    "0",
    "-map",
    "-0:d",
    "-map",
    "-0:t",
    "-c",
    "copy",
    "-map_metadata",
    "-1",
    "-map_metadata:s",
    "-1",
    "-map_chapters",
    "-1",
    "-fflags",
    "+bitexact",
)


class Changed(OSError):
    pass


class DiskFull(Exception):
    pass


_DISK_FULL_WINERRORS = frozenset({39, 112})


def is_disk_full(error: OSError) -> bool:
    return error.errno == errno.ENOSPC or getattr(error, "winerror", None) in _DISK_FULL_WINERRORS


def chunk_count(size: int, chunk_size: int = CHUNK_SIZE) -> int:
    if size < 0 or chunk_size <= 0:
        raise ValueError("a size is not negative and a chunk is not empty")
    return math.ceil(size / chunk_size)


def chunk_length(size: int, index: int, chunk_size: int = CHUNK_SIZE) -> int:
    if not 0 <= index < chunk_count(size, chunk_size):
        raise ValueError("no such chunk")
    return min(chunk_size, size - index * chunk_size)


def missing(done: Iterable[int], count: int) -> list[int]:
    have = set(done)
    return [index for index in range(count) if index not in have]


def chunk_digest(data: bytes) -> bytes:
    return blake3(data).digest()


def digest_file(path: Path) -> str:
    hasher = blake3()
    with open_whole(path, "rb") as handle:
        while block := handle.read(CHUNK_SIZE):
            hasher.update(block)
    return hasher.hexdigest()


async def heard_digest(path: Path) -> str:
    return await heard(path, lambda waited: digest_file(HeardPath(path, waited)))


def read_chunk(path: Path, index: int, size: int, chunk_size: int = CHUNK_SIZE) -> bytes:
    length = chunk_length(size, index, chunk_size)
    with open_whole(path, "rb") as handle:
        handle.seek(index * chunk_size)
        data = handle.read(length)
    if len(data) != length:
        raise OSError("the stripped file is shorter than it was")
    return data


def write_chunk(path: Path, index: int, data: bytes, chunk_size: int = CHUNK_SIZE) -> None:
    os.makedirs(system_path(path.parent), exist_ok=True)
    fd = os.open(system_path(path), os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o666)
    with os.fdopen(fd, "r+b") as handle:
        handle.seek(index * chunk_size)
        handle.write(data)


def sync_file(path: Path) -> None:
    try:
        fd = os.open(system_path(path), os.O_RDWR | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


ROOM_TO_SPARE = 256 * 1024**2


@dataclass(frozen=True, slots=True)
class Room:
    needed: int
    free: int
    landed: bool

    @property
    def fits(self) -> bool:
        return self.free >= self.needed


def _drive(place: Path) -> tuple[Path, int]:
    probe = place
    while mode_of(probe) is None and probe.parent != probe:
        probe = probe.parent
    return probe, os.stat(system_path(probe)).st_dev


def room_for(sizes: Iterable[int], *, staging: Path, landed: Path, at_once: int) -> Room:
    sized = sorted((max(0, size) for size in sizes), reverse=True)
    whole, together = sum(sized), sum(sized[: max(1, at_once)])
    staged_at, staged_on = _drive(staging)
    landed_at, landed_on = _drive(landed)
    if staged_on == landed_on:
        needs = [(landed_at, whole + 3 * together, True)]
    else:
        needs = [(staged_at, whole + 2 * together, False), (landed_at, whole, True)]
    rooms = [
        Room(need + ROOM_TO_SPARE, shutil.disk_usage(system_path(at)).free, on_library)
        for at, need, on_library in needs
    ]
    return min(rooms, key=lambda room: room.free - room.needed)


def staged_path(root: Path, session_id: str, file_key: str) -> Path:
    return root / session_id / (blake3(file_key.encode("utf-8")).hexdigest()[:32] + ".part")


@dataclass(frozen=True, slots=True)
class Prepared:
    path: Path
    size: int
    digest: str | None = None
    copy: bool = True
    stamp: tuple[int, int] | None = None


def _segment_ok(marker: int, payload: bytes) -> bool:
    if marker == 0xE0:
        return payload.startswith((b"JFIF\x00", b"JFXX\x00"))
    if marker == 0xE2:
        return payload.startswith(b"ICC_PROFILE\x00")
    if marker == 0xEE:
        return payload.startswith(b"Adobe")
    return False


def _orientation(exif: bytes) -> int | None:
    if not exif.startswith(b"Exif\x00\x00") or len(exif) < 14:
        return None
    tiff = exif[6:]
    order = tiff[:2]
    if order == b"II":
        end = "<"
    elif order == b"MM":
        end = ">"
    else:
        return None
    try:
        (offset,) = struct.unpack(end + "I", tiff[4:8])
        (entries,) = struct.unpack(end + "H", tiff[offset : offset + 2])
        for n in range(entries):
            at = offset + 2 + n * 12
            tag, kind, count = struct.unpack(end + "HHI", tiff[at : at + 8])
            if tag == 0x0112 and kind == 3 and count == 1:
                (value,) = struct.unpack(end + "H", tiff[at + 8 : at + 10])
                return value if 1 <= value <= 8 else None
    except struct.error:
        return None
    return None


def _orientation_only(value: int) -> bytes:
    tiff = b"MM\x00\x2a" + struct.pack(">I", 8) + struct.pack(">H", 1)
    tiff += struct.pack(">HHIHH", 0x0112, 3, 1, value, 0) + struct.pack(">I", 0)
    payload = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def strip_jpeg(data: bytes) -> bytes:
    if data[:2] != b"\xff\xd8":
        raise CannotStrip("not a JPEG")
    out = bytearray(b"\xff\xd8")
    size = len(data)
    at = 2
    orientation: int | None = None
    placed = False
    while at < size:
        found_marker = _next_marker(data, at, size)
        if found_marker is None:
            break
        marker, at = found_marker
        if marker == 0xD9:
            out += b"\xff\xd9"
            return bytes(out)
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            out += bytes((0xFF, marker))
            continue
        if at + 2 > size:
            break
        (length,) = struct.unpack(">H", data[at : at + 2])
        end = at + length
        if length < 2 or end > size:
            raise CannotStrip("a JPEG segment runs past the file")
        payload = data[at + 2 : end]
        orientation, placed = _keep_segment(
            out, marker, data[at:end], payload, orientation=orientation, placed=placed
        )
        at = end
        if marker == 0xDA:
            found = _end_of_scan(data, at, size)
            out += data[at:found]
            at = found
    raise CannotStrip("a JPEG has no end")


def _next_marker(data: bytes, at: int, size: int) -> tuple[int, int] | None:
    if data[at] != 0xFF:
        raise CannotStrip("a JPEG segment did not start where it should")
    while at < size and data[at] == 0xFF:
        at += 1
    if at >= size:
        return None
    marker = data[at]
    at += 1
    return marker, at


def _keep_segment(
    out: bytearray,
    marker: int,
    segment: bytes,
    payload: bytes,
    *,
    orientation: int | None,
    placed: bool,
) -> tuple[int | None, bool]:
    if 0xE0 <= marker <= 0xEF:
        if marker == 0xE1 and orientation is None:
            orientation = _orientation(payload)
        if _segment_ok(marker, payload):
            out += bytes((0xFF, marker)) + segment
    elif marker != 0xFE:
        if not placed and orientation is not None and orientation != 1:
            out += _orientation_only(orientation)
        placed = True
        out += bytes((0xFF, marker)) + segment
    return orientation, placed


def _end_of_scan(data: bytes, at: int, size: int) -> int:
    scan = at
    while True:
        found = data.find(b"\xff", scan)
        if found < 0 or found + 1 >= size:
            raise CannotStrip("a JPEG ends inside its picture")
        following = data[found + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7:
            scan = found + 2
            continue
        if following == 0xFF:
            scan = found + 1
            continue
        return found


_PNG_KEEP = frozenset(
    {
        b"IHDR",
        b"PLTE",
        b"IDAT",
        b"IEND",
        b"tRNS",
        b"cHRM",
        b"gAMA",
        b"iCCP",
        b"sBIT",
        b"sRGB",
        b"cICP",
        b"mDCV",
        b"cLLI",
        b"bKGD",
        b"pHYs",
        b"acTL",
        b"fcTL",
        b"fdAT",
    }
)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def strip_png(data: bytes) -> bytes:
    if not data.startswith(_PNG_SIGNATURE):
        raise CannotStrip("not a PNG")
    out = bytearray(_PNG_SIGNATURE)
    at = len(_PNG_SIGNATURE)
    while at + 12 <= len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind = data[at + 4 : at + 8]
        end = at + 12 + length
        if end > len(data):
            break
        if kind in _PNG_KEEP:
            out += data[at:end]
        at = end
        if kind == b"IEND":
            return bytes(out)
    raise CannotStrip("a PNG has no end")


_WEBP_KEEP = frozenset({b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"})
_VP8X_EXIF = 0x08
_VP8X_XMP = 0x04


def strip_webp(data: bytes) -> bytes:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise CannotStrip("not a WebP")
    body = bytearray()
    at = 12
    while at + 8 <= len(data):
        kind = data[at : at + 4]
        (length,) = struct.unpack("<I", data[at + 4 : at + 8])
        end = at + 8 + length + (length & 1)
        if at + 8 + length > len(data):
            raise CannotStrip("a WebP chunk runs past the file")
        chunk = bytearray(data[at : min(end, len(data))])
        if len(chunk) < end - at:
            chunk += b"\x00" * (end - at - len(chunk))
        if kind == b"VP8X" and length >= 1:
            chunk[8] &= ~(_VP8X_EXIF | _VP8X_XMP) & 0xFF
        if kind in _WEBP_KEEP:
            body += chunk
        at = end
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + bytes(body)


_GIF_LOOPS = (b"NETSCAPE2.0", b"ANIMEXTS1.0")


def _gif_blocks(data: bytes, at: int) -> int:
    while True:
        if at >= len(data):
            raise CannotStrip("a GIF ends inside a block")
        length = data[at]
        at += 1 + length
        if length == 0:
            return at


def strip_gif(data: bytes) -> bytes:
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 13:
        raise CannotStrip("not a GIF")
    flags = data[10]
    at = 13 + (3 * (2 ** ((flags & 0x07) + 1)) if flags & 0x80 else 0)
    out = bytearray(data[:at])
    while at < len(data):
        introducer = data[at]
        if introducer == 0x3B:
            out += b"\x3b"
            return bytes(out)
        if introducer == 0x2C:
            if at + 10 > len(data):
                break
            local = data[at + 9]
            start = at
            at += 10 + (3 * (2 ** ((local & 0x07) + 1)) if local & 0x80 else 0)
            at = _gif_blocks(data, at + 1)
            out += data[start:at]
            continue
        if introducer == 0x21 and at + 1 < len(data):
            label = data[at + 1]
            start = at
            end = _gif_blocks(data, at + 2)
            keep = label == 0xF9
            if label == 0xFF and at + 3 < len(data) and data[at + 2] == 11:
                keep = data[at + 3 : at + 14] in _GIF_LOOPS
            if keep:
                out += data[start:end]
            at = end
            continue
        raise CannotStrip("a GIF block is not one Sift can read")
    raise CannotStrip("a GIF has no end")


_PICTURE_STRIPS = {
    "jpeg": strip_jpeg,
    "png": strip_png,
    "webp": strip_webp,
    "webp-animated": strip_webp,
    "gif": strip_gif,
    "heic": strip_heif,
    "avif": strip_heif,
    "heic-sequence": strip_heif,
    "avif-sequence": strip_heif,
}


def _kind_of(source: Path) -> MediaType:
    head, tail, _size = read_ends(source)
    found = classify(head, tail)
    if not isinstance(found, MediaType):
        raise CannotStrip("this file is not one Sift sends")
    return found


def _strip_picture(source: Path, destination: Path, name: str) -> None:
    if stat_whole(source).st_size > _PICTURE_CAP:
        raise CannotStrip("this picture is too large to strip")
    stripped = _PICTURE_STRIPS[name](read_bytes(source))
    write_bytes(destination, stripped)


_STRIP_GROWTH = 16 * 1024 * 1024


def _strip_limit(size: int) -> int:
    return size + size // 20 + _STRIP_GROWTH


def strip_argv(
    settings: Settings, source: Path, destination: Path, muxer: str, limit: int
) -> list[str]:
    return [
        settings.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-i",
        tool_path(source),
        *STRIP_FLAGS,
        "-fs",
        str(limit),
        "-f",
        muxer,
        tool_path(destination),
    ]


OWN_SUFFIXES = (".strip", ".part")


def remove(path: Path) -> None:
    if path.suffix not in OWN_SUFFIXES:
        raise ValueError("not a file a swap wrote")
    drop_scratch(path)


def _begin(source: Path, workdir: Path) -> tuple[MediaType, Path, int]:
    os.makedirs(system_path(workdir), exist_ok=True)
    kind = _kind_of(source)
    handle, name = tempfile.mkstemp(dir=system_tree(workdir), suffix=".strip")
    os.close(handle)
    return kind, Path(plain_path(name)), stat_whole(source).st_size


def _measure(path: Path) -> int:
    return stat_whole(path).st_size


STRIPPED = frozenset({*_PICTURE_STRIPS, *_MUXERS})

NEVER_SENT_MIMES = frozenset(
    media.mime for media in ALLOWED_MEDIA if media.name not in STRIPPED
) - frozenset(media.mime for media in ALLOWED_MEDIA if media.name in STRIPPED)


async def strip(source: Path, workdir: Path, *, settings: Settings) -> Path:
    kind, destination, size = await asyncio.to_thread(_begin, source, workdir)
    try:
        if kind.name in _PICTURE_STRIPS:
            async with lanes.whole_file(source):
                await lanes.read(source, partial(_strip_picture, source, destination, kind.name))
        elif kind.name in _MUXERS:
            limit = _strip_limit(size)
            try:
                async with lanes.whole_file(source):
                    await media.run(
                        strip_argv(settings, source, destination, _MUXERS[kind.name], limit),
                        time_limit=120.0 + size / (10 * 1024 * 1024),
                        priority=Priority.BACKGROUND,
                        reads=source,
                    )
            except media.FFmpegError as error:
                raise CannotStrip("the stream copy failed") from error
            # quirk: ffmpeg ends cleanly when it reaches its size limit, with the copy cut short
            if await asyncio.to_thread(_measure, destination) >= limit:
                raise CannotStrip("this video unpacks to far more than its size")
        else:
            raise CannotStrip(
                "Sift can't remove this file's GPS location without changing the file"
            )
        if await asyncio.to_thread(_holds_a_place, destination):
            raise CannotStrip("a location is still in this file after its details were removed")
    except BaseException:
        await asyncio.to_thread(remove, destination)
        raise
    return destination


def _holds_a_place(path: Path) -> bool:
    try:
        return places.places_in(path) > 0
    except places.CannotRemovePlaces:
        return True


def _look(source: Path) -> tuple[bool, tuple[int, int]]:
    _kind_of(source)
    try:
        placed = places.places_in(source) > 0
    except places.CannotRemovePlaces:
        placed = True
    return not placed, _stamp(source)


def _stamp(path: Path) -> tuple[int, int]:
    info = stat_whole(path)
    return info.st_size, info.st_mtime_ns


async def _digest_original(source: Path, stamp: tuple[int, int]) -> str:
    hasher = blake3()
    size = stamp[0]
    for index in range(chunk_count(size)):
        block = await lanes.read(source, partial(read_original_chunk, source, index, stamp))
        hasher.update(block)
    return hasher.hexdigest()


def read_original_chunk(path: Path, index: int, stamp: tuple[int, int]) -> bytes:
    if _stamp(path) != stamp:
        raise Changed("the file changed since it was measured for sending")
    return read_chunk(path, index, stamp[0])


async def read_ready_chunk(ready: Prepared, index: int) -> bytes:
    if ready.copy or ready.stamp is None:
        return await lanes.read(ready.path, partial(read_chunk, ready.path, index, ready.size))
    return await lanes.read(
        ready.path, partial(read_original_chunk, ready.path, index, ready.stamp)
    )


async def prepare(source: Path, workdir: Path, *, settings: Settings) -> Prepared:
    as_it_is, stamp = await lanes.read(source, partial(_look, source))
    if as_it_is:
        return Prepared(path=source, size=stamp[0], copy=False, stamp=stamp)
    path = await strip(source, workdir, settings=settings)
    try:
        size = await asyncio.to_thread(_measure, path)
    except BaseException:
        await asyncio.to_thread(remove, path)
        raise
    return Prepared(path=path, size=size, stamp=stamp)


async def with_digest(ready: Prepared) -> Prepared:
    if ready.copy or ready.stamp is None:
        digest = await heard_digest(ready.path)
    else:
        digest = await _digest_original(ready.path, ready.stamp)
    return replace(ready, digest=digest)


def strip_limit(size: int) -> int:
    return _strip_limit(size)
