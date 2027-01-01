# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from urllib.parse import urlsplit

# quirk: SQLite cannot alter a CHECK constraint
SITES_ARE_SITES = "site"

SITES_ARE_PEOPLE = "person"

_FILES_CREATORS_AS_STUDIOS: frozenset[str] = frozenset({"pmvstash.org"})


def sites_are_for(endpoint: str) -> str:
    host = (urlsplit(endpoint).hostname or "").lower().removeprefix("www.")
    return SITES_ARE_PEOPLE if host in _FILES_CREATORS_AS_STUDIOS else SITES_ARE_SITES


_SLUGS: dict[str, str] = {
    "stashdb.org": "stashdb",
    "pmvstash.org": "pmvstash",
    "fansdb.cc": "fansdb",
}


def slug_for(endpoint: str) -> str | None:
    host = (urlsplit(endpoint).hostname or "").lower().removeprefix("www.")
    return _SLUGS.get(host)


_SPELLED: dict[str, str] = {
    "stashdb": "StashDB",
    "pmvstash": "PMVStash",
    "fansdb": "FansDB",
}

KNOWN_BOXES: tuple[tuple[str, str], ...] = tuple(
    (slug, _SPELLED[slug]) for slug in sorted(set(_SLUGS.values()))
)
