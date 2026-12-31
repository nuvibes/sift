# SPDX-License-Identifier: AGPL-3.0-or-later
"""Buffers for raw pixels, used again once nobody looks at them.

A picture is tens of megabytes, and the system zeroes each page of a new buffer as it is first
written: several times the cost of the reading.
"""

from __future__ import annotations

import io
import os
import threading
import time
from pathlib import Path
from typing import IO, cast

from sift.kernel.long_paths import system_path, there

#: Bytes of free buffers kept for the next pictures.
KEPT_BYTES = 256 << 20

#: Smaller ones are not kept.
LEAST_BYTES = 1 << 20

#: How long after the last one was handed out they are all let go.
IDLE_SECONDS = 15.0

_BUFFERS: list[bytearray] = []
_LOCK = threading.Lock()
_handed_out = 0.0
_sweep: threading.Timer | None = None


def _unseen(one: bytearray) -> bool:
    """Whether nothing looks at this buffer: Python refuses to resize one while a view of it, or
    an array on one, lives. A byte off and on again moves nothing."""
    try:
        del one[-1:]
    except BufferError:
        return False
    one.append(0)
    return True


def buffer_of(size: int) -> memoryview:
    """`size` writable bytes, in a free buffer near the size if there is one; free again once
    the view and everything made from it is gone."""
    if size < LEAST_BYTES:
        return memoryview(bytearray(size))
    global _handed_out
    with _LOCK:
        _handed_out = time.monotonic()
        if _sweep is None:
            _sweep_in(IDLE_SECONDS)
        free = [one for one in _BUFFERS if _unseen(one)]
        found = next((one for one in free if size <= len(one) <= 2 * size), None)
        if found is None:
            _make_room(free, size)
            found = bytearray(size)
            _BUFFERS.append(found)
        return memoryview(found)[:size]


def read_into(pipe: IO[bytes], size: int) -> tuple[memoryview, int]:
    """Up to `size` bytes read from a tool's pipe into a `buffer_of`, and how many came. Blocking."""
    pixels = buffer_of(size)
    # What Python opens a process's pipe as; its declared type leaves `readinto` out.
    came = cast("io.BufferedReader", pipe).readinto(pixels)
    return pixels[:came].toreadonly(), came


def file_pixels(made: Path | None, wanted: int) -> memoryview | None:
    """A file of `wanted` bytes, read into a `buffer_of`; None where it is missing or another size."""
    if made is None or not there(made):
        return None
    with open(system_path(made), "rb", buffering=0) as handle:
        if os.fstat(handle.fileno()).st_size != wanted:
            return None
        pixels = buffer_of(wanted)
        at = 0
        while at < wanted and (got := handle.readinto(pixels[at:])):
            at += got
    return pixels.toreadonly() if at == wanted else None


def _make_room(free: list[bytearray], coming: int) -> None:
    """Drop free buffers, oldest first, until they and the one coming fit `KEPT_BYTES`."""
    held = sum(len(one) for one in free) + coming
    going: set[int] = set()
    for one in free:
        if held <= KEPT_BYTES:
            break
        held -= len(one)
        going.add(id(one))
    _BUFFERS[:] = [one for one in _BUFFERS if id(one) not in going]


def _sweep_in(seconds: float) -> None:
    """Look again after this long. Under the lock."""
    global _sweep
    _sweep = threading.Timer(seconds, _swept)
    _sweep.daemon = True
    _sweep.start()


def _swept() -> None:
    global _sweep
    with _LOCK:
        left = _handed_out + IDLE_SECONDS - time.monotonic()
        if left > 0:
            _sweep_in(left)
            return
        _sweep = None
    empty_buffers()


def empty_buffers() -> None:
    """Drop every buffer; one still looked at goes with its last view."""
    with _LOCK:
        _BUFFERS.clear()
