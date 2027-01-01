# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: A browser turns a JPEG by its first Exif block and ffmpeg by the last one that has a turn

from __future__ import annotations

import asyncio
import os
import shutil
import struct
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import lanes, places
from sift.kernel.config import Settings
from sift.kernel.content import Asset, ContentStore, DerivativeKind
from sift.kernel.log import get_logger
from sift.kernel.long_paths import open_whole, system_path, write_bytes

if TYPE_CHECKING:
    from sift.kernel.media import Source

log = get_logger(__name__)

COPY_EXTENSION = "jpg"

HEAD_BYTES = 256 * 1024

_READ_HEADS: dict[str, bool] = {}
_HEADS_KEPT = 4096

_EXIF = b"Exif\x00\x00"
_ORIENTATION = 0x0112
_SHORT = 3


def needs_a_look(asset: Asset) -> bool:
    return looked_at(asset.mime, asset.media_type)


def looked_at(mime: str | None, media_type: str) -> bool:
    return mime == "image/jpeg" and media_type == "image"


def _segments(head: bytes) -> list[tuple[int, int, int]]:
    found: list[tuple[int, int, int]] = []
    if head[:2] != b"\xff\xd8":
        return found
    at = 2
    while at + 4 <= len(head) and head[at] == 0xFF:
        marker = head[at + 1]
        if marker in (0xD9, 0xDA) or 0xD0 <= marker <= 0xD7 or marker in (0x01, 0xFF):
            break
        end = at + 2 + struct.unpack(">H", head[at + 2 : at + 4])[0]
        if end > len(head):
            break
        found.append((marker, at, end))
        at = end
    return found


def _turn_of(block: bytes) -> int | None:
    tiff = block[len(_EXIF) :]
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if order is None or len(tiff) < 8:
        return None
    first = struct.unpack(order + "I", tiff[4:8])[0]
    if first + 2 > len(tiff):
        return None
    count = struct.unpack(order + "H", tiff[first : first + 2])[0]
    for index in range(count):
        entry = tiff[first + 2 + 12 * index : first + 14 + 12 * index]
        if len(entry) < 12:
            return None
        tag, kind, many = struct.unpack(order + "HHI", entry[:8])
        if tag == _ORIENTATION and kind == _SHORT and many == 1:
            return int(struct.unpack(order + "H", entry[8:10])[0])
    return None


def _exif_blocks(head: bytes) -> list[tuple[int, int]]:
    return [
        (start, end)
        for marker, start, end in _segments(head)
        if marker == 0xE1 and head[start + 4 : start + 4 + len(_EXIF)] == _EXIF
    ]


def turns(head: bytes) -> tuple[int, int]:
    blocks = [_turn_of(head[start + 4 : end]) for start, end in _exif_blocks(head)]
    browser = (blocks[0] if blocks else None) or 1
    ffmpeg = next((turn for turn in reversed(blocks) if turn is not None), None) or 1
    return browser, ffmpeg


def drawn_apart(path: Path) -> bool:
    with open_whole(path, "rb") as source:
        return drawn_apart_in(source.read(HEAD_BYTES))


def drawn_apart_in(head: bytes) -> bool:
    browser, ffmpeg = turns(head)
    return browser != ffmpeg


def as_the_browser_reads(data: bytes) -> bytes:
    later = _exif_blocks(data[:HEAD_BYTES])[1:]
    kept = bytearray()
    at = 0
    for start, end in later:
        kept += data[at:start]
        at = end
    return bytes(kept + data[at:])


async def as_the_browser_draws(
    store: ContentStore, source: Source, *, settings: Settings
) -> Path | None:
    if not needs_a_look(source.asset):
        return None
    apart = source.asset.turn_apart
    if apart is None:
        apart = _READ_HEADS.get(source.asset.identity)
    if apart is None:
        apart = drawn_apart_in(await _read_in_lane(source.path, HEAD_BYTES))
        if len(_READ_HEADS) >= _HEADS_KEPT:
            _READ_HEADS.pop(next(iter(_READ_HEADS)))
        _READ_HEADS[source.asset.identity] = apart
    if not apart:
        return None
    return await readable_copy(store, source.asset, source.path, settings=settings)


async def readable_copy(
    store: ContentStore, asset: Asset, original: Path, *, settings: Settings
) -> Path:
    for existing in await store.derivatives(asset.id):
        if existing.kind is DerivativeKind.RENDITION:
            if (on_disk := await store.derivative_at(existing.rel_cache_path)) is not None:
                return on_disk
            break

    with tempfile.TemporaryDirectory(prefix="sift-turn-") as workspace:
        built = Path(workspace) / f"turned.{COPY_EXTENSION}"
        size = await asyncio.to_thread(_write, await _read_in_lane(original), built)
        derivative = await store.add_derivative(
            asset.id, DerivativeKind.RENDITION, extension=COPY_EXTENSION, size_bytes=size
        )
        destination = settings.cache_dir / derivative.rel_cache_path
        await asyncio.to_thread(_place, built, destination)

    log.info("jpeg_turn.readable_copy", asset_id=asset.id)
    return destination


async def _read_in_lane(path: Path, limit: int = -1) -> bytes:

    def read() -> bytes:
        with open_whole(path, "rb") as source:
            return source.read(limit)

    data = await lanes.read(path, read)
    lanes.note_read(path, len(data))
    return data


def _write(data: bytes, built: Path) -> int:
    copy = as_the_browser_reads(data)
    try:
        copy = places.without_places(copy) or copy
    except places.CannotRemovePlaces:
        log.info("jpeg_turn.place_kept", reason="unreadable")
    write_bytes(built, copy)
    return len(copy)


def _place(built: Path, destination: Path) -> None:
    os.makedirs(system_path(destination.parent), exist_ok=True)
    shutil.move(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        system_path(built), system_path(destination)
    )
