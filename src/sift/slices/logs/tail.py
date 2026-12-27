# SPDX-License-Identifier: AGPL-3.0-or-later
"""The last few lines of a file, read backwards in blocks from its end, never the whole file."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: How many lines one request may ask for. A screenful is tens; this is generous and is a bound.
MOST_LINES = 500

#: Truncated rather than dropped: a line that is too long is usually the interesting one.
LINE_CAP = 4000

#: Sixty-four kilobytes holds a few hundred ordinary lines, so most requests are one read.
_BLOCK = 64 * 1024

#: How much of one line is held while it is read: a failure with its traceback is a whole record.
_HELD_MOST = 4 * _BLOCK


#: Where the middle of a long value was.
_CUT = " ... "


def capped(text: str) -> str:
    """`text` within `LINE_CAP`. A record gives up the middle of its longest values and stays a
    record: a traceback's last line names the failure. Any other line is cut at the cap."""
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
        # An escaped character is longer written out than held, so the cut is never the whole way.
        over = len(shown) - LINE_CAP + len(_CUT)
        kept = max(len(whole) - over, len(whole) // 2)
        held[longest] = whole[: kept // 2] + _CUT + whole[len(whole) - (kept - kept // 2) :]
    return shown


def tail_of(path: Path, lines: int) -> list[str]:
    """The last `lines` complete lines of one file, oldest first; nothing if it is not there."""
    return newest_matching([path], lines).lines


@dataclass(frozen=True, slots=True)
class Tail:
    """What a backwards read found, and how much of the log it had to look through to find it."""

    #: The lines kept, oldest first.
    lines: list[str]
    #: How many bytes were read to find them. The cost, and what a screen says it searched.
    read_bytes: int
    #: Whether the read reached the oldest line, so fewer lines than asked means there are no more.
    whole: bool


#: How much one filtered read may look through: a filter can match nothing (see `whole`).
SEARCH_BUDGET = 32 * 1024 * 1024


def newest_matching(
    paths: Sequence[Path],
    lines: int,
    keep: Callable[[str], bool] | None = None,
    *,
    budget: int | None = None,
    within: bytes | None = None,
) -> Tail:
    """The newest `lines` lines `keep` accepts, across `paths` (newest file first), oldest first.

    Read from the end in blocks, at most `budget` bytes (then `whole=False`); a file that cannot
    be read is an empty answer, never a raise on the screen that is looking for what went wrong.
    `within`, lower case, is bytes every kept line holds, so a block without them is not split.
    """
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
    """One tail read: the lines kept so far, newest first, and the bytes spent."""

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
        """Whether no line in `block` can match. An escaped character may fold to the search's own
        letters (a sharp s to "ss"), so a block holding one is always read line by line."""
        return self.within is not None and self.within not in block.lower() and b"\\u" not in block

    def take(self, piece: bytes) -> bool:
        """Judge one whole line. True once there are enough."""
        text = piece.decode("utf-8", errors="replace").rstrip("\r")
        if not text.strip():
            return False
        # Judged whole: a record cut short is no record, and a level filter would drop it.
        if self.keep is None or self.keep(text):
            self.kept.append(capped(text))
        return len(self.kept) >= self.wanted

    def done(self, whole: bool) -> Tail:
        return Tail(lines=self.kept[::-1], read_bytes=self.spent, whole=whole)

    def backwards(self, path: Path, size: int) -> Tail | None:
        """Read one file from its end; the answer once it is settled, else None for the next."""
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
                        # No whole line here can match; only the front, still partial, goes on.
                        cut = joined.find(b"\n")
                        carry = (joined if cut < 0 else joined[:cut])[:_HELD_MOST]
                        continue
                    pieces = joined.split(b"\n")
                    # The first piece is only whole if this read reached the start of the file.
                    carry = pieces[0]
                    for piece in reversed(pieces[1:]):
                        if self.take(piece):
                            return self.done(whole=False)
                    if len(carry) > _HELD_MOST:
                        # Reading backwards prepends to a line, so its front is kept and shown.
                        carry = carry[:_HELD_MOST]
        except OSError:
            return Tail(lines=[], read_bytes=self.spent, whole=False)
        if self.take(carry):
            return self.done(whole=False)
        return None
