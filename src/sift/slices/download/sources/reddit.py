# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import html
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple
from urllib.parse import urlsplit, urlunsplit

from sift.slices.download.sources import cookie_health, curl
from sift.slices.download.sources.hosts import host_matches, source_host
from sift.slices.download.sources.resolved import ResolvedItem, ResolvedMedia
from sift.slices.download.sources.sites.catalog import hosts_of
from sift.slices.download.sources.sites.common import guess_type_and_ext, load_cookie_jar
from sift.slices.download.sources.tuning import RunPolicy

_REDDIT_HOSTS = hosts_of("reddit")
_REDDIT_REFERER = "https://www.reddit.com/"
# quirk: Reddit's media CDN serves an HTML consent page unless the request names a matching media type
_ACCEPT_VIDEO = "video/*,*/*;q=0.8"
_ACCEPT_GIF = "image/gif,image/*,*/*;q=0.8"

_REDGIFS_EMBED_RE = re.compile(
    r"https?://(?:www\.)?redgifs\.com/(?:watch|ifr|embed)/([A-Za-z0-9]+)", re.IGNORECASE
)
_SUBREDDIT_RE = re.compile(r"/r/([A-Za-z0-9_]{2,21})(?:[/?#]|$)")
_POST_ID_RE = re.compile(r"/comments/([a-z0-9]{1,12})(?:[/?#]|$)", re.IGNORECASE)
_VIDEO_POST_HINTS = frozenset({"hosted:video", "rich:video"})

RedditMediaKind = Literal["video", "gif", "image"]


class RedditMedia(NamedTuple):
    url: str
    kind: RedditMediaKind


class RedditPost(NamedTuple):
    title: str | None = None
    post_id: str | None = None
    posted: datetime | None = None


def handles(url: str) -> bool:
    return host_matches(source_host(url), _REDDIT_HOSTS)


def _subreddit_from_url(url: str) -> str | None:
    match = _SUBREDDIT_RE.search(urlsplit(url).path)
    return match.group(1) if match else None


def _unescape(url: str) -> str:
    return html.unescape(url)


def _kind_from_url(url: str) -> RedditMediaKind | None:
    media_type, _ext = guess_type_and_ext(url, None)
    if media_type in ("video", "gif", "image"):
        return media_type
    return None


def _gallery_media(entry: Any) -> RedditMedia | None:
    if not isinstance(entry, dict):
        return None
    source = entry.get("s") or {}
    mp4 = source.get("mp4")
    if isinstance(mp4, str) and mp4:
        return RedditMedia(mp4, "video")
    gif = source.get("gif")
    if isinstance(gif, str) and gif:
        return RedditMedia(gif, "gif")
    still = source.get("u")
    if isinstance(still, str) and still:
        return RedditMedia(still, "image")
    previews = entry.get("p")
    if previews:
        preview_url = previews[-1].get("u")
        if isinstance(preview_url, str) and preview_url:
            return RedditMedia(preview_url, "image")
    return None


def collect_reddit_images(post: Any, out: list[RedditMedia]) -> None:
    if not isinstance(post, dict):
        return
    if "gallery_data" in post and "media_metadata" in post:
        items = (post.get("gallery_data") or {}).get("items", [])
        meta = post.get("media_metadata") or {}
        for item in items:
            media = _gallery_media(meta.get(item.get("media_id")))
            if media is not None:
                out.append(media._replace(url=_unescape(media.url)))
        return
    direct = post.get("url_overridden_by_dest") or post.get("url")
    if isinstance(direct, str):
        kind = _kind_from_url(direct)
        if kind == "image" or kind == "gif":
            out.append(RedditMedia(_unescape(direct), kind))
            return
    if post.get("is_video") or post.get("post_hint") in _VIDEO_POST_HINTS:
        return
    images = (post.get("preview") or {}).get("images", [])
    if images:
        source_url = (images[0].get("source") or {}).get("url")
        if source_url:
            out.append(RedditMedia(_unescape(source_url), _kind_from_url(source_url) or "image"))


def parse_reddit_post(text: str) -> RedditPost:
    try:
        post = json.loads(text)[0]["data"]["children"][0]["data"]
    except (ValueError, TypeError, KeyError, IndexError):
        return RedditPost()
    if not isinstance(post, dict):
        return RedditPost()
    title = post.get("title")
    post_id = post.get("id")
    created = post.get("created_utc")
    posted: datetime | None = None
    if isinstance(created, (int, float)) and not isinstance(created, bool) and created > 0:
        try:
            posted = datetime.fromtimestamp(created, UTC)
        except (OverflowError, OSError, ValueError):
            posted = None
    return RedditPost(
        title=(title.strip() or None) if isinstance(title, str) else None,
        post_id=post_id if isinstance(post_id, str) and post_id else None,
        posted=posted,
    )


def parse_reddit_json(text: str) -> list[RedditMedia]:
    media: list[RedditMedia] = []
    try:
        data = json.loads(text)
        post = data[0]["data"]["children"][0]["data"]
        for crosspost in post.get("crosspost_parent_list", []):
            collect_reddit_images(crosspost, media)
        collect_reddit_images(post, media)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return []
    seen: set[str] = set()
    deduped: list[RedditMedia] = []
    for item in media:
        if item.url not in seen:
            seen.add(item.url)
            deduped.append(item)
    return deduped


def _media_item(index: int, media: RedditMedia) -> ResolvedItem:
    # quirk: Reddit gives a gallery's mp4 an address that ends in .gif
    url, kind = media
    if kind == "video":
        return ResolvedItem(
            index=index,
            url=url,
            media_type="video",
            ext=".mp4",
            referer=_REDDIT_REFERER,
            accept=_ACCEPT_VIDEO,
        )
    if kind == "gif":
        return ResolvedItem(
            index=index,
            url=url,
            media_type="gif",
            ext=".gif",
            referer=_REDDIT_REFERER,
            accept=_ACCEPT_GIF,
        )
    _, ext = guess_type_and_ext(url, None)
    return ResolvedItem(
        index=index, url=url, media_type="image", ext=ext or ".jpg", referer=_REDDIT_REFERER
    )


def _reddit_www(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host_matches(host, ("reddit.com",)):
        return urlunsplit(("https", "www.reddit.com", parts.path, parts.query, ""))
    return url


def _json_url(url: str) -> str:
    base = url.split("?", 1)[0].rstrip("/")
    return f"{base}.json?raw_json=1" if not base.endswith(".json") else f"{base}?raw_json=1"


async def _scrape_redgifs(
    url: str, cookies: dict[str, str], proxy: str | None, policy: RunPolicy | None
) -> list[str]:
    with contextlib.suppress(Exception):
        fetched = await curl.guarded_get(
            _reddit_www(url), cookies=cookies or None, proxy=proxy, policy=policy
        )
        if fetched.status_code == 200:
            ids = dict.fromkeys(_REDGIFS_EMBED_RE.findall(fetched.text))
            return [f"https://www.redgifs.com/watch/{gif_id}" for gif_id in ids]
    return []


async def _read_images(
    url: str, cookies: dict[str, str], proxy: str | None, policy: RunPolicy | None
) -> tuple[list[RedditMedia], RedditPost]:
    with contextlib.suppress(Exception):
        fetched = await curl.guarded_get(
            _json_url(_reddit_www(url)), cookies=cookies or None, proxy=proxy, policy=policy
        )
        if fetched.status_code != 200:
            if cookies and fetched.status_code in (401, 403, 429):
                cookie_health.record_auth_failure(
                    "reddit.com", detail=f"reddit .json HTTP {fetched.status_code}"
                )
            return [], RedditPost()
        if cookies:
            cookie_health.record_ok("reddit.com")
        return parse_reddit_json(fetched.text), parse_reddit_post(fetched.text)
    return [], RedditPost()


async def resolve_reddit(
    url: str,
    *,
    cookies_file: Path | None = None,
    proxy: str | None = None,
    policy: RunPolicy | None = None,
) -> ResolvedMedia:
    cookies = (
        load_cookie_jar(cookies_file, "reddit.com")
        if cookie_health.should_use_cookies("reddit.com")
        else {}
    )
    items: list[ResolvedItem]
    redgifs = await _scrape_redgifs(url, cookies, proxy, policy)
    if redgifs:
        items = [
            ResolvedItem.subprocess(source_url=link, backend="ytdlp", index=index)
            for index, link in enumerate(redgifs)
        ]
        _clips, post = await _read_images(url, cookies, proxy, policy)
    else:
        images, post = await _read_images(url, cookies, proxy, policy)
        if images:
            items = [_media_item(index, media) for index, media in enumerate(images)]
        else:
            host = source_host(url)
            video_host = host_matches(host, ("v.redd.it", "redgifs.com"))
            items = [
                ResolvedItem.subprocess(
                    source_url=url,
                    backend="ytdlp" if video_host else "gallerydl",
                    fallback_backend=None if video_host else "ytdlp",
                )
            ]
    return ResolvedMedia(
        site="Reddit",
        source_url=url,
        source_host="reddit.com",
        items=items,
        username=_subreddit_from_url(url),
        title=post.title,
        post_id=_post_id_from_url(url) or post.post_id,
        posted=post.posted,
    )


def _post_id_from_url(url: str) -> str | None:
    match = _POST_ID_RE.search(urlsplit(url).path)
    return match.group(1) if match else None


__all__ = [
    "RedditMedia",
    "RedditPost",
    "collect_reddit_images",
    "handles",
    "parse_reddit_json",
    "parse_reddit_post",
    "resolve_reddit",
]
