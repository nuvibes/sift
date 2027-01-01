# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from dataclasses import dataclass

SITE = "site"
STUDIO = "studio"
NOTICE = "notice"
CHANNEL = "channel"
USERNAME = "username"

SIGNATURES: tuple[tuple[str, str], ...] = (
    ("OnlyFans", "onlyfans.com"),
    ("Fansly", "fansly.com"),
)

STUDIOS: dict[str, str] = {
    "blacked.com": "Blacked",
    "blackedraw.com": "BlackedRaw",
    "vixen.com": "Vixen",
    "tushy.com": "Tushy",
    "tushyraw.com": "TushyRaw",
    "deeper.com": "Deeper",
    "slayed.com": "Slayed",
    "milfy.com": "Milfy",
    "wifey.com": "Wifey",
}

NOTICES: tuple[tuple[str, str, str], ...] = (
    ("DMCA PROTECTED CONTENT", "dmcaprotectedcontent", "OnlyFans"),
)

CHANNEL_HOST = "t.me"

TAG_OF = {
    CHANNEL: "Telegram mirror",
}

MATCHER_VERSION = 1

MAX_DISTANCE = 2

_KEPT = re.compile(r"[^a-z0-9./_-]")

_USERNAME = re.compile(r"[a-z0-9_.]{3,30}")

_ADDRESS = re.compile(r"(?<![a-z0-9.-])[a-z0-9-]+(?:\.[a-z0-9-]+)+(?![a-z0-9-])")

_AT_USERNAME = re.compile(r"@([a-z0-9_.]{3,30})")

MIN_TAIL = 8

SHORT_USERNAME = 6


@dataclass(frozen=True, slots=True)
class Mark:
    kind: str
    site: str | None
    host: str | None
    username: str | None
    distance: int
    text: str
    truncated: bool = False

    @property
    def exact(self) -> bool:
        return self.distance == 0


def _tidied(line: str) -> tuple[str, set[int]]:
    kept: list[str] = []
    breaks: set[int] = set()
    gap = False
    for character in line.lower():
        if _KEPT.match(character):
            gap = True
            continue
        if gap and kept:
            breaks.add(len(kept))
        gap = False
        kept.append(character)
    return "".join(kept), breaks


def distance_to(word: str, target: str, *, ceiling: int) -> int:
    if word == target:
        return 0
    if abs(len(word) - len(target)) > ceiling:
        return ceiling + 1
    previous = list(range(len(target) + 1))
    for index, left in enumerate(word, 1):
        row = [index]
        for column, right in enumerate(target, 1):
            row.append(
                min(
                    previous[column] + 1,
                    row[column - 1] + 1,
                    previous[column - 1] + (left != right),
                )
            )
        if min(row) > ceiling:
            return ceiling + 1
        previous = row
    return previous[-1]


def _username_after(text: str, breaks: set[int], at: int) -> str | None:
    if at >= len(text) or text[at] != "/":
        return None
    start = at + 1
    stop = min((where for where in breaks if where > start), default=len(text))
    found = _USERNAME.match(text[start:stop])
    if found is None:
        return None
    return found.group(0).strip(".") or None


def mark_in(line: str) -> Mark | None:
    text, breaks = _tidied(line)
    best = _site_in(text, breaks)
    for found in (
        _studio_in(line),
        _notice_in(text),
        _channel_in(text, breaks),
        _username_in(line),
    ):
        if found is not None and _better(found, best):
            best = found
    return best


def _site_in(text: str, breaks: set[int]) -> Mark | None:
    best: Mark | None = None
    for site, host in SIGNATURES:
        for length in range(len(host) - MAX_DISTANCE, len(host) + MAX_DISTANCE + 1):
            for start in range(0, max(0, len(text) - length) + 1):
                window = text[start : start + length]
                apart = distance_to(window, host, ceiling=MAX_DISTANCE)
                if apart > MAX_DISTANCE:
                    continue
                username = _username_after(text, breaks, start + length)
                found = Mark(
                    kind=SITE,
                    site=site,
                    host=host,
                    username=username,
                    distance=apart,
                    text=window if username is None else f"{window}/{username}",
                )
                if _better(found, best):
                    best = found
        if best is None or not best.exact:
            cut = _tail_in(text, breaks, site, host)
            if cut is not None and _better(cut, best):
                best = cut
    return best


_KIND_ORDER = {SITE: 0, STUDIO: 0, NOTICE: 1, CHANNEL: 2, USERNAME: 3}


def _rank(mark: Mark) -> tuple[int, int, int, int]:
    return (
        _KIND_ORDER[mark.kind],
        mark.distance,
        0 if mark.truncated else 1,
        0 if mark.username else 1,
    )


def _better(found: Mark, best: Mark | None) -> bool:
    return best is None or _rank(found) < _rank(best)


def _tail_in(text: str, breaks: set[int], site: str, host: str) -> Mark | None:
    for length in range(len(host) - 1, MIN_TAIL - 1, -1):
        tail = host[-length:]
        at = text.find(tail)
        while at != -1:
            username = _username_after(text, breaks, at + length)
            if username is not None:
                return Mark(
                    kind=SITE,
                    site=site,
                    host=host,
                    username=username,
                    distance=MAX_DISTANCE,
                    text=f"{tail}/{username}",
                    truncated=True,
                )
            at = text.find(tail, at + 1)
    return None


def _studio_in(line: str) -> Mark | None:
    for found in _ADDRESS.finditer(line.lower()):
        host = found.group(0)
        studio = STUDIOS.get(host)
        if studio is not None:
            return Mark(kind=STUDIO, site=studio, host=host, username=None, distance=0, text=host)
    return None


def _notice_in(text: str) -> Mark | None:
    for written, tidied, site in NOTICES:
        if tidied in text:
            return Mark(kind=NOTICE, site=site, host=None, username=None, distance=0, text=written)
    return None


def _channel_in(text: str, breaks: set[int]) -> Mark | None:
    at = text.find(CHANNEL_HOST)
    while at != -1:
        if at == 0 or at in breaks or not text[at - 1].isalnum():
            username = _username_after(text, breaks, at + len(CHANNEL_HOST))
            if username is not None:
                return Mark(
                    kind=CHANNEL,
                    site=None,
                    host=CHANNEL_HOST,
                    username=username,
                    distance=0,
                    text=f"{CHANNEL_HOST}/{username}",
                )
        at = text.find(CHANNEL_HOST, at + 1)
    return None


def _username_in(line: str) -> Mark | None:
    found = _AT_USERNAME.search(line.lower())
    if found is None:
        return None
    username = found.group(1).strip(".")
    if len(username) < 3:
        return None
    return Mark(
        kind=USERNAME, site=None, host=None, username=username, distance=0, text=f"@{username}"
    )


def best_mark(lines: list[str]) -> Mark | None:
    best: Mark | None = None
    for line in lines:
        found = mark_in(line)
        if found is not None and _better(found, best):
            best = found
    return best


def tags_in(lines: list[str]) -> list[str]:
    kinds = set()
    for line in lines:
        text, breaks = _tidied(line)
        found = _channel_in(text, breaks)
        if found is not None:
            kinds.add(found.kind)
    return [TAG_OF[kind] for kind in TAG_OF if kind in kinds]


def nearest_username(name: str, known: list[str]) -> str | None:
    folded = name.lower()
    for candidate in known:
        if candidate.lower() == folded:
            return candidate
    if len(folded) <= SHORT_USERNAME:
        return None
    nearest: str | None = None
    for candidate in known:
        if distance_to(folded, candidate.lower(), ceiling=1) <= 1:
            if nearest is not None:
                return None
            nearest = candidate
    return nearest
