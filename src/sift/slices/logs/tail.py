# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MOST_LINES = 500

LINE_CAP = 4000

_BLOCK = 64 * 1024

_HELD_MOST = 4 * _BLOCK


_CUT = " ... "


def capped(text: str) -> str:
    if len(text) <= LINE_CAP:
        return text
    try:
        held: Any = json.loads(text)
    except ValueError:
        return text[:LINE_CAP]
    if not isinstance(held, dict):
        return text[:LINE_CAP]
    while len(shown := json.dumps(held)) > LINE_CAP:
        longest = max(
            (key for key in held if isinstance(held[key], str)),
            key=lambda k: len(held[k]),
            default=None,
        )
        whole = "" if longest is None else held[longest].replace(_CUT, "")
        if len(whole) <= len(_CUT):
            return text[:LINE_CAP]
        over = len(shown) - LINE_CAP + len(_CUT)
        kept = max(len(whole) - over, len(whole) // 2)
        held[longest] = whole[: kept // 2] + _CUT + whole[len(whole) - (kept - kept // 2) :]
    return shown


def tail_of(path: Path, lines: int) -> list[str]:
    return newest_matching([path], lines).lines


@dataclass(frozen=True, slots=True)
class Tail:
    lines: list[str]
    read_bytes: int
    whole: bool


SEARCH_BUDGET = 32 * 1024 * 1024


def newest_matching(
    paths: Sequence[Path],
    lines: int,
    keep: Callable[[str], bool] | None = None,
    *,
    budget: int | None = None,
    within: bytes | None = None,
) -> Tail:
    wanted = max(0, min(lines, MOST_LINES))
    if wanted == 0:
        return Tail(lines=[], read_bytes=0, whole=True)
    reading = _Reading(wanted, keep, budget, within)
    for path in paths:
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size == 0 or not path.is_file():
            continue
        found = reading.backwards(path, size)
        if found is not None:
            return found
    return reading.done(whole=True)


class _Reading:
    def __init__(
        self,
        wanted: int,
        keep: Callable[[str], bool] | None,
        budget: int | None,
        within: bytes | None = None,
    ) -> None:
        self.wanted = wanted
        self.keep = keep
        self.budget = budget
        self.within = within
        self.kept: list[str] = []
        self.spent = 0

    def _passed_over(self, block: bytes) -> bool:
        return self.within is not None and self.within not in block.lower() and b"\\u" not in block

    def take(self, piece: bytes) -> bool:
        text = piece.decode("utf-8", errors="replace").rstrip("\r")
        if not text.strip():
            return False
        if self.keep is None or self.keep(text):
            self.kept.append(capped(text))
        return len(self.kept) >= self.wanted

    def done(self, whole: bool) -> Tail:
        return Tail(lines=self.kept[::-1], read_bytes=self.spent, whole=whole)

    def backwards(self, path: Path, size: int) -> Tail | None:
        at = size
        carry = b""
        try:
            with path.open("rb") as handle:
                while at > 0:
                    if self.budget is not None and self.spent >= self.budget:
                        return self.done(whole=False)
                    step = min(_BLOCK, at)
                    at -= step
                    handle.seek(at, os.SEEK_SET)
                    held = handle.read(step)
                    self.spent += len(held)
                    joined = held + carry
                    if self._passed_over(joined):
                        cut = joined.find(b"\n")
                        carry = (joined if cut < 0 else joined[:cut])[:_HELD_MOST]
                        continue
                    pieces = joined.split(b"\n")
                    carry = pieces[0]
                    for piece in reversed(pieces[1:]):
                        if self.take(piece):
                            return self.done(whole=False)
                    if len(carry) > _HELD_MOST:
                        carry = carry[:_HELD_MOST]
        except OSError:
            return Tail(lines=[], read_bytes=self.spent, whole=False)
        if self.take(carry):
            return self.done(whole=False)
        return None
