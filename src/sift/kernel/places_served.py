# SPDX-License-Identifier: AGPL-3.0-or-later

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

_KEPT = 4096


class NeedsACopy(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Blanks:
    edits: tuple[_Splice, ...]
    ends: tuple[int, ...]

    def over(self, at: int, chunk: bytes) -> bytes:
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
    copy: bool
    why: str = ""


_Answer = Blanks | _Refused | None
_ANSWERS: OrderedDict[tuple[str, int, int], _Answer] = OrderedDict()
_KEEPING = threading.Lock()


def _identity(path: Path, stat: os.stat_result) -> tuple[str, int, int]:
    return (str(path), stat.st_size, stat.st_mtime_ns)


def blanks_for(path: Path, stat: os.stat_result | None = None) -> Blanks | None:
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


SENT_FROM_MEMORY_BYTES = 256 * 1024 * 1024


def _whole(path: Path) -> bytes:
    if stat_whole(path).st_size > SENT_FROM_MEMORY_BYTES:
        raise places.CannotRemovePlaces("too large to send without its location")
    return read_bytes(path)


def sent_instead(
    path: Path, stat: os.stat_result | None = None, body: bytes | None = None
) -> bytes | None:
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
    at = start
    async for chunk in chunks:
        yield chunk if blanks is None else blanks.over(at, chunk)
        at += len(chunk)


def forget() -> None:
    _ANSWERS.clear()
