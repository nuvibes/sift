# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from urllib.parse import urlsplit


def source_host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def host_matches(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in suffixes)


__all__ = ["host_matches", "source_host"]
