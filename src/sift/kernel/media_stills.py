# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photos opened by decoders kept running, handed one after another rather than a process each.

A plain JPEG is handed to a running ffmpeg as one part of a multipart stream (`mpjpeg`) whose
length is said before its bytes, so no picture is ever cut from another's bytes, and its pixels
are read back through the very filters, flags and pixel format a process of its own would run.
The filters are never rebuilt between photos (`-reinit_filter 0`): the scaler sets itself up for
each picture's size and format as a fresh one would, which a rebuilt graph does not quite do.

What a decoder keeps from one photo to the next is the weak side of this: its coding tables and
its buffers. So it takes only a JPEG that defines every table it uses and ends where its scans end
(`plain_jpeg`); a photo it says anything at all about is read again by a process of its own and
the decoder is replaced; and it is ended after `PHOTOS_PER_DECODER` photos, after `IDLE_SECONDS`
unused, and at once when a read is cancelled or overruns. Anything else is read as before.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import subprocess as std
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from sift.kernel import lanes, media_share, subprocess
from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.long_paths import read_bytes, system_path
from sift.kernel.media_buffers import read_into
from sift.kernel.media_frames import Pixels, PreparedFrames, RawFrames
from sift.kernel.threads import in_turn

log = get_logger(__name__)

#: The one pixel format a decoder hands back, so several asks stack into one picture.
PIXELS = "rgb24"

#: Photos one decoder opens before it is replaced, so what one file leaves in it does not last.
PHOTOS_PER_DECODER = 64

#: How long an unused decoder is kept before it is ended.
IDLE_SECONDS = 15.0

#: A guard against a wedged decoder, per photo, as a process of its own has.
TIME_LIMIT_SECONDS = 120.0

#: The largest file handed over; a larger one is read as before.
MOST_FILE_BYTES = 64 * 1024 * 1024

#: The most raw pixels one photo is read into.
MOST_PIXEL_BYTES = 256 * 1024 * 1024

#: The furthest a JPEG is reduced in the decoder: an eighth across and down.
MOST_REDUCTION = 3

#: How often the decoder's messages are looked for while a photo is read, in seconds.
_LISTEN_SECONDS = 0.01

_PART = b"--sift\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"

# --- which photos a kept decoder takes --------------------------------------------------------

_SOI, _EOI, _SOS, _DQT, _DHT, _DRI, _COM, _APP14 = 0xD8, 0xD9, 0xDA, 0xDB, 0xC4, 0xDD, 0xFE, 0xEE
#: Baseline, extended and progressive, Huffman coded: the frames taken.
_FRAMES = frozenset({0xC0, 0xC1, 0xC2})
_PROGRESSIVE = 0xC2
#: What some segments start with that leaves the decoder set for later pictures.
_LASTING = (b"AVI1", b"LJIF", b"colr", b"xfrm", b"_JPS", b"CIFF", b"MJPG")
_LASTING_NOTES = (b"AVID", b"CS=ITU601", b"Intel(R) JPEG", b"MULTISCOPE", b"Metasoft")
#: A marker inside coded data: 0xFF then neither a stuffed zero, a restart, nor more fill.
_NEXT_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")
#: A filter chain that is one scaler to a fixed size and nothing else.
_LONE_SCALER = re.compile(r"scale=\d+:\d+(:flags=[a-z_+]+)?")
#: An Adobe block: its name, version, two flag words, then how its colours are coded.
_ADOBE_LENGTH = 12
_EXIF = b"Exif\x00\x00"
_ORIENTATION = 0x0112


@dataclass(frozen=True, slots=True)
class Shape:
    """What the frame header of a JPEG a kept decoder takes says."""

    width: int
    height: int
    #: Each colour's sampling, which with the size fixes the picture the decoder hands on.
    sampling: tuple[int, ...] = ()


def _turned(exif: bytes) -> bool | None:
    """Whether an Exif block asks for the picture to be turned; None where it cannot be read."""
    tiff = exif[len(_EXIF) :]
    if tiff[:4] not in (b"II*\x00", b"MM\x00*"):
        return None
    order: Literal["little", "big"] = "little" if tiff[:2] == b"II" else "big"
    at = int.from_bytes(tiff[4:8], order)
    if at < 8 or at + 2 > len(tiff):
        return None
    count = int.from_bytes(tiff[at : at + 2], order)
    if at + 2 + count * 12 > len(tiff):
        return None
    for index in range(count):
        entry = tiff[at + 2 + index * 12 : at + 14 + index * 12]
        if int.from_bytes(entry[:2], order) == _ORIENTATION:
            return int.from_bytes(entry[8:10], order) != 1
    return False


def _tables_used(scan: bytes, progressive: bool) -> set[tuple[int, int]] | None:
    """The Huffman tables a scan header reads, by class and number; None where it is malformed."""
    count = scan[0] if scan else 0
    if count < 1 or len(scan) != 1 + 2 * count + 3:
        return None
    start, refining = scan[1 + 2 * count], scan[3 + 2 * count] >> 4
    used: set[tuple[int, int]] = set()
    for index in range(count):
        tables = scan[2 + 2 * index]
        if not progressive or (start == 0 and refining == 0):
            used.add((0, tables >> 4))
        if not progressive or start > 0:
            used.add((1, tables & 0x0F))
    return used


def _huffman(body: bytes) -> set[tuple[int, int]] | None:
    at, found = 0, set()
    while at < len(body):
        if at + 17 > len(body):
            return None
        kind, number = body[at] >> 4, body[at] & 0x0F
        if kind > 1 or number > 3:
            return None
        found.add((kind, number))
        at += 17 + sum(body[at + 1 : at + 17])
    return found if at == len(body) else None


def _quantisers(body: bytes) -> set[int] | None:
    at, found = 0, set()
    while at < len(body):
        precision, number = body[at] >> 4, body[at] & 0x0F
        if precision > 1 or number > 3:
            return None
        found.add(number)
        at += 1 + 64 * (precision + 1)
    return found if at == len(body) else None


def _frame(body: bytes) -> tuple[Shape, set[int]] | None:
    if len(body) < 6 or body[0] != 8:
        return None
    height, width, count = int.from_bytes(body[1:3]), int.from_bytes(body[3:5]), body[5]
    if not width or not height or count not in (1, 3) or len(body) != 6 + 3 * count:
        return None
    sampling = tuple(body[7 + 3 * one] for one in range(count))
    shape = Shape(width=width, height=height, sampling=sampling)
    return shape, {body[8 + 3 * one] for one in range(count)}


def _kept_out(marker: int, body: bytes) -> bool:
    """Whether a segment would leave the decoder set for later pictures, or turn this one. An
    Adobe block is taken only where it says what a decoder assumes anyway: colours as YCbCr."""
    if marker == _APP14:
        return not (body.startswith(b"Adobe") and len(body) >= _ADOBE_LENGTH and body[11] == 1)
    if marker == 0xE0 and not body.startswith((b"JFIF\x00", b"JFXX\x00")):
        return True
    if 0xE0 <= marker <= 0xEF:
        if body.startswith(_LASTING):
            return True
        return body.startswith(_EXIF) and _turned(body) is not False
    return marker == _COM and body.lstrip().startswith(_LASTING_NOTES)


def _segments(data: bytes) -> Iterator[tuple[int, bytes]]:
    """Each marker after the start and its segment's body, the end marker last with no body;
    stops early where the file is cut short or malformed."""
    at, scanned = 2, False
    while True:
        if scanned:
            found = _NEXT_MARKER.search(data, at)
            if found is None:
                return
            at = found.start()
        while at < len(data) and data[at] == 0xFF:
            at += 1
        if at >= len(data):
            return
        marker = data[at]
        at += 1
        if marker == _EOI:
            break
        length = int.from_bytes(data[at : at + 2]) if at + 2 <= len(data) else 0
        if length < 2 or at + length > len(data):
            return
        yield marker, data[at + 2 : at + length]
        at += length
        scanned = scanned or marker == _SOS
    yield _EOI, b""


@dataclass
class _Header:
    """What a JPEG's segments have set so far."""

    shape: Shape | None = None
    needed: set[int] = field(default_factory=set)
    quantisers: set[int] = field(default_factory=set)
    huffman: set[tuple[int, int]] = field(default_factory=set)
    progressive: bool = False
    scanned: bool = False

    def take(self, marker: int, body: bytes) -> bool:
        """Whether a segment leaves the file one a kept decoder may take."""
        if marker in _FRAMES:
            framed = None if self.shape is not None else _frame(body)
            if framed is not None:
                self.shape, self.needed = framed
                self.progressive = marker == _PROGRESSIVE
            return framed is not None
        if marker in (_DQT, _DHT):
            tables = _quantisers(body) if marker == _DQT else _huffman(body)
            if tables is not None:
                self.quantisers |= {one for one in tables if isinstance(one, int)}
                self.huffman |= {one for one in tables if isinstance(one, tuple)}
            return tables is not None
        if marker == _SOS:
            used = _tables_used(body, self.progressive)
            self.scanned = (
                self.shape is not None
                and used is not None
                and used <= self.huffman
                and self.needed <= self.quantisers
            )
            return self.scanned
        return (marker in (_DRI, _COM) or 0xE0 <= marker <= 0xEF) and not _kept_out(marker, body)


def plain_jpeg(data: bytes) -> Shape | None:
    """The shape of a JPEG a kept decoder may take, or None to read it as before.

    Taken: 8-bit Huffman coded, grey or three colours, every quantiser and Huffman table a scan
    uses defined in the file before it, an end after the last scan, not turned, and nothing that
    sets the decoder for later pictures. Reads the segment headers only.
    """
    if not data.startswith(b"\xff\xd8"):
        return None
    header = _Header()
    for marker, body in _segments(data):
        if marker == _EOI:
            return header.shape if header.scanned else None
        if not header.take(marker, body):
            return None
    return None


def reduction(shape: Shape, least_side: int) -> int:
    """How many halvings (`-lowres`) leave both sides of `shape` at least `least_side`."""
    steps = 0
    if least_side <= 0:
        return 0
    while (
        steps < MOST_REDUCTION
        and min(shape.width, shape.height) >> (steps + 1) >= least_side
        and max(shape.width, shape.height) >> (steps + 1) >= least_side
    ):
        steps += 1
    return steps


# --- how one shape of ask is read -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Ask:
    """What one kept decoder reads every photo through."""

    filters: str
    #: Whether `filters` is a graph of several asks stacked into one picture.
    stacked: bool
    reduced: int
    #: The one picture shape the decoder is fed, or None where any will do: its filters are kept
    #: from one picture to the next, and only a lone scaler sets itself up again for another.
    picture: Shape | None = None


def stacked_graph(requests: Sequence[RawFrames]) -> str:
    """Every ask's filters on its own branch of one picture, each in `PIXELS`, padded to the
    widest and stacked top down in the asks' order. Each needs its `size`."""
    sizes = [one.size or (0, 0) for one in requests]
    widest = max(width for width, _ in sizes)
    branches = "".join(f"[s{index}]" for index in range(len(requests)))
    chains = [f"[0:v]split={len(requests)}{branches}"]
    for index, (one, (width, height)) in enumerate(zip(requests, sizes, strict=True)):
        pad = f",pad={widest}:{height}:0:0" if width < widest else ""
        chains.append(f"[s{index}]{one.filters},format={PIXELS}{pad}[p{index}]")
    tops = "".join(f"[p{index}]" for index in range(len(requests)))
    chains.append(f"{tops}vstack=inputs={len(requests)}[out]")
    return ";".join(chains)


def decoder_args(ask: Ask, *, settings: Settings) -> list[str]:
    """A decoder fed JPEGs on its input and writing each one's pixels on its output. Pure.

    One decoding thread and one encoding thread, so a picture comes out before the next goes in;
    the filters keep the threads a process of its own would have, which do not change a byte."""
    argv = [
        settings.ffmpeg_path,
        *media_share.BASE_FLAGS,
        "-threads",
        "1",
        "-filter_threads",
        str(media_share.background_threads(settings)),
        "-reinit_filter",
        "0",
        *(("-lowres", str(ask.reduced)) if ask.reduced else ()),
        "-f",
        "mpjpeg",
        "-i",
        "pipe:0",
    ]
    if ask.stacked:
        argv += ["-filter_complex", ask.filters, "-map", "[out]"]
    else:
        argv += ["-vf", ask.filters]
    return [
        *argv,
        "-pix_fmt",
        PIXELS,
        "-fps_mode",
        "passthrough",
        "-threads",
        "1",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def _plan(requests: Sequence[RawFrames], shape: Shape) -> tuple[Ask, int] | None:
    """The ask these requests make of a decoder and the bytes it hands back, or None."""
    if not requests or any(one.pixel_format != PIXELS for one in requests):
        return None
    if len(requests) == 1:
        one = requests[0]
        reduced = reduction(shape, one.least_side)
        alone = _LONE_SCALER.fullmatch(one.filters) is not None
        ask = Ask(one.filters, stacked=False, reduced=reduced, picture=None if alone else shape)
        return ask, one.frame_bytes
    sizes: list[tuple[int, int]] = []
    for one in requests:
        if one.size is None or one.size[0] * one.size[1] * 3 != one.frame_bytes:
            return None
        sizes.append(one.size)
    widest = max(width for width, _ in sizes)
    total = sum(widest * height * 3 for _, height in sizes)
    return Ask(stacked_graph(requests), stacked=True, reduced=0, picture=shape), total


def _unstack(raw: memoryview, requests: Sequence[RawFrames]) -> list[Pixels]:
    """Each ask's pixels out of the stacked picture: a piece as wide as the picture where it lies,
    a narrower one copied row by row. For a thread."""
    if len(requests) == 1:
        return [raw]
    sizes = [one.size for one in requests if one.size is not None]
    widest = max(width for width, _ in sizes)
    rows = np.frombuffer(raw, dtype=np.uint8).reshape(-1, widest * 3)
    pieces: list[Pixels] = []
    top = 0
    for width, height in sizes:
        if width == widest:
            pieces.append(raw[top * widest * 3 : (top + height) * widest * 3])
        else:
            pieces.append(rows[top : top + height, : width * 3].tobytes())
        top += height
    return pieces


# --- one decoder -------------------------------------------------------------------------------

#: The threads feeding and reading decoders, apart from the loop's own pool, which they would hold.
_THREADS = ThreadPoolExecutor(max_workers=64, thread_name_prefix="sift-stills")


def _waiting(handle: int) -> int:
    """How many bytes wait unread in a pipe."""
    if sys.platform != "win32":  # pragma: no cover (the other operating system's branch)
        import select

        return 1 if select.select([handle], [], [], 0)[0] else 0
    import _winapi
    import msvcrt

    return int(_winapi.PeekNamedPipe(msvcrt.get_osfhandle(handle), 0)[0])


def _call_soon(loop: asyncio.AbstractEventLoop, call: Callable[[], object]) -> None:
    """Have the loop run `call`, from another thread; nothing where the loop has closed."""
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(call)


class Decoder:
    """One running ffmpeg reading photos through one `Ask`, a photo at a time."""

    def __init__(self, ask: Ask, process: std.Popen[bytes]) -> None:
        self.ask = ask
        self.process = process
        if process.stdin is None or process.stdout is None or process.stderr is None:
            raise ValueError("a kept decoder is started with all three pipes")
        self._input, self._output, self._words = process.stdin, process.stdout, process.stderr
        self.photos = 0
        self.idle_since = time.monotonic()
        self.retired = False
        self._said = bytearray()
        self._lock = threading.Lock()
        self._heard: Callable[[], None] | None = None
        #: Set while a photo is read, and at the end: the times worth listening closely.
        self._listening = threading.Event()
        threading.Thread(target=self._listen, name="sift-stills-said", daemon=True).start()

    def _listen(self) -> None:
        """Collect whatever the decoder says while it reads a photo, read only under the lock (see
        `said`), and close its message pipe once it has ended."""
        handle = self._words.fileno()
        while True:
            try:
                ready = _waiting(handle)
                if not ready:
                    if self._listening.wait(IDLE_SECONDS):
                        time.sleep(_LISTEN_SECONDS)
                    continue
                with self._lock:
                    chunk = os.read(handle, min(ready, 1 << 16))
                    self._said += chunk
                    heard = self._heard
                if not chunk:  # pragma: no cover (the other operating system's end of a pipe)
                    break
            except OSError:
                # Its end of the pipe closed: the decoder has ended.
                break
            if heard is not None:
                heard()
        with self._lock, contextlib.suppress(OSError):
            self._words.close()

    def said(self) -> bytes:
        """What it has said, counting what waits unread: a message about a photo is written
        before its pixels, so once they are read this holds every word about it."""
        with self._lock:
            waiting = 0
            with contextlib.suppress(OSError, ValueError):
                waiting = _waiting(self._words.fileno())
            return bytes(self._said) + (b"?" if waiting else b"")

    def alive(self) -> bool:
        return not self.retired and self.process.poll() is None

    async def finish(self) -> None:
        """End the decoder and close the pipes it is fed and read by."""
        await subprocess.end(self.process)
        self._listening.set()
        for pipe in (self._input, self._output):
            with contextlib.suppress(OSError, ValueError):
                pipe.close()

    def _hand_over(self, data: bytes, frame_bytes: int) -> memoryview | None:
        """Write one photo and read its pixels. Blocking, for a thread; None where it fell short."""
        try:
            self._input.write(_PART % len(data))
            self._input.write(data)
            self._input.write(b"\r\n")
            self._input.flush()
            # A buffer used before: the system zeroes a new one's pages as they are first written,
            # which costs several times the reading.
            pixels, came = read_into(self._output, frame_bytes)
        except (OSError, ValueError):
            return None
        return pixels if came == frame_bytes else None

    async def open(self, data: bytes, frame_bytes: int, *, time_limit: float) -> memoryview | None:
        """This photo's pixels, or None where the decoder said anything, fell short or overran;
        then it is no longer used."""
        loop = asyncio.get_running_loop()
        heard = asyncio.Event()
        self._heard = lambda: _call_soon(loop, heard.set)
        self._listening.set()
        reading = loop.run_in_executor(_THREADS, self._hand_over, data, frame_bytes)
        listening = asyncio.ensure_future(heard.wait())
        try:
            patience = subprocess.patience_with(self.process, time_limit)
            given: float | None = time_limit
            while given is not None:
                ended, _ = await asyncio.wait(
                    (reading, listening), timeout=given, return_when="FIRST_COMPLETED"
                )
                given = None if ended else patience.longer()
        except asyncio.CancelledError:
            self.retired = True
            listening.cancel()
            raise
        finally:
            self._heard = None
            if not self.retired:
                self._listening.clear()
        listening.cancel()
        self.photos += 1
        pixels = reading.result() if reading.done() else None
        if pixels is None or self.said():
            self.retired = True
            return None
        return pixels


# --- the decoders kept --------------------------------------------------------------------------


@dataclass
class _Pool:
    """The decoders of one event loop: as many as background work has workers, by ask."""

    #: The idle ones, longest idle first.
    idle: list[Decoder] = field(default_factory=list)
    running: int = 0
    ending: set[asyncio.Task[None]] = field(default_factory=set)
    sweep: asyncio.TimerHandle | None = None

    async def take(self, ask: Ask, settings: Settings) -> Decoder | None:
        """An idle decoder for `ask`, or a new one, or None where every one is busy."""
        for decoder in [one for one in reversed(self.idle) if one.ask == ask]:
            self.idle.remove(decoder)
            if decoder.alive():
                return decoder
            self._end(decoder)
        if self.running >= max(1, media_share.jobs_at_once(settings)):
            if not self.idle:
                return None
            self._end(self.idle.pop(0))
        self.running += 1
        try:
            return Decoder(ask, await subprocess.keep(decoder_args(ask, settings=settings)))
        except BaseException as error:
            self.running -= 1
            if isinstance(error, subprocess.SubprocessError):
                return None
            raise

    def give(self, decoder: Decoder) -> None:
        """A decoder back after a photo: kept for the next, or ended."""
        if not decoder.alive() or decoder.photos >= PHOTOS_PER_DECODER:
            self._end(decoder)
            return
        decoder.idle_since = time.monotonic()
        self.idle.append(decoder)
        if self.sweep is None:
            self.sweep = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._sweep)

    def _sweep(self) -> None:
        """End the decoders idle for `IDLE_SECONDS`, and look again later for the rest."""
        self.sweep = None
        now = time.monotonic()
        for one in [one for one in self.idle if now - one.idle_since >= IDLE_SECONDS]:
            self.idle.remove(one)
            self._end(one)
        if self.idle:
            self.sweep = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._sweep)

    def _end(self, decoder: Decoder) -> None:
        self.running -= 1
        decoder.retired = True
        task = asyncio.ensure_future(decoder.finish())
        self.ending.add(task)
        task.add_done_callback(self.ending.discard)

    async def close(self) -> None:
        """End every idle decoder now."""
        for one in self.idle:
            self._end(one)
        self.idle.clear()
        await asyncio.gather(*self.ending, return_exceptions=True)


_POOLS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _Pool] = weakref.WeakKeyDictionary()


def _pool() -> _Pool:
    loop = asyncio.get_running_loop()
    pool = _POOLS.get(loop)
    if pool is None:
        pool = _POOLS[loop] = _Pool()
    return pool


async def close() -> None:
    """End this loop's idle decoders."""
    pool = _POOLS.get(asyncio.get_running_loop())
    if pool is not None:
        await pool.close()


def _read(source: Path) -> bytes | None:
    try:
        if os.stat(system_path(source)).st_size > MOST_FILE_BYTES:
            return None
        return read_bytes(source)
    except OSError:
        return None


async def open_still(
    source: Path,
    requests: Sequence[RawFrames],
    *,
    settings: Settings,
    time_limit: float = TIME_LIMIT_SECONDS,
) -> PreparedFrames | None:
    """Every ask's pixels of one still from a kept decoder, or None to read it as before.

    The file is read through its storage's lane; the asks must all want `PIXELS`, and where there
    are several, each must say its `size`."""
    async with lanes.reading(source):
        data = await lanes.read(source, lambda: _read(source))
        shape = None if data is None else plain_jpeg(data)
        planned = None if shape is None else _plan(requests, shape)
        if data is None or planned is None or planned[1] > MOST_PIXEL_BYTES:
            return None
        ask, frame_bytes = planned
        pool = _pool()
        decoder = await pool.take(ask, settings)
        if decoder is None:
            return None
        try:
            raw = await decoder.open(data, frame_bytes, time_limit=time_limit)
        finally:
            pool.give(decoder)
    if raw is None:
        log.info("media.stills.read_alone", photos=decoder.photos, said=bool(decoder.said()))
        return None
    pieces = await in_turn(_unstack, raw, requests)
    frames = PreparedFrames()
    for request, pixels in zip(requests, pieces, strict=True):
        frames.put_raw(source, request, [pixels])
    return frames
