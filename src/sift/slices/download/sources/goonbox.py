# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sift.slices.download.sources import curl
from sift.slices.download.sources.hosts import host_matches, source_host
from sift.slices.download.sources.ratelimit import Pacer
from sift.slices.download.sources.resolved import ResolvedItem, ResolvedMedia
from sift.slices.download.sources.sites.catalog import hosts_of
from sift.slices.download.sources.sites.common import guess_type_and_ext
from sift.slices.download.sources.tuning import RunPolicy

_SITE = "GoonBox"

_HOSTS = hosts_of("goonbox")
_CDN_HOSTS = ("cuckcapital.cr",)

_IMAGE_ID_RE = re.compile(r"^/(?:img|image)/([^/?#]+)", re.IGNORECASE)
_ALBUM_ID_RE = re.compile(r"^/(?:a|album)/([^/?#]+)", re.IGNORECASE)

_MAX_ALBUM_PAGES = 200


def handles(url: str) -> bool:
    return host_matches(source_host(url), _HOSTS)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/", "", ""))


def _item(index: int, image: Any, page_url: str) -> ResolvedItem | None:
    if not isinstance(image, dict):
        return None
    url = image.get("original_url")
    if not isinstance(url, str) or not url:
        return None
    name = image.get("original_filename")
    filename = name if isinstance(name, str) and name else None
    media_type, guessed_ext = guess_type_and_ext(url, filename)
    ext = image.get("extension")
    size = image.get("size_bytes")
    return ResolvedItem(
        index=index,
        url=url,
        media_type=media_type,
        ext=(f".{ext}" if isinstance(ext, str) and ext else "") or guessed_ext or ".jpg",
        referer=_origin(page_url),
        filename=filename,
        expected_bytes=size if isinstance(size, int) else None,
    )


async def _get_json(url: str, proxy: str | None, policy: RunPolicy | None) -> Any:
    fetched = await curl.guarded_get(url, proxy=proxy, policy=policy)
    if fetched.status_code != 200:
        return None
    try:
        return json.loads(fetched.text)
    except ValueError:
        return None


async def _resolve_image(
    image_id: str, page_url: str, proxy: str | None, policy: RunPolicy | None
) -> list[ResolvedItem]:
    data = await _get_json(f"{_origin(page_url)}api/images/{image_id}", proxy, policy)
    if isinstance(data, dict):
        item = _item(0, data.get("image"), page_url)
        if item is not None:
            return [item]
    return []


async def _resolve_album(
    album_id: str, page_url: str, proxy: str | None, policy: RunPolicy | None
) -> list[ResolvedItem]:
    origin = _origin(page_url)
    images: list[Any] = []
    pacer = Pacer.for_policy(policy) if policy is not None else None
    page = 1
    while page <= _MAX_ALBUM_PAGES:
        if pacer is not None:
            await pacer.wait()
        data = await _get_json(f"{origin}api/albums/{album_id}?page={page}", proxy, policy)
        if not isinstance(data, dict):
            break
        batch = data.get("images")
        if isinstance(batch, list):
            images.extend(batch)
        pagination = data.get("pagination")
        if not isinstance(pagination, dict):
            break
        current = pagination.get("current_page")
        last = pagination.get("last_page")
        if not isinstance(current, int) or not isinstance(last, int) or current >= last:
            break
        page += 1

    items: list[ResolvedItem] = []
    for image in images:
        item = _item(len(items), image, page_url)
        if item is not None:
            items.append(item)
    return items


async def resolve_goonbox(
    url: str, *, proxy: str | None = None, policy: RunPolicy | None = None
) -> ResolvedMedia:
    host = source_host(url)
    path = urlsplit(url).path

    items: list[ResolvedItem] = []
    with contextlib.suppress(Exception):
        if host_matches(host, _CDN_HOSTS):
            item = _item(0, {"original_url": url}, url)
            items = [item] if item is not None else []
        elif album := _ALBUM_ID_RE.match(path):
            items = await _resolve_album(album.group(1), url, proxy, policy)
        elif image := _IMAGE_ID_RE.match(path):
            items = await _resolve_image(image.group(1), url, proxy, policy)

    if not items:
        items = [
            ResolvedItem.subprocess(source_url=url, backend="gallerydl", fallback_backend="ytdlp")
        ]

    return ResolvedMedia(site=_SITE, source_url=url, source_host=host, items=items)


__all__ = ["handles", "resolve_goonbox"]
