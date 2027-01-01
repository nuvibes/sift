# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import struct
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.threads import in_turn
from sift.slices.swap import transfer
from sift.slices.swap.models import MAX_OFFER_FILES, MAX_OFFER_PICTURES
from sift.slices.swap.transfer import CHUNK_SIZE

JSON_CAP = 1 << 20

FILE_ON_THE_WIRE = 512

MESSAGE_CAP = MAX_OFFER_FILES * FILE_ON_THE_WIRE + MAX_OFFER_PICTURES

PART_TEXT = 150_000

SMALL_CAP = 16 * 1024

_READ_ON_THE_LOOP = 64 * 1024

CHUNK_PREFIX = struct.Struct(">QI32s")


class ProtocolError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Chunk:
    file: int
    index: int
    digest: bytes
    data: bytes = field(repr=False)


def encode_json(message: Mapping[str, Any]) -> list[bytes]:
    text = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
    body = text.encode("utf-8")
    if len(body) <= JSON_CAP:
        return [struct.pack(">I", len(body)) + body]
    if len(text) > MESSAGE_CAP:
        raise ValueError("a message is too long to send")
    pieces = [text[i : i + PART_TEXT] for i in range(0, len(text), PART_TEXT)]
    frames = []
    for number, piece in enumerate(pieces):
        part = json.dumps(
            {"part": number, "of": len(pieces), "text": piece}, separators=(",", ":")
        ).encode("utf-8")
        frames.append(struct.pack(">I", len(part)) + part)
    return frames


def encode_chunk(file_index: int, chunk_index: int, data: bytes) -> bytes:
    if not 0 <= file_index < 1 << 56:
        raise ValueError("a file index is under 2**56, so a chunk frame starts with a zero byte")
    body = CHUNK_PREFIX.pack(file_index, chunk_index, transfer.chunk_digest(data)) + data
    return struct.pack(">I", len(body)) + body


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("a number past any a Sift sends")
    return value


def _no_constant(_text: str) -> Any:
    raise ValueError("NaN or Infinity, which no Sift sends")


def _loads(text: str | bytes) -> Any:
    try:
        return json.loads(text, parse_float=_finite, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ProtocolError("a message that isn't JSON") from error


def _decode(body: bytes, chunk_cap: int) -> dict[str, Any] | Chunk:
    if not body:
        raise ProtocolError("an empty frame")
    if body[0] == 0x7B:
        if len(body) > JSON_CAP:
            raise ProtocolError("a message frame past the cap")
        value = _loads(body)
        if not isinstance(value, dict):  # pragma: no cover
            raise ProtocolError("a message that isn't an object")
        return value
    if body[0] == 0x00:
        if len(body) < CHUNK_PREFIX.size or len(body) > CHUNK_PREFIX.size + chunk_cap:
            raise ProtocolError("a chunk frame of the wrong size")
        file_index, chunk_index, digest = CHUNK_PREFIX.unpack(body[: CHUNK_PREFIX.size])
        return Chunk(file_index, chunk_index, digest, body[CHUNK_PREFIX.size :])
    raise ProtocolError("a frame of no kind Sift sends")


class Conn:
    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, small: bool = False
    ) -> None:
        self.reader = reader
        self.writer = writer
        self._write = asyncio.Lock()
        self.closed = False
        self.small = small

    def open_up(self) -> None:
        self.small = False

    async def send(self, message: Mapping[str, Any]) -> None:
        frames = encode_json(message)
        async with self._write:
            for frame in frames:
                self.writer.write(frame)
                await self.writer.drain()

    async def send_chunk(self, file_index: int, chunk_index: int, data: bytes) -> None:
        frame = encode_chunk(file_index, chunk_index, data)
        async with self._write:
            self.writer.write(frame)
            await self.writer.drain()

    async def _frame(self) -> dict[str, Any] | Chunk:
        head = await self.reader.readexactly(4)
        (length,) = struct.unpack(">I", head)
        if self.small and length > SMALL_CAP:
            raise ProtocolError("a frame past what may come before the code")
        if length > max(JSON_CAP, CHUNK_PREFIX.size + CHUNK_SIZE):
            raise ProtocolError("a frame past every cap")
        body = await self.reader.readexactly(length)
        if self.small and body[:1] != b"{":
            raise ProtocolError("a chunk before the code")
        if body[:1] == b"{" and length > _READ_ON_THE_LOOP:
            return await in_turn(_decode, body, CHUNK_SIZE)
        return _decode(body, CHUNK_SIZE)

    async def read(self, within: float | None = None) -> dict[str, Any] | Chunk:
        return await asyncio.wait_for(self._read(), within)

    async def _read(self) -> dict[str, Any] | Chunk:
        frame = await self._frame()
        if isinstance(frame, Chunk) or "part" not in frame:
            return frame
        total = self._parts_in(frame)
        parts: list[str] = []
        while True:
            parts.append(_part_text(frame, len(parts), total))
            if len(parts) == total:
                break
            nxt = await self._frame()
            if isinstance(nxt, Chunk):
                raise ProtocolError("a chunk inside a message")
            frame = nxt
        return await in_turn(_object_of, parts)

    def _parts_in(self, frame: Mapping[str, Any]) -> int:
        if self.small:
            raise ProtocolError("a message in parts before the code")
        total = frame.get("of")
        if not isinstance(total, int) or isinstance(total, bool) or total < 2:
            raise ProtocolError("a message in parts with no count")
        if total > -(-MESSAGE_CAP // PART_TEXT):
            raise ProtocolError("a message in parts past the cap")
        return total

    def close(self) -> None:
        self.closed = True
        with contextlib.suppress(Exception):
            self.writer.close()


def _part_text(frame: Mapping[str, Any], index: int, total: int) -> str:
    if frame.get("part") != index or frame.get("of") != total:
        raise ProtocolError("a message's parts out of order")
    text = frame.get("text")
    if not isinstance(text, str):
        raise ProtocolError("a message part with no text")
    if index == total - 1 and not 0 < len(text) <= PART_TEXT:
        raise ProtocolError("a message's last part of the wrong length")
    if index < total - 1 and len(text) != PART_TEXT:
        raise ProtocolError("a message's part of the wrong length")
    return text


def _object_of(parts: list[str]) -> dict[str, Any]:
    value = _loads("".join(parts))
    if not isinstance(value, dict):
        raise ProtocolError("a message that isn't an object")
    return value
