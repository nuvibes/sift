# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
import os
import shutil
import struct
import zlib
from collections.abc import Callable
from contextlib import suppress
from itertools import pairwise
from pathlib import Path
from typing import Any, BinaryIO

from sift.kernel.ingress import MediaType, classify, read_ends
from sift.kernel.log import get_logger
from sift.kernel.long_paths import (
    open_whole,
    scratch_folder,
    stat_whole,
    system_path,
)
from sift.kernel.places_pictures import (
    PLACE_WORDS as PLACE_WORDS,
)
from sift.kernel.places_pictures import (
    _exif_splices,
    _gif,
    _jpeg,
    _jpeg_one,
    _picture,
    _png,
    _Splice,
    _u32,
    _uint,
    _Unreadable,
    _webp,
    _xmp_splices,
    names_a_place,
)

log = get_logger(__name__)

__all__ = [
    "PLACE_WORDS",
    "CannotRemovePlaces",
    "discard",
    "names_a_place",
    "places_in",
    "planned",
    "remove_places",
    "remove_places_from_own",
    "strip_places",
    "without_places",
]


def strip_places(payload: Any) -> Any:
    if isinstance(payload, dict):
        return {
            key: strip_places(value)
            for key, value in payload.items()
            if not names_a_place(str(key))
        }
    if isinstance(payload, list):
        return [strip_places(one) for one in payload]
    return payload


class CannotRemovePlaces(Exception):
    pass


_READ_CAP = 512 * 1024 * 1024


class _Source:
    def __init__(self, handle: BinaryIO, size: int) -> None:
        self.handle = handle
        self.size = size

    def read(self, at: int, length: int) -> bytes:
        if at < 0 or length < 0 or at + length > self.size:
            raise _Unreadable("a structure runs past the end of the file")
        if length > _READ_CAP:
            raise _Unreadable("a structure is too large to examine")
        self.handle.seek(at)
        data = self.handle.read(length)
        if len(data) != length:
            raise _Unreadable("the file is shorter than it said")
        return data


_XMP_UUID = bytes.fromhex("be7acfcb97a942e89c71999491e3afac")
_CONTAINERS = frozenset({b"moov", b"trak", b"mdia", b"minf", b"udta", b"stbl", b"edts"})
_PLACE_BOXES = frozenset({b"\xa9xyz", b"loci"})
_POSITION_TRACKS = frozenset({b"gpmd", b"camm"})


def _boxes(data: bytes, start: int, end: int) -> list[tuple[int, int, int, bytes]]:
    found: list[tuple[int, int, int, bytes]] = []
    at = start
    while at + 8 <= end:
        size = _u32(data, at)
        kind = data[at + 4 : at + 8]
        header = 8
        if size == 1:
            size = _uint(data, at + 8, 8)
            header = 16
        elif size == 0:
            size = end - at
        if size < header or at + size > end:
            raise _Unreadable("a box runs past the one holding it")
        found.append((at, header, at + size, kind))
        at += size
    return found


def _emptied(at: int, header: int, end: int, base: int, data: bytes) -> _Splice:
    head = data[at : at + 4] + b"free" + data[at + 8 : at + header]
    return _Splice(base + at, base + end, head + bytes(end - at - header))


def _meta_children(data: bytes, at: int, header: int, end: int) -> int:
    first = at + header
    if first + 8 <= end and _u32(data, first) >= 8 and data[first + 4 : first + 8].isalpha():
        return first
    return first + 4


def _moov(data: bytes, base: int, start: int, end: int, reader: _Source) -> list[_Splice]:
    splices: list[_Splice] = []
    for at, header, stop, kind in _boxes(data, start, end):
        body = at + header
        if kind in _PLACE_BOXES:
            splices.append(_emptied(at, header, stop, base, data))
        elif kind == b"XMP_":
            splices += _xmp_splices(data[body:stop], base + body)
        elif kind == b"uuid" and data[body : body + 16] == _XMP_UUID:
            splices += _xmp_splices(data[body + 16 : stop], base + body + 16)
        elif kind == b"meta":
            splices += _quicktime_meta(data, base, at, header, stop)
        elif kind in _CONTAINERS:
            if kind == b"trak" and _is_position_track(data, body, stop):
                splices += _zeroed_samples(data, body, stop, reader)
            splices += _moov(data, base, body, stop, reader)
    return splices


def _quicktime_meta(data: bytes, base: int, at: int, header: int, end: int) -> list[_Splice]:
    children = _boxes(data, _meta_children(data, at, header, end), end)
    placed: set[int] = set()
    for one, head, stop, kind in children:
        if kind == b"keys":
            placed |= _place_keys(data[one + head : stop])
    splices: list[_Splice] = []
    for one, head, stop, kind in children:
        if kind != b"ilst":
            continue
        for item, item_head, item_stop, item_kind in _boxes(data, one + head, stop):
            index = int.from_bytes(item_kind, "big")
            if item_kind in _PLACE_BOXES or index in placed:
                splices.append(_emptied(item, item_head, item_stop, base, data))
            elif item_kind == b"covr":
                for inner, inner_head, inner_stop, inner_kind in _boxes(
                    data, item + item_head, item_stop
                ):
                    if inner_kind == b"data":
                        picture = inner + inner_head + 8
                        splices += _picture(data[picture:inner_stop], base + picture)
    return splices


def _place_keys(keys: bytes) -> set[int]:
    count = _u32(keys, 4)
    at = 8
    placed: set[int] = set()
    for index in range(1, count + 1):
        size = _u32(keys, at)
        if size < 8 or at + size > len(keys):
            raise _Unreadable("a metadata key runs past its table")
        if names_a_place(keys[at + 8 : at + size].decode("utf-8", "replace")):
            placed.add(index)
        at += size
    return placed


def _find(data: bytes, start: int, end: int, path: tuple[bytes, ...]) -> tuple[int, int] | None:
    for at, header, stop, kind in _boxes(data, start, end):
        if kind == path[0]:
            if len(path) == 1:
                return at + header, stop
            return _find(data, at + header, stop, path[1:])
    return None


def _is_position_track(data: bytes, start: int, end: int) -> bool:
    described = _find(data, start, end, (b"mdia", b"minf", b"stbl", b"stsd"))
    if described is None or described[1] - described[0] < 16:
        return False
    body, stop = described
    entry = data[body + 12 : body + 16]
    if entry in _POSITION_TRACKS:
        return True
    return entry == b"mebx" and names_a_place(data[body:stop].decode("latin-1"))


def _zeroed_samples(data: bytes, start: int, end: int, reader: _Source) -> list[_Splice]:
    table = _find(data, start, end, (b"mdia", b"minf", b"stbl"))
    if table is None:  # pragma: no cover
        raise _Unreadable("a track has no sample table")
    boxes = {kind: (at + header, stop) for at, header, stop, kind in _boxes(data, *table)}
    if b"stsz" not in boxes or b"stsc" not in boxes:
        raise _Unreadable("a track's sample table is not one Sift can read")
    body, _stop = boxes[b"stsz"]
    fixed, count = _u32(data, body + 4), _u32(data, body + 8)
    sizes = [fixed] * count if fixed else [_u32(data, body + 12 + 4 * n) for n in range(count)]
    body, _stop = boxes[b"stsc"]
    runs = [
        (_u32(data, body + 8 + 12 * n), _u32(data, body + 12 + 12 * n))
        for n in range(_u32(data, body + 4))
    ]
    if b"stco" in boxes:
        body, _stop = boxes[b"stco"]
        offsets = [_u32(data, body + 8 + 4 * n) for n in range(_u32(data, body + 4))]
    elif b"co64" in boxes:
        body, _stop = boxes[b"co64"]
        offsets = [_uint(data, body + 8 + 8 * n, 8) for n in range(_u32(data, body + 4))]
    else:
        raise _Unreadable("a track has no chunk offsets")
    splices: list[_Splice] = []
    sample = 0
    for chunk, offset in enumerate(offsets, start=1):
        per_chunk = next((n for first, n in reversed(runs) if first <= chunk), 0)
        length = sum(sizes[sample : sample + per_chunk])
        sample += per_chunk
        if length:
            if offset + length > reader.size:
                raise _Unreadable("a sample runs past the file")
            if reader.read(offset, length).strip(b"\x00"):
                splices.append(_Splice(offset, offset + length, bytes(length)))
    return splices


def _heif_items(payload: bytes) -> dict[int, bytes]:
    version = payload[0]
    count_size = 2 if version == 0 else 4
    items: dict[int, bytes] = {}
    for at, header, end, kind in _boxes(payload, 4 + count_size, len(payload)):
        if kind != b"infe":
            continue
        body = payload[at + header : end]
        infe_version = body[0] if body else 0
        if infe_version >= 2:
            id_size = 2 if infe_version == 2 else 4
            items[_uint(body, 4, id_size)] = body[4 + id_size + 2 : 4 + id_size + 6]
    return items


def _heif_extents(payload: bytes) -> dict[int, tuple[int, list[tuple[int, int]]]]:
    version = payload[0]
    offset_size, length_size = payload[4] >> 4, payload[4] & 0x0F
    base_size = payload[5] >> 4
    index_size = payload[5] & 0x0F if version in (1, 2) else 0
    id_size, count_size = (2, 2) if version < 2 else (4, 4)
    count = _uint(payload, 6, count_size)
    at = 6 + count_size
    found: dict[int, tuple[int, list[tuple[int, int]]]] = {}
    for _ in range(count):
        item = _uint(payload, at, id_size)
        at += id_size
        method = 0
        if version in (1, 2):
            method = _uint(payload, at, 2) & 0x0F
            at += 2
        at += 2
        base = _uint(payload, at, base_size)
        at += base_size
        extents = _uint(payload, at, 2)
        at += 2
        spans: list[tuple[int, int]] = []
        for _ in range(extents):
            at += index_size
            offset = _uint(payload, at, offset_size)
            at += offset_size
            length = _uint(payload, at, length_size)
            at += length_size
            spans.append((base + offset, length))
        found[item] = (method, spans)
    return found


def _heif_meta(reader: _Source, at: int, header: int, end: int) -> list[_Splice]:
    data = reader.read(at, end - at)
    children = {
        kind: (one, head, stop) for one, head, stop, kind in _boxes(data, header + 4, len(data))
    }
    if b"iinf" not in children or b"iloc" not in children:
        return []
    one, head, stop = children[b"iinf"]
    items = _heif_items(data[one + head : stop])
    one, head, stop = children[b"iloc"]
    extents = _heif_extents(data[one + head : stop])
    idat = children.get(b"idat")
    splices: list[_Splice] = []
    for item, kind in items.items():
        if kind not in (b"Exif", b"mime") or item not in extents:
            continue
        method, spans = extents[item]
        if method == 1:
            if idat is None:
                raise _Unreadable("a HEIF item is in an idat that is not there")
            spans = [(at + idat[0] + idat[1] + offset, length) for offset, length in spans]
        elif method != 0:
            continue
        if any(length == 0 for _offset, length in spans):
            raise _Unreadable("a HEIF metadata item runs to the end of the file")
        whole = b"".join(reader.read(offset, length) for offset, length in spans)
        if kind == b"Exif":
            skip = 4 + _u32(whole, 0)
            edits = _exif_splices(whole[skip:], skip)
        else:
            edits = _xmp_splices(whole, 0)
        splices += _spread(edits, whole, spans)
    return splices


def _spread(edits: list[_Splice], whole: bytes, spans: list[tuple[int, int]]) -> list[_Splice]:
    if not edits:
        return []
    rewritten = bytearray(whole)
    for one in edits:
        rewritten[one.start : one.end] = one.data
    splices: list[_Splice] = []
    at = 0
    for offset, length in spans:
        splices.append(_Splice(offset, offset + length, bytes(rewritten[at : at + length])))
        at += length
    return splices


def _isobmff(reader: _Source, *, trailing: bool = False) -> list[_Splice]:
    splices: list[_Splice] = []
    at = 0
    while at + 8 <= reader.size:
        head = reader.read(at, 8)
        size, kind = _u32(head, 0), head[4:8]
        header = 8
        if size == 1:
            size = _uint(reader.read(at + 8, 8), 0, 8)
            header = 16
        elif size == 0:
            size = reader.size - at
        if size < header or at + size > reader.size:
            if trailing:
                return splices
            raise _Unreadable("a box runs past the end of the file")
        if kind in (b"moov", b"udta"):
            splices += _moov(reader.read(at, size), at, 0, size, reader)
        elif kind == b"meta":
            splices += _heif_meta(reader, at, header, at + size)
        elif kind == b"uuid" and reader.read(at + header, 16) == _XMP_UUID:
            body = at + header + 16
            splices += _xmp_splices(reader.read(body, at + size - body), body)
        at += size
    return splices


_SEGMENT = 0x18538067
_CLUSTER = 0x1F43B675
_TAGS = 0x1254C367
_TAG = 0x7373
_SIMPLE_TAG = 0x67C8
_TAG_NAME = 0x45A3
_ATTACHMENTS = 0x1941A469
_ATTACHED_FILE = 0x61A7
_FILE_DATA = 0x465C
_CRC32 = 0xBF
_VOID = 0xEC
_TOP_LEVEL = frozenset(
    {0x114D9B74, 0x1549A966, 0x1654AE6B, _CLUSTER, 0x1C53BB6B, _ATTACHMENTS, 0x1043A770, _TAGS}
)
_UNKNOWN = -1


def _vint(data: bytes, at: int, *, keep_marker: bool) -> tuple[int, int]:
    if at >= len(data):
        raise _Unreadable("an element runs past its parent")
    first = data[at]
    length = 1
    while length <= 8 and not first & (0x80 >> (length - 1)):
        length += 1
    if length > 8 or at + length > len(data):
        raise _Unreadable("an element's size is not one Sift can read")
    value = int.from_bytes(data[at : at + length], "big")
    if keep_marker:
        return value, length
    value &= (1 << (7 * length)) - 1
    if value == (1 << (7 * length)) - 1:
        return _UNKNOWN, length
    return value, length


def _element(data: bytes, at: int) -> tuple[int, int, int]:
    ident, id_length = _vint(data, at, keep_marker=True)
    size, size_length = _vint(data, at + id_length, keep_marker=False)
    return ident, at + id_length + size_length, size


def _void(length: int) -> bytes:
    if length >= 9:
        return b"\xec\x01" + (length - 9).to_bytes(7, "big") + bytes(length - 9)
    return bytes((_VOID, 0x80 | (length - 2))) + bytes(length - 2)  # pragma: no cover


def _children(data: bytes, start: int, end: int) -> list[tuple[int, int, int, int]]:
    found: list[tuple[int, int, int, int]] = []
    at = start
    while at < end:
        ident, body, size = _element(data, at)
        if size == _UNKNOWN or body + size > end:
            raise _Unreadable("an element runs past its parent")
        found.append((ident, at, body, body + size))
        at = body + size
    return found


def _voided(data: bytearray, start: int, end: int) -> bool:
    changed = False
    elements = _children(bytes(data), start, end)
    for ident, at, body, stop in elements:
        if ident == _SIMPLE_TAG and _tag_is_place(bytes(data[body:stop])):
            data[at:stop] = _void(stop - at)
            changed = True
        elif ident in (_TAG, _SIMPLE_TAG) and _voided(data, body, stop):
            changed = True
    if changed and elements and elements[0][0] == _CRC32:
        _ident, _at, body, stop = elements[0]
        crc = zlib.crc32(bytes(data[stop:end])) & 0xFFFFFFFF
        data[body:stop] = crc.to_bytes(4, "little")
    return changed


def _tag_is_place(simple_tag: bytes) -> bool:
    for ident, _at, body, stop in _children(simple_tag, 0, len(simple_tag)):
        if ident == _TAG_NAME:
            return names_a_place(simple_tag[body:stop].decode("utf-8", "replace"))
    return False


def _attachments(data: bytes, base: int) -> list[_Splice]:
    splices: list[_Splice] = []
    for ident, _at, body, stop in _children(data, 0, len(data)):
        if ident != _ATTACHED_FILE:
            continue
        for inner, _inner_at, inner_body, inner_stop in _children(data, body, stop):
            if inner == _FILE_DATA:
                splices += _picture(data[inner_body:inner_stop], base + inner_body)
    return splices


def _matroska(reader: _Source) -> list[_Splice]:
    splices: list[_Splice] = []
    at = 0
    while at < reader.size:
        ident, body, size = _element(reader.read(at, min(12, reader.size - at)), 0)
        body += at
        end = reader.size if size == _UNKNOWN else body + size
        if end > reader.size:
            raise _Unreadable("an element runs past the end of the file")
        if ident == _SEGMENT:
            splices += _segment(reader, body, end)
        at = end
    return splices


def _segment(reader: _Source, start: int, end: int) -> list[_Splice]:
    splices: list[_Splice] = []
    at = start
    while at < end:
        ident, body, size = _element(reader.read(at, min(12, end - at)), 0)
        body += at
        if size == _UNKNOWN:
            if ident != _CLUSTER:
                raise _Unreadable("an element of unknown size is not a cluster")
            at = _past_open_cluster(reader, body, end)
            continue
        stop = body + size
        if stop > end:
            raise _Unreadable("an element runs past its segment")
        if ident == _TAGS:
            tags = bytearray(reader.read(at, stop - at))
            if _voided(tags, body - at, len(tags)):
                splices.append(_Splice(at, stop, bytes(tags)))
        elif ident == _ATTACHMENTS:
            splices += _attachments(reader.read(body, size), body)
        at = stop
    return splices


def _past_open_cluster(reader: _Source, start: int, end: int) -> int:
    at = start
    while at < end:
        ident, body, size = _element(reader.read(at, min(12, end - at)), 0)
        if ident in _TOP_LEVEL:
            return at
        if size == _UNKNOWN:
            raise _Unreadable("a block of unknown size inside a cluster")
        at += body + size
    return end


_MOST_FTYP = 4096


def _appended_video(data: bytes) -> int | None:
    end = _jpeg_end(data)
    at = data.find(b"ftyp", end + 4)
    while at >= 0:
        start = at - 4
        size = _u32(data, start)
        following = start + size
        if (
            8 <= size <= _MOST_FTYP
            and following + 8 <= len(data)
            and data[at + 4 : at + 8].isascii()
            and data[following + 4 : following + 8].isascii()
            and data[following + 4 : following + 8].strip(b" ").isalnum()
        ):
            return start
        at = data.find(b"ftyp", at + 1)
    return None


def _jpeg_end(data: bytes) -> int:
    return _jpeg_one(data, 0, 0, [])


def _still(data: bytes) -> list[_Splice]:
    video = _appended_video(data)
    if video is None:
        return _jpeg(data)
    splices = _jpeg(data[:video])
    carried = data[video:]
    for one in _isobmff(_Source(io.BytesIO(carried), len(carried)), trailing=True):
        splices.append(_Splice(one.start + video, one.end + video, one.data))
    return splices


_WHOLE: dict[str, Callable[[bytes], list[_Splice]]] = {
    "jpeg": _still,
    "png": _png,
    "webp": _webp,
    "gif": _gif,
}
_WALKED: dict[str, Callable[[_Source], list[_Splice]]] = {
    "heif": _isobmff,
    "isobmff-video": _isobmff,
    "matroska": _matroska,
}


def _media(path: Path) -> MediaType | None:
    head, tail, _size = read_ends(path)
    found = classify(head, tail)
    return found if isinstance(found, MediaType) else None


def _plan(path: Path) -> tuple[str, list[_Splice]]:
    media = _media(path)
    if media is None:
        return "", []
    size = stat_whole(path).st_size
    with open_whole(path, "rb") as handle:
        return media.family, _edits(media.family, handle, size)


def _edits(family: str, handle: BinaryIO, size: int) -> list[_Splice]:
    try:
        if family in _WHOLE:
            if size > _READ_CAP:
                raise _Unreadable("a picture is too large to examine")
            splices = _WHOLE[family](handle.read())
        else:
            splices = _WALKED[family](_Source(handle, size))
    except (_Unreadable, IndexError, struct.error) as error:
        raise CannotRemovePlaces(str(error)) from error
    ordered = sorted(splices, key=lambda one: one.start)
    for before, after in pairwise(ordered):
        if after.start < before.end:
            raise CannotRemovePlaces("two edits overlap")
    return ordered


def _plan_bytes(data: bytes) -> list[_Splice]:
    found = classify(data[:_HEAD_BYTES], data[-_TAIL_BYTES:])
    if not isinstance(found, MediaType):
        return []
    return _edits(found.family, io.BytesIO(data), len(data))


_HEAD_BYTES = 4096
_TAIL_BYTES = 32


def planned(path: Path) -> list[_Splice]:
    return _plan(path)[1]


def without_places(data: bytes) -> bytes | None:
    splices = _plan_bytes(data)
    if not splices:
        return None
    out = bytearray()
    at = 0
    for one in splices:
        out += data[at : one.start]
        out += one.data
        at = one.end
    out += data[at:]
    if _plan_bytes(bytes(out)):
        raise CannotRemovePlaces("a location is still in the file after Sift took it out")
    return bytes(out)


def places_in(path: Path) -> int:
    return len(_plan(path)[1])


def size_without_places(path: Path) -> int | None:
    _family, splices = _plan(path)
    if not splices:
        return None
    return stat_whole(path).st_size + sum(len(one.data) - (one.end - one.start) for one in splices)


def _write(source: Path, destination: Path, splices: list[_Splice]) -> None:
    with open_whole(source, "rb") as reading, open_whole(destination, "xb") as writing:
        at = 0
        for one in splices:
            _copy_range(reading, writing, at, one.start)
            writing.write(one.data)
            at = one.end
        reading.seek(at)
        shutil.copyfileobj(reading, writing, 4 * 1024 * 1024)


def _copy_range(reading: BinaryIO, writing: BinaryIO, start: int, end: int) -> None:
    reading.seek(start)
    left = end - start
    while left > 0:
        block = reading.read(min(left, 4 * 1024 * 1024))
        if not block:
            raise CannotRemovePlaces("the file is shorter than it was")
        writing.write(block)
        left -= len(block)


OUTGOING_FOLDER = "outgoing"

COPY_PREFIX = "unplaced-"


def remove_places(source: Path, scratch: Path) -> Path | None:
    family, splices = _plan(source)
    if not splices:
        return None
    os.makedirs(system_path(scratch), exist_ok=True)
    folder = scratch_folder(scratch, COPY_PREFIX)
    copy = folder / source.name
    try:
        _write(source, copy, splices)
        if _plan(copy)[1]:
            raise CannotRemovePlaces("a location is still in the file after Sift took it out")
    except BaseException:
        discard(copy)
        raise
    log.info("places.removed", family=family, edits=len(splices))
    return copy


def remove_places_from_own(built: Path) -> bool:
    family, splices = _plan(built)
    if not splices:
        return False
    copy = built.with_name(built.name + ".unplaced")
    try:
        _write(built, copy, splices)
        if _plan(copy)[1]:
            raise CannotRemovePlaces("a location is still in the file after Sift took it out")
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.replace(system_path(copy), system_path(built))
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(system_path(copy))  # nosemgrep: sift-no-file-removal-outside-delete-trash
        raise
    log.info("places.removed", family=family, edits=len(splices))
    return True


def discard(copy: Path) -> None:
    if not copy.parent.name.startswith(COPY_PREFIX):
        raise ValueError("not a copy this door made")
    shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
        system_path(copy.parent), ignore_errors=True
    )
