# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import html as markup
from dataclasses import dataclass, field

HEAD_CHARS = 512 * 1024

_RAW = (b"script", b"style")

_NAME_END = b" \t\n\r\f/>"
_LONGEST_NAME = 16

_LONGEST_TAG = 8192


@dataclass(frozen=True, slots=True)
class Tag:
    name: str
    attributes: dict[str, str] = field(default_factory=dict)
    body: str = ""


def tags(
    page: str | bytes,
    names: frozenset[str],
    *,
    naming: tuple[str, ...] = (),
    limit: int = HEAD_CHARS,
) -> list[Tag]:
    raw = page[:limit].encode("utf-8", "replace") if isinstance(page, str) else page[:limit]
    low = raw.lower()
    wanted = {name.encode() for name in names}
    needles = tuple(one.lower().encode() for one in naming)
    found: list[Tag] = []
    at = 0
    while (start := low.find(b"<", at)) >= 0:
        if low.startswith(b"<!--", start):
            close = low.find(b"-->", start + 4)
            if close < 0:
                break
            at = close + 3
            continue
        name_end = _name_end(low, start + 1)
        name = low[start + 1 : name_end]
        end = low.find(b">", name_end)
        if end < 0:
            break
        at = end + 1
        if not name or not name[:1].isalpha():
            continue
        body = b""
        if name in _RAW:
            close = low.find(b"</" + name, at)
            if close < 0:
                break
            body, at = raw[at:close], close
        if name not in wanted or end - name_end > _LONGEST_TAG:
            continue
        if not needles or any(one in low[name_end:end] for one in needles):
            found.append(_tag(name, raw[name_end:end], body))
    return found


def _name_end(low: bytes, at: int) -> int:
    end, stop = at, min(len(low), at + _LONGEST_NAME)
    while end < stop and low[end] not in _NAME_END:
        end += 1
    return end


def _tag(name: bytes, inside: bytes, body: bytes) -> Tag:
    text = inside.decode("utf-8", "replace")
    return Tag(
        name=name.decode(),
        attributes=attributes(text),
        body=body.decode("utf-8", "replace"),
    )


def attributes(inside: str) -> dict[str, str]:
    # quirk: A browser keeps the first of an attribute written twice in one tag
    found: dict[str, str] = {}
    at, size = 0, len(inside)
    while at < size:
        while at < size and (inside[at] in " \t\n\r\f/"):
            at += 1
        start = at
        while at < size and inside[at] not in " \t\n\r\f/=":
            at += 1
        key = inside[start:at].lower()
        while at < size and inside[at] in " \t\n\r\f":
            at += 1
        value = ""
        if at < size and inside[at] == "=":
            value, at = _value(inside, at + 1)
        if key and key not in found:
            found[key] = markup.unescape(value)
    return found


def _value(inside: str, at: int) -> tuple[str, int]:
    size = len(inside)
    while at < size and inside[at] in " \t\n\r\f":
        at += 1
    if at < size and inside[at] in "\"'":
        close = inside.find(inside[at], at + 1)
        close = size if close < 0 else close
        return inside[at + 1 : close], close + 1
    start = at
    while at < size and inside[at] not in " \t\n\r\f":
        at += 1
    return inside[start:at], at


__all__ = ["HEAD_CHARS", "Tag", "attributes", "tags"]
