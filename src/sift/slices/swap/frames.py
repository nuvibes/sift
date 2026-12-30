# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap's frames on one locked connection: a JSON message, or a chunk with its own BLAKE3."""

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

#: A JSON frame's body is at most this long. A message longer than one frame travels in parts.
JSON_CAP = 1 << 20

#: What one offered file comes to on the wire for a library a person really has: its ids and
#: fingerprints, a title, a name, a Site and a Username of everyday length (about 440 bytes,
#: measured; every text at its longest is about 3,400, which no whole library is).
FILE_ON_THE_WIRE = 512

#: The most a message in parts may add up to: the largest offer, every file at its everyday length
#: and the face pictures at their own ceiling. Past it the message is refused, not read.
MESSAGE_CAP = MAX_OFFER_FILES * FILE_ON_THE_WIRE + MAX_OFFER_PICTURES

#: Every part of a message but its last carries exactly this many characters of its text.
PART_TEXT = 150_000

#: Before the two people have compared the code, a message is one frame of at most this many
#: bytes: the joining exchange and the words around it, nothing a stranger could make large.
SMALL_CAP = 16 * 1024

#: A message read whole of more than this is read off the loop.
_READ_ON_THE_LOOP = 64 * 1024

#: A chunk frame: 8-byte file index, 4-byte chunk index, 32-byte BLAKE3, then the bytes.
CHUNK_PREFIX = struct.Struct(">QI32s")


class ProtocolError(Exception):
    """The other side sent something a Sift does not send. The connection is dropped."""


@dataclass(frozen=True, slots=True)
class Chunk:
    file: int
    index: int
    digest: bytes
    data: bytes = field(repr=False)


def encode_json(message: Mapping[str, Any]) -> list[bytes]:
    """A message as one frame, or as several `{"part": ...}` frames when it is longer than one."""
    text = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
    body = text.encode("utf-8")
    if len(body) <= JSON_CAP:
        return [struct.pack(">I", len(body)) + body]
    if len(text) > MESSAGE_CAP:
        raise ValueError("a message is too long to send")
    # Split the TEXT, so each part is a whole JSON document of its own; its escaped length is
    # bounded by the slice's, and 700,000 characters stays under the cap even fully escaped.
    pieces = [text[i : i + PART_TEXT] for i in range(0, len(text), PART_TEXT)]
    frames = []
    for number, piece in enumerate(pieces):
        part = json.dumps(
            {"part": number, "of": len(pieces), "text": piece}, separators=(",", ":")
        ).encode("utf-8")
        frames.append(struct.pack(">I", len(part)) + part)
    return frames


def encode_chunk(file_index: int, chunk_index: int, data: bytes) -> bytes:
    """A chunk frame: its prefix, then its bytes. The digest is computed here, of these bytes."""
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
    """JSON as a peer wrote it: anything that is not, nested past reading included, is a lie,
    and so is a number that is not finite (`NaN`, `Infinity`, or one too large to hold)."""
    try:
        return json.loads(text, parse_float=_finite, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ProtocolError("a message that isn't JSON") from error


def _decode(body: bytes, chunk_cap: int) -> dict[str, Any] | Chunk:
    """One frame's body. A JSON frame opens with `{`; a chunk frame with the zero byte of its file
    index (capped under 2**56 by `encode_chunk`). Anything else is not a Sift frame."""
    if not body:
        raise ProtocolError("an empty frame")
    if body[0] == 0x7B:
        if len(body) > JSON_CAP:
            raise ProtocolError("a message frame past the cap")
        value = _loads(body)
        # An object and nothing else: JSON that opens with `{` and parses is one.
        if not isinstance(value, dict):  # pragma: no cover (a `{` that parses is an object)
            raise ProtocolError("a message that isn't an object")
        return value
    if body[0] == 0x00:
        if len(body) < CHUNK_PREFIX.size or len(body) > CHUNK_PREFIX.size + chunk_cap:
            raise ProtocolError("a chunk frame of the wrong size")
        file_index, chunk_index, digest = CHUNK_PREFIX.unpack(body[: CHUNK_PREFIX.size])
        return Chunk(file_index, chunk_index, digest, body[CHUNK_PREFIX.size :])
    raise ProtocolError("a frame of no kind Sift sends")


class Conn:
    """One locked connection: frames in, frames out, one writer at a time.

    `small` holds it to one small message frame at a time, no parts and no chunks: what a
    connection reads before the two people have said the code matches (`open_up`)."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, *, small: bool = False
    ) -> None:
        self.reader = reader
        self.writer = writer
        self._write = asyncio.Lock()
        self.closed = False
        self.small = small

    def open_up(self) -> None:
        """The code matched: messages of any length, and chunks, from here."""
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
        """The next message or chunk, within `within` seconds when given. A message sent in parts
        is put back together here."""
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
        """How many parts a message's first part says it comes in, or a refusal."""
        if self.small:
            raise ProtocolError("a message in parts before the code")
        total = frame.get("of")
        if not isinstance(total, int) or isinstance(total, bool) or total < 2:
            raise ProtocolError("a message in parts with no count")
        # Every part but the last is full, so the count alone says what the message adds up to.
        if total > -(-MESSAGE_CAP // PART_TEXT):
            raise ProtocolError("a message in parts past the cap")
        return total

    def close(self) -> None:
        self.closed = True
        with contextlib.suppress(Exception):
            self.writer.close()


def _part_text(frame: Mapping[str, Any], index: int, total: int) -> str:
    """One part's text, if it is the part due next and of its length: every part but the last is
    full, so a message comes in as few parts as it can and the count bounds what it adds up to."""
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
    """A message sent in parts, joined and read as the JSON object it must be. Blocking."""
    value = _loads("".join(parts))
    if not isinstance(value, dict):
        raise ProtocolError("a message that isn't an object")
    return value
