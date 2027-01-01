# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sift.slices.download.sources.hosts import host_matches, source_host
from sift.slices.download.sources.resolved import ResolvedItem, ResolvedMedia
from sift.slices.download.sources.sites.catalog import hosts_of

SITE_X = "X"

_X_HOSTS = hosts_of("x")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_RESERVED = frozenset(
    {
        "i",
        "web",
        "home",
        "explore",
        "notifications",
        "messages",
        "settings",
        "search",
        "hashtag",
        "compose",
        "intent",
        "share",
        "login",
        "signup",
        "account",
        "tos",
        "privacy",
        "about",
    }
)


def handles(url: str) -> bool:
    return host_matches(source_host(url), _X_HOSTS)


def extract_username(url: str) -> str | None:
    segments = [segment for segment in urlsplit(url).path.split("/") if segment]
    if len(segments) >= 3 and segments[1].lower() == "status":
        user = segments[0]
        if user.lower() in _RESERVED:
            return None
        return user if _USERNAME_RE.match(user) else None
    return None


def extract_post_id(url: str) -> str | None:
    segments = [segment for segment in urlsplit(url).path.split("/") if segment]
    if len(segments) >= 3 and segments[1].lower() == "status" and segments[2].isdecimal():
        return segments[2]
    return None


_X_EPOCH_MS = 1288834974657
_TIME_SHIFT = 22
_FIRST_SNOWFLAKE = 29700859247


def posted_from_post_id(post_id: str | None) -> datetime | None:
    if post_id is None or not post_id.isdecimal():
        return None
    try:
        number = int(post_id)
        if number < _FIRST_SNOWFLAKE:
            return None
        return datetime.fromtimestamp(((number >> _TIME_SHIFT) + _X_EPOCH_MS) / 1000, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def resolve_x(url: str) -> ResolvedMedia:
    host = source_host(url)
    item = ResolvedItem.subprocess(source_url=url, backend="gallerydl", fallback_backend="ytdlp")
    return ResolvedMedia(
        site=SITE_X,
        source_url=url,
        source_host=host,
        items=[item],
        username=extract_username(url),
        post_id=extract_post_id(url),
        posted=posted_from_post_id(extract_post_id(url)),
    )


__all__ = [
    "SITE_X",
    "extract_post_id",
    "extract_username",
    "handles",
    "posted_from_post_id",
    "resolve_x",
]
