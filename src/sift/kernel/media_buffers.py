# SPDX-License-Identifier: AGPL-3.0-or-later
"""Buffers for raw pixels, used again once nobody looks at them.

A picture is tens of megabytes, and the system zeroes each page of a new buffer as it is first
written: several times the cost of the reading.
"""

from __future__ import annotations

import io
import os
import sys
import threading
from pathlib import Path
from typing import IO, cast

#: Bytes of free buffers kept for the next pictures.
KEPT_BYTES = 256 << 20

#: Smaller ones are not kept.
LEAST_BYTES = 1 << 20

_BUFFERS: list[bytearray] = []
_LOCK = threading.Lock()


def _unseen(held: list[bytearray]) -> list[bytearray]:
    """The buffers only `held` refers to: a view, or an array on one, holds one more."""
    # Three: the list, `one` and the count's argument.
    return [one for one in held if sys.getrefcount(one) == 3]


def buffer_of(size: int) -> memoryview:
    """`size` writable bytes, in a free buffer near the size if there is one; free again once
    the view and everything made from it is gone."""
    if size < LEAST_BYTES:
        return memoryview(bytearray(size))
    with _LOCK:
        free = _unseen(_BUFFERS)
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
    if made is None or not made.exists():
        return None
    with made.open("rb", buffering=0) as handle:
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


def empty_buffers() -> None:
    """Drop every buffer; one still looked at goes with its last view."""
    with _LOCK:
        _BUFFERS.clear()
