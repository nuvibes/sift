# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path

from sift.kernel.long_paths import system_path


@dataclass(frozen=True, slots=True)
class Facts:
    site: str | None = None
    username: str | None = None
    original: str = "download"
    when: datetime | None = None
    id: str | None = None
    n: int | None = None
    title: str | None = None
    posted: datetime | date | None = None


TOKENS: dict[str, str] = {
    "site": "The Site the file came from, for example YouTube.",
    "creator": "The username that posted the file. This is empty if the Site doesn't show it.",
    "name": "The file's original name, which is often its title on the Site.",
    "date": "The date you downloaded the file, such as 2026-08-13.",
    "time": "The time you downloaded the file, such as 14-05.",
    "id": "The post's ID on the Site, such as 7401234567890123456. This is empty if the"
    " Site doesn't have one.",
    "n": "The file's number in a post with several files, such as 1, 2, 3. This is empty"
    " if the post only has one file.",
    "title": "The post's title or caption, if it has one.",
    "posted": (
        "The date someone posted the file, such as 2026-08-13. This is empty if the Site"
        " doesn't show it."
    ),
}

TOKEN = re.compile(r"\{(\w+)\}")


_UNSAFE = re.compile(r"[^A-Za-z0-9._ (){}\-]+")

_DOT_RUN = re.compile(r"\.{2,}")

_MAX_LENGTH = 120


def fill(template: str, facts: Facts) -> str:
    if not template.strip():
        return ""

    def replace(found: re.Match[str]) -> str:
        word = found.group(1).lower()
        if word not in TOKENS:
            return found.group(0)
        return _value(word, facts)

    return _tidy(TOKEN.sub(replace, template))


def without_unsafe(template: str) -> str:
    return _UNSAFE.sub(" ", template)


def _value(word: str, facts: Facts) -> str:
    when = _local_time(facts.when)
    filled = {
        "site": facts.site or "",
        "creator": facts.username or "",
        "name": facts.original,
        "date": when.strftime("%Y-%m-%d"),
        "time": when.strftime("%H-%M"),
        "id": facts.id or "",
        "n": "" if facts.n is None else str(facts.n),
        "title": facts.title or "",
        "posted": _posted(facts.posted),
    }
    return filled[word]


def _posted(posted: datetime | date | None) -> str:
    if posted is None:
        return ""
    if isinstance(posted, datetime):
        return _local_time(posted).strftime("%Y-%m-%d")
    return posted.strftime("%Y-%m-%d")


_DEVICE_ZONE: tzinfo | None = None


def _local_time(when: datetime | None = None) -> datetime:
    return (when or datetime.now(UTC)).astimezone(_DEVICE_ZONE)


def _tidy(name: str) -> str:
    cleaned = _DOT_RUN.sub(".", _UNSAFE.sub(" ", name))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .-_")
    cleaned = re.sub(r"\s*-\s*-\s*", " - ", cleaned).strip(" .-_")
    cleaned = re.sub(r"\s*\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\s*-\s*-\s*", " - ", cleaned).strip(" .-_")
    return cleaned[:_MAX_LENGTH].strip(" .-_")


def numbered(stem: str, nth: int) -> str:
    return f"{stem}-{nth}"


MOST_COLLISIONS = 500


def free_name(path: Path, stem: str) -> Path | None:
    target = path.with_name(f"{stem}{path.suffix}")
    if target == path:
        return None
    if not os.path.exists(system_path(target)):
        return target
    for nth in range(1, MOST_COLLISIONS + 1):
        candidate = path.with_name(f"{numbered(stem, nth)}{path.suffix}")
        if candidate == path:
            return None
        if not os.path.exists(system_path(candidate)):
            return candidate
    return None


__all__ = [
    "MOST_COLLISIONS",
    "TOKEN",
    "TOKENS",
    "Facts",
    "fill",
    "free_name",
    "numbered",
    "without_unsafe",
]
