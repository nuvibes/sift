# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: A Discord attachment's ID holds the milliseconds since 2015 in its top bits

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlsplit

from sift.slices.download.sources.hosts import host_matches, source_host
from sift.slices.download.sources.sites.catalog import hosts_of

_DISCORD_EPOCH_MS = 1_420_070_400_000

_TIME_SHIFT = 22

_DISCORD_HOSTS = hosts_of("discord")


def posted_from_link(url: str) -> datetime | None:
    if not host_matches(source_host(url), _DISCORD_HOSTS):
        return None
    segments = [segment for segment in urlsplit(url).path.split("/") if segment]
    if len(segments) < 3 or segments[0] != "attachments" or not segments[2].isdecimal():
        return None
    # quirk: Python's int refuses a string of thousands of digits, with a ValueError
    try:
        moment_ms = (int(segments[2]) >> _TIME_SHIFT) + _DISCORD_EPOCH_MS
        return datetime.fromtimestamp(moment_ms / 1000, UTC)
    except (OverflowError, OSError, ValueError):
        return None


__all__ = ["posted_from_link"]
