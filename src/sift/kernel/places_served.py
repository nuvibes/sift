# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file as somebody who is not an admin receives it: every place blanked where it lies.

The door's edits (`places.planned`) are worked out once per set of bytes, by path, size and the time
it was written, and kept. Nearly every edit keeps the file's length, so it is laid over the bytes as
they are read: a range, a size and a seek stay what they were and nothing is copied. A file whose
edits change its length is sent as the door's copy (`NeedsACopy`), and a file whose tables cannot be
read far enough to be sure is not sent at all (`places.CannotRemovePlaces`).
"""

from __future__ import annotations

import os
import threading
from bisect import bisect_right
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from sift.kernel import places
from sift.kernel.long_paths import read_bytes, stat_whole
from sift.kernel.places_pictures import _Splice

#: How many files' answers are kept: the oldest go first.
_KEPT = 4096


class NeedsACopy(Exception):
    """This file's places cannot be blanked at its own length: send the door's copy."""


@dataclass(frozen=True, slots=True)
class Blanks:
    """Where a file's places lie, and the bytes laid over them, in order and never overlapping."""

    edits: tuple[_Splice, ...]
    #: Where each edit ends, for finding the first one a chunk reaches.
    ends: tuple[int, ...]

    def over(self, at: int, chunk: bytes) -> bytes:
        """`chunk`, read from offset `at`, with every edit that reaches it laid over it."""
        stop = at + len(chunk)
        out: bytearray | None = None
        for one in self.edits[bisect_right(self.ends, at) :]:
            if one.start >= stop:
                break
            if out is None:
                out = bytearray(chunk)
            low, high = max(one.start, at), min(one.end, stop)
            out[low - at : high - at] = one.data[low - one.start : high - one.start]
        return chunk if out is None else bytes(out)


@dataclass(frozen=True, slots=True)
class _Refused:
    """Kept for a file that needs a copy (`copy`), or cannot be read (`why`)."""

    copy: bool
    why: str = ""


#: An answer kept: no place (None), the blanks, or why the file is not sent as it lies.
_Answer = Blanks | _Refused | None
_ANSWERS: OrderedDict[tuple[str, int, int], _Answer] = OrderedDict()
#: Several files are read at one time, each on a thread of its own.
_KEEPING = threading.Lock()


def _identity(path: Path, stat: os.stat_result) -> tuple[str, int, int]:
    return (str(path), stat.st_size, stat.st_mtime_ns)


def blanks_for(path: Path, stat: os.stat_result | None = None) -> Blanks | None:
    """The blanks for this file, or None when it carries no place and is sent as it is. Blocking.

    Raises `NeedsACopy`, or `places.CannotRemovePlaces` when nobody can say it carries none.
    """
    key = _identity(path, stat_whole(path) if stat is None else stat)
    with _KEEPING:
        known = key in _ANSWERS
        if known:
            _ANSWERS.move_to_end(key)
            answer = _ANSWERS[key]
    if not known:
        answer = _worked_out(path)
        with _KEEPING:
            _ANSWERS[key] = answer
            if len(_ANSWERS) > _KEPT:
                _ANSWERS.popitem(last=False)
    if isinstance(answer, _Refused):
        if answer.copy:
            raise NeedsACopy
        raise places.CannotRemovePlaces(answer.why)
    return answer


def _worked_out(path: Path) -> _Answer:
    try:
        edits = places.planned(path)
    except places.CannotRemovePlaces as refusal:
        return _Refused(copy=False, why=str(refusal))
    if not edits:
        return None
    if any(len(one.data) != one.end - one.start for one in edits):
        return _Refused(copy=True)
    return Blanks(edits=tuple(edits), ends=tuple(one.end for one in edits))


#: The largest file sent with its place taken out in memory, rather than refused.
SENT_FROM_MEMORY_BYTES = 256 * 1024 * 1024


def _whole(path: Path) -> bytes:
    if stat_whole(path).st_size > SENT_FROM_MEMORY_BYTES:
        raise places.CannotRemovePlaces("too large to send without its location")
    return read_bytes(path)


def sent_instead(
    path: Path, stat: os.stat_result | None = None, body: bytes | None = None
) -> bytes | None:
    """The bytes to send in place of a file Sift made itself, when it carries a place; None when
    it does not. `body` is the file's bytes when already read. Raises
    `places.CannotRemovePlaces` for a file nobody can say carries none. Blocking."""
    try:
        blanks = blanks_for(path, stat)
    except NeedsACopy:
        return places.without_places(_whole(path) if body is None else body)
    if blanks is None:
        return None
    return blanks.over(0, _whole(path) if body is None else body)


async def blanked(
    chunks: AsyncIterator[bytes], start: int, blanks: Blanks | None
) -> AsyncIterator[bytes]:
    """The chunks of a read that began at `start`, with the blanks laid over them."""
    at = start
    async for chunk in chunks:
        yield chunk if blanks is None else blanks.over(at, chunk)
        at += len(chunk)


def forget() -> None:
    """Drop every kept answer: for a test that writes a file twice within one clock tick."""
    _ANSWERS.clear()
