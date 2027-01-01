# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

_TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "yclid",
        "igshid",
        "igsh",
        "mc_cid",
        "mc_eid",
        "ref",
        "ref_src",
        "ref_url",
        "referrer",
        "source",
        "s",
        "si",
        "t",
        "_r",
        "is_copy_url",
        "is_from_webapp",
        "sender_device",
        "web_id",
    }
)
_TRACKING_PREFIXES = ("utm_",)

# quirk: Discord signs a media link anew on every page load and answers 404 without the signature
_SIGNED_HOSTS = frozenset({"cdn.discordapp.com", "media.discordapp.net"})
_SIGNATURE_PARAMS = frozenset({"ex", "is", "hm", "sc"})


def _is_signature(host: str, name: str) -> bool:
    return host in _SIGNED_HOSTS and name.lower() in _SIGNATURE_PARAMS


def without_signature(url: str) -> str:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host not in _SIGNED_HOSTS:
        return url
    kept = [
        (name, value) for name, value in parse_qsl(parts.query) if not _is_signature(host, name)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))


_DEFAULT_PORTS = {"http": "80", "https": "443"}


def _is_tracking(name: str, also: frozenset[str]) -> bool:
    lowered = name.lower()
    return lowered in _TRACKING_PARAMS or lowered in also or lowered.startswith(_TRACKING_PREFIXES)


def normalize_url(url: str) -> str:
    return _reduced(url, frozenset())


def _reduced(url: str, also: frozenset[str], *, drop_signature: bool = True) -> str:
    parts = urlsplit(url.strip())

    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()

    netloc = host
    if parts.port is not None and _DEFAULT_PORTS.get(scheme) != str(parts.port):
        netloc = f"{host}:{parts.port}"

    path = parts.path.rstrip("/")

    kept = [
        (name, value)
        for name, value in parse_qsl(parts.query)
        if not _is_tracking(name, also) and not (drop_signature and _is_signature(host, name))
    ]
    query = urlencode(sorted(kept))

    return urlunsplit((scheme, netloc, path, query, ""))


_RECORD_ONLY_TRACKING = frozenset({"from"})


def cleaned_for_record(url: str) -> str:
    scheme = urlsplit(url.strip()).scheme.lower()
    if scheme not in ("", "http", "https") and "." not in scheme:
        return ""
    return _reduced(url, _RECORD_ONLY_TRACKING, drop_signature=False)


INSTAGRAM_ROUTES: frozenset[str] = frozenset(
    {"p", "reel", "reels", "tv", "explore", "accounts", "direct", "s"}
)

INSTAGRAM_ROUTE_THEN_USERNAME: frozenset[str] = frozenset({"stories"})

INSTAGRAM_NOT_A_USERNAME: frozenset[str] = frozenset({"highlights"})

INSTAGRAM_WORDS: frozenset[str] = (
    INSTAGRAM_ROUTES | INSTAGRAM_ROUTE_THEN_USERNAME | INSTAGRAM_NOT_A_USERNAME
)


REFERENCE_HOSTS: frozenset[str] = frozenset(
    {
        "iafd.com",
        "indexxx.com",
        "data18.com",
        "thenude.com",
        "boobpedia.com",
        "wikipedia.org",
        "wikidata.org",
        "imdb.com",
        "adultfilmdatabase.com",
        "egafd.com",
        "eurobabeindex.com",
        "freeones.com",
        "theporndb.net",
        "stashdb.org",
        "fansdb.cc",
        "fansdb.xyz",
        "themoviedb.org",
        "babepedia.com",
        "javstash.org",
    }
)

REFERENCE_CATEGORY_WORDS = ("database", "stash-box")


def _host(address: str) -> str:
    return (urlsplit(address.strip()).hostname or "").lower()


STASH_BOX_PAGES: dict[str, str] = {
    "stashdb.org": "https://stashdb.org",
    "fansdb.cc": "https://fansdb.cc",
    "pmvstash.org": "https://pmvstash.org",
}


def stash_box_page(endpoint: str, shelf: str, remote_id: str | None) -> str | None:
    if not remote_id:
        return None
    origin = STASH_BOX_PAGES.get(_host(endpoint).removeprefix("www."))
    return None if origin is None else f"{origin}/{shelf}/{quote(remote_id, safe='')}"


def scene_page(endpoint: str, remote_id: str | None) -> str | None:
    return stash_box_page(endpoint, "scenes", remote_id)


def _on(host: str, known: str) -> bool:
    return host == known or host.endswith("." + known)


def is_a_reference_page(address: str) -> bool:
    host = _host(address)
    return bool(host) and any(_on(host, known) for known in REFERENCE_HOSTS)


def about_somebody(address: str, category: object = None) -> bool:
    named = category.get("name") if isinstance(category, dict) else None
    word = named.casefold() if isinstance(named, str) else ""
    return any(one in word for one in REFERENCE_CATEGORY_WORDS) or is_a_reference_page(address)


CREATOR_STORE_HOSTS: frozenset[str] = frozenset(
    {
        "clips4sale.com",
        "manyvids.com",
        "iwantclips.com",
        "onlyfans.com",
        "fansly.com",
        "loyalfans.com",
        "fancentro.com",
        "justfor.fans",
        "modelhub.com",
        "admireme.vip",
        "4based.com",
        "loverfans.com",
        "mydirtyhobby.com",
    }
)


def is_a_creator_store(address: str) -> bool:
    host = _host(address)
    return bool(host) and any(_on(host, known) for known in CREATOR_STORE_HOSTS)


PAGE_TABS: frozenset[str] = frozenset(
    {
        "about",
        "videos",
        "posts",
        "media",
        "featured",
        "comments",
        "submitted",
        "store",
        "items",
        "club",
        "photos",
        "shorts",
        "streams",
        "community",
        "playlists",
        "likes",
        "tagged",
        "highlights",
        "reels",
        "live",
    }
)

_YOUTUBE_ROUTES: frozenset[str] = frozenset(
    {"channel", "watch", "playlist", "shorts", "embed", "results", "feed", "live", "hashtag"}
)
_YOUTUBE_NAME_NEXT: frozenset[str] = frozenset({"c", "user"})

_RECORD_ID = re.compile(
    r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z"
)

_NUMBERED_SLUG = re.compile(r"\A\d{4,}-(?P<name>.+)\Z")


def _name_piece(host: str, pieces: list[str]) -> str:
    first = pieces[0].casefold()
    if _on(host, "youtube.com"):
        if pieces[0].startswith("@"):
            return pieces[0]
        if first in _YOUTUBE_NAME_NEXT:
            return pieces[1] if len(pieces) > 1 else ""
        return pieces[0] if len(pieces) == 1 and first not in _YOUTUBE_ROUTES else ""
    if _on(host, "manyvids.com"):
        if first == "profile":
            return pieces[2] if len(pieces) > 2 else ""
        if first == "activity":
            return pieces[1] if len(pieces) > 1 else ""
    return pieces[-1]


def username_in(address: str) -> str:
    parts = urlsplit(address.strip())
    pieces = [piece for piece in parts.path.split("/") if piece]
    while pieces and pieces[-1].casefold() in PAGE_TABS:
        pieces.pop()
    if not pieces or any("." in piece for piece in pieces[:-1]):
        return ""
    name = _name_piece((parts.hostname or "").lower(), pieces)
    if not name or name.isdecimal() or "." in name or _RECORD_ID.match(name):
        return ""
    numbered = _NUMBERED_SLUG.match(name)
    return numbered.group("name") if numbered else name
