# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: RedGIFs' API refuses a request that is given a user agent

from __future__ import annotations

import contextlib
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sift.slices.download.sources import curl
from sift.slices.download.sources.hosts import host_matches, source_host
from sift.slices.download.sources.sites.catalog import hosts_of
from sift.slices.download.sources.tuning import RunPolicy

_API = "https://api.redgifs.com/v2"
_AUTH_URL = f"{_API}/auth/temporary"
_GIF_URL = _API + "/gifs/{gif_id}"
_REDGIFS_HOSTS = hosts_of("redgifs")
_WATCH_RE = re.compile(r"redgifs\.(?:com|app)/(?:ifr|watch|embed)/([A-Za-z0-9]+)", re.IGNORECASE)
_USERS_RE = re.compile(r"redgifs\.(?:com|app)/users/([A-Za-z0-9._-]+)", re.IGNORECASE)
_ID_RE = re.compile(r"^[A-Za-z0-9]{5,}$")
_VARIANT_SUFFIX_RE = re.compile(
    r"-(?:mobile|silent|large|small|poster|thumb|thumbs|hd|sd|min|max)$", re.IGNORECASE
)
_RESERVED = frozenset(
    {"watch", "ifr", "embed", "users", "gifs", "i", "gallery", "browse", "tags", "search", "u"}
)


def handles(url: str) -> bool:
    return host_matches(source_host(url), _REDGIFS_HOSTS)


def _username_on_users_page(url: str) -> str | None:
    match = _USERS_RE.search(url)
    return match.group(1) if match else None


def extract_gif_id(url: str) -> str | None:
    parts = urlsplit(url)
    watch = _WATCH_RE.search(url)
    if watch:
        return watch.group(1).lower()
    query_gif = parse_qs(parts.query).get("gif")
    if query_gif and query_gif[0]:
        return query_gif[0].lower()
    segments = [segment for segment in parts.path.split("/") if segment]
    if not segments or segments[0].lower() == "users":
        return None
    stem = _VARIANT_SUFFIX_RE.sub("", segments[-1].rsplit(".", 1)[0])
    if stem.lower() in _RESERVED or not _ID_RE.match(stem):
        return None
    return stem.lower()


async def _fetch_uploader(gif_id: str, proxy: str | None, policy: RunPolicy | None) -> str | None:
    auth = await curl.guarded_get(_AUTH_URL, user_agent=None, proxy=proxy, policy=policy)
    if auth.status_code != 200:
        return None
    token = json.loads(auth.text).get("token") if auth.text else None
    if not isinstance(token, str) or not token:
        return None
    fetched = await curl.guarded_get(
        _GIF_URL.format(gif_id=gif_id),
        proxy=proxy,
        policy=policy,
        headers={"Authorization": f"Bearer {token}"},
        user_agent=None,
    )
    if fetched.status_code != 200:
        return None
    data: Any = json.loads(fetched.text)
    gif = data.get("gif") if isinstance(data, dict) else None
    name = gif.get("userName") if isinstance(gif, dict) else None
    return name if isinstance(name, str) and name else None


async def resolve_username(
    url: str, *, proxy: str | None = None, policy: RunPolicy | None = None
) -> str | None:
    users = _username_on_users_page(url)
    if users:
        return users
    gif_id = extract_gif_id(url)
    if gif_id is None:
        return None
    with contextlib.suppress(Exception):
        return await _fetch_uploader(gif_id, proxy, policy)
    return None


__all__ = ["extract_gif_id", "handles", "resolve_username"]
