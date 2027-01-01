# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: tikwm says slow down in the body of its answer rather than with a proper status

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from sift.slices.download.sources import curl
from sift.slices.download.sources.errors import (
    DownloadError,
    NothingFound,
    busy_message,
    nothing_message,
)
from sift.slices.download.sources.hosts import host_matches, source_host
from sift.slices.download.sources.ratelimit import (
    DEFAULT_BACKOFF_SEC,
    LIMITER,
    middleman_backoff,
    parse_retry_after,
)
from sift.slices.download.sources.resolved import ResolvedItem, ResolvedMedia
from sift.slices.download.sources.sites.catalog import hosts_of
from sift.slices.download.sources.tuning import RunPolicy

TIKWM_API = "https://www.tikwm.com/api/"
TIKWM_ORIGIN = "https://www.tikwm.com"
TIKWM_HOST = "www.tikwm.com"
TIKWM_REFERER = "https://www.tikwm.com/"
_TIMEOUT = 30.0
_TIKTOK_HOSTS = hosts_of("tiktok")

_USERNAME_RE = re.compile(r"tiktok\.com/@([A-Za-z0-9._]+)", re.IGNORECASE)
_POST_ID_RE = re.compile(r"tiktok\.com/(?:@[^/?#]+/)?(?:video|photo)/(\d+)", re.IGNORECASE)
_RATE_LIMIT_RE = re.compile(r"\b(?:limit|rate|too many)\b", re.IGNORECASE)


def handles(url: str) -> bool:
    return host_matches(source_host(url), _TIKTOK_HOSTS)


def _username_from_url(source_url: str, data: dict[str, Any]) -> str | None:
    match = _USERNAME_RE.search(source_url)
    if match:
        return match.group(1)
    author = data.get("author")
    if isinstance(author, dict):
        uid = author.get("unique_id")
        if isinstance(uid, str) and uid:
            return uid
    return None


def _post_id(source_url: str, data: dict[str, Any]) -> str | None:
    match = _POST_ID_RE.search(source_url)
    if match:
        return match.group(1)
    said = data.get("id")
    if isinstance(said, int) and not isinstance(said, bool) and said > 0:
        return str(said)
    return said if isinstance(said, str) and said.isdecimal() else None


def _posted(data: dict[str, Any]) -> datetime | None:
    moment = data.get("create_time")
    if not isinstance(moment, int) or isinstance(moment, bool) or moment <= 0:
        return None
    try:
        return datetime.fromtimestamp(moment, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _abs_url(url: str) -> str:
    return TIKWM_ORIGIN + url if url.startswith("/") else url


def _coerce_bytes(value: Any) -> int | None:
    return value if isinstance(value, int) and value > 0 else None


def _coerce_duration(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def parse_tikwm_response(payload: dict[str, Any], source_url: str) -> ResolvedMedia:
    # quirk: tikwm can give a photo post a rendered play video beside its images
    if payload.get("code") != 0:
        raise NothingFound(nothing_message("TikTok"))

    data = payload.get("data")
    if not isinstance(data, dict):
        raise NothingFound(nothing_message("TikTok"))

    username = _username_from_url(source_url, data)
    title = data.get("title") if isinstance(data.get("title"), str) else None
    items: list[ResolvedItem] = []

    images = data.get("images")
    if isinstance(images, list) and images:
        for index, image in enumerate(images):
            if isinstance(image, str) and image:
                items.append(
                    ResolvedItem(
                        index=index,
                        url=_abs_url(image),
                        media_type="image",
                        ext=".jpg",
                        referer=TIKWM_REFERER,
                        # quirk: TikTok's signed photo links expire within seconds
                        refetch_url=source_url,
                    )
                )
    else:
        items.append(_video_item(data))

    if not items:
        raise NothingFound(nothing_message("TikTok"))

    return ResolvedMedia(
        site="TikTok",
        source_url=source_url,
        source_host="tiktok.com",
        items=items,
        username=username,
        title=title,
        post_id=_post_id(source_url, data),
        posted=_posted(data),
    )


def _video_item(data: dict[str, Any]) -> ResolvedItem:
    hdplay, play = data.get("hdplay"), data.get("play")
    if isinstance(hdplay, str) and hdplay:
        video_url, size = hdplay, _coerce_bytes(data.get("hd_size"))
    elif isinstance(play, str) and play:
        video_url, size = play, _coerce_bytes(data.get("size"))
    else:
        raise NothingFound(nothing_message("TikTok"))
    return ResolvedItem(
        index=0,
        url=_abs_url(video_url),
        media_type="video",
        ext=".mp4",
        referer=TIKWM_REFERER,
        expected_bytes=size,
        duration_sec=_coerce_duration(data.get("duration")),
    )


async def resolve_tiktok(
    url: str, *, proxy: str | None = None, policy: RunPolicy | None = None
) -> ResolvedMedia:
    for _ in range(2):
        await LIMITER.acquire(TIKWM_HOST)
        fetched = await curl.guarded_get(
            TIKWM_API,
            proxy=proxy,
            params={"url": url, "hd": "1"},
            headers={"Accept": "application/json"},
            time_limit=_TIMEOUT,
            policy=policy,
        )
        if fetched.status_code == 429:
            retry = parse_retry_after(fetched.headers.get("Retry-After"))
            LIMITER.note_retry_after(
                TIKWM_HOST, middleman_backoff(retry or DEFAULT_BACKOFF_SEC, policy)
            )
            continue
        try:
            payload = json.loads(fetched.text)
        except (ValueError, TypeError) as exc:
            raise NothingFound(nothing_message("TikTok")) from exc
        if not isinstance(payload, dict):
            raise NothingFound(nothing_message("TikTok"))
        if payload.get("code") != 0 and _RATE_LIMIT_RE.search(str(payload.get("msg") or "")):
            LIMITER.note_retry_after(TIKWM_HOST, middleman_backoff(DEFAULT_BACKOFF_SEC, policy))
            continue
        return parse_tikwm_response(payload, url)
    raise DownloadError(busy_message("TikTok"))


__all__ = ["TIKWM_REFERER", "handles", "parse_tikwm_response", "resolve_tiktok"]
