# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode, urljoin, urlsplit

import aiohttp

if TYPE_CHECKING:
    from bs4 import BeautifulSoup

from sift.kernel.http import read_capped
from sift.slices.download.sources.policy import PACE_MS_MAX
from sift.slices.download.sources.progress import Progress, Report, nowhere
from sift.slices.download.sources.sites.common import (
    ExtractContext,
    ExtractedFile,
    decrypt_jpg5_xor,
    load_session_cookie,
    pick_rung,
    source_host,
    source_origin,
)
from sift.slices.download.sources.tuning import QUALITY_COMPATIBLE

_COOMER_ACCEPT = "text/css"

_JPG5_DATA_SRC_RE = re.compile(r'data-src="([^"]+)"')

_PAGE_CEILING = 30.0
_API_CEILING = 15.0
_PACE_ROOM = PACE_MS_MAX / 1000

MAX_ANSWER_BYTES = 8 * 1024 * 1024


async def _text(answer: aiohttp.ClientResponse) -> str:
    body = await read_capped(answer.content, MAX_ANSWER_BYTES)
    try:
        return body.decode(answer.charset or "utf-8", "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


def _within(session: aiohttp.ClientSession, ceiling: float) -> aiohttp.ClientTimeout:
    stuck = session.timeout.sock_read
    if stuck is None:
        return aiohttp.ClientTimeout(total=ceiling)
    return aiohttp.ClientTimeout(
        total=max(ceiling, stuck) + _PACE_ROOM, sock_connect=stuck, sock_read=stuck
    )


_PIXELDRAIN_FILE = "https://pixeldrain.com/api/file/{item_id}"
_PIXELDRAIN_LIST = "https://pixeldrain.com/api/list/{item_id}"
_PIXELDRAIN_INFO = "https://pixeldrain.com/api/file/{item_id}/info"
_CYBERDROP_API = "https://api.cyberdrop.cr/api"
_GOFILE_API = "https://api.gofile.io"
_GOFILE_LANG = "en-US"
_GOFILE_SALT = "g4f8fd9f12h14g"
_GOFILE_TOKEN_BUCKET_SEC = 14400
_TURBOVID_PRIMARY = "https://turbovid.cr"
_CYBERFILE_BASE = "https://cyberfile.me"
_PMV_VIDEO_RE = re.compile(
    r'^https?://[^\s"\'<>]+\.(?:mp4|m3u8|webm|mov|mkv)(?:\?[^\s"\'<>]*)?$', re.IGNORECASE
)
_PMV_FALLBACK_RE = re.compile(
    r'https?://[^\s"\'<>\[\]]+\.(?:mp4|m3u8|webm|mov)(?:\?[^\s"\'<>\[\]]*)?', re.IGNORECASE
)
_HQPORNER_VIDEO_PATH_RE = re.compile(r"^/hdporn/\d+[^/]*\.html$")
_HQPORNER_PLAYER_PARAM_RE = re.compile(r"""(?:alt|native)player\.php\?i=(//[^'"&\s]+)""")
_HQPORNER_SOURCE_RE = re.compile(
    r"""<source\s+src=\\?["']([^"'\\]+)\\?["']\s+title=\\?["']([^"'\\]*)""", re.IGNORECASE
)
_HQPORNER_LABEL_HEIGHT_RE = re.compile(r"(\d{3,4})p")
_HQPORNER_FILE_HEIGHT_RE = re.compile(r"/(\d{3,4})\.\w+$")
_CYBERFILE_FILEID_RE = re.compile(r"showFileInformation\((\d+)\)")
_CYBERFILE_DL_RE = re.compile(r"""openUrl\(['"](https://[^'"]+?download_token=[^'"]+?)['"]\)""")
_BUNKR_PAGE_HOSTS = ("bunkr.cr", "bunkr.site", "bunkr.ph")
_BUNKR_DL_ENDPOINT = "https://dl.bunkr.cr/api/_001_v2"
_BUNKR_SIGN_ENDPOINT = "https://glb-apisign.cdn.cr/sign"
_BUNKR_API_HEADERS = {"Referer": "https://dl.bunkr.cr/", "Origin": "https://dl.bunkr.cr"}
_BUNKR_JS_VAR_RE = re.compile(
    r"""var\s+(\w+)\s*=\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[^;]+);""", re.DOTALL
)
_BUNKR_FILE_FIELDS = (
    "id",
    "name",
    "original",
    "slug",
    "type",
    "extension",
    "size",
    "timestamp",
    "thumbnail",
    "cdnEndpoint",
)


def _attr(tag: Any, name: str) -> str | None:
    value = tag.get(name)
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and isinstance(value[0], str):
        return value[0]
    return None


def _soup(html: str) -> BeautifulSoup:
    from bs4 import BeautifulSoup

    return BeautifulSoup(html, "html.parser")


async def extract_pixeldrain(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    segments = [segment for segment in urlsplit(url).path.split("/") if segment]
    if len(segments) < 2:
        return []
    kind, item_id = segments[0], segments[1]
    if kind == "u":
        return [
            ExtractedFile(
                _PIXELDRAIN_FILE.format(item_id=item_id),
                filename=await _pixeldrain_name(session, item_id),
                id=item_id,
            )
        ]
    if kind == "l":
        async with session.get(
            _PIXELDRAIN_LIST.format(item_id=item_id), timeout=_within(session, _API_CEILING)
        ) as r:
            if not r.ok:
                return []
            data = json.loads(await _text(r))
        files = data.get("files", []) if isinstance(data, dict) else []
        return [
            ExtractedFile(
                _PIXELDRAIN_FILE.format(item_id=entry["id"]),
                filename=_name_in(entry),
                id=str(entry["id"]),
            )
            for entry in files
            if isinstance(entry, dict) and entry.get("id")
        ]
    return []


async def _pixeldrain_name(session: aiohttp.ClientSession, item_id: str) -> str | None:
    try:
        async with session.get(
            _PIXELDRAIN_INFO.format(item_id=item_id), timeout=_within(session, _API_CEILING)
        ) as answer:
            if not answer.ok:
                return None
            data = json.loads(await _text(answer))
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None
    return _name_in(data)


def _name_in(entry: object) -> str | None:
    name = entry.get("name") if isinstance(entry, dict) else None
    return name if isinstance(name, str) and name.strip() else None


async def extract_fapello(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        soup = _soup(await _text(r))
    found: list[ExtractedFile] = []
    for tag in soup.select("div#content img, div#content video > source"):
        src = _attr(tag, "src")
        if src:
            found.append(ExtractedFile(src))
    return found


async def extract_cyberdrop(
    url: str, session: aiohttp.ClientSession, ctx: ExtractContext
) -> list[ExtractedFile]:
    segments = [segment for segment in urlsplit(url).path.split("/") if segment]
    if len(segments) >= 2 and segments[0] in ("f", "e"):
        return await _cyberdrop_file(segments[1], session)
    if segments and segments[0] == "a":
        return await _cyberdrop_album(url, session, ctx)
    return []


async def _cyberdrop_file(file_id: str, session: aiohttp.ClientSession) -> list[ExtractedFile]:
    name: str | None = None
    async with session.get(
        f"{_CYBERDROP_API}/file/info/{file_id}", timeout=_within(session, _API_CEILING)
    ) as r:
        if r.ok:
            info = json.loads(await _text(r))
            if isinstance(info, dict) and isinstance(info.get("name"), str) and info["name"]:
                name = info["name"]
    async with session.get(
        f"{_CYBERDROP_API}/file/auth/{file_id}", timeout=_within(session, _API_CEILING)
    ) as r:
        if not r.ok:
            return []
        data = json.loads(await _text(r))
    direct = data.get("url") if isinstance(data, dict) else None
    return [ExtractedFile(direct, filename=name)] if isinstance(direct, str) and direct else []


async def _cyberdrop_album(
    url: str, session: aiohttp.ClientSession, ctx: ExtractContext
) -> list[ExtractedFile]:
    async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        soup = _soup(await _text(r))
    found: list[ExtractedFile] = []
    for anchor in soup.select("a.image"):
        href = _attr(anchor, "href")
        if href:
            found.extend(await extract_cyberdrop(urljoin(url, href), session, ctx))
    return found


async def extract_xbunkr(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    if source_host(url).split(".")[0].startswith("media"):
        return [ExtractedFile(url)]
    async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        soup = _soup(await _text(r))
    found: list[ExtractedFile] = []
    for anchor in soup.select("a.image"):
        href = _attr(anchor, "href")
        if href:
            found.append(ExtractedFile(href))
    return found


def _jpg5_encrypted_blobs(soup: BeautifulSoup) -> list[str]:
    blobs: list[str] = []
    button = soup.select_one("a.btn-download")
    if button is not None:
        href = _attr(button, "href")
        if href:
            blobs.append(href)
    for image in soup.select("img[data-src]"):
        data_src = _attr(image, "data-src")
        if data_src:
            blobs.append(data_src)
    return blobs


async def extract_jpg5(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        soup = _soup(await _text(r))
    for script in soup.find_all("script"):
        if "obfuscated" in (script.text or ""):
            match = _JPG5_DATA_SRC_RE.search(script.text)
            if match:
                decrypted = decrypt_jpg5_xor(match.group(1))
                if decrypted:
                    return [ExtractedFile(decrypted)]
    for blob in _jpg5_encrypted_blobs(soup):
        decrypted = decrypt_jpg5_xor(blob)
        if decrypted.startswith("http"):
            return [ExtractedFile(decrypted)]
    image = soup.select_one("img[data-src]") or soup.select_one("img.image-viewer")
    if image is not None:
        src = _attr(image, "src")
        if src and src.startswith("http"):
            return [ExtractedFile(src)]
    return []


def gofile_web_token(user_agent: str, api_token: str, *, now: float | None = None) -> str:
    moment = now if now is not None else time.time()
    bucket = int(moment // _GOFILE_TOKEN_BUCKET_SEC)
    raw = f"{user_agent}::{_GOFILE_LANG}::{api_token}::{bucket}::{_GOFILE_SALT}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _gofile_content_id(url: str) -> str | None:
    segments = [segment for segment in urlsplit(url).path.strip("/").split("/") if segment]
    if not segments:
        return None
    return segments[1] if segments[0] == "d" and len(segments) >= 2 else segments[0]


def gofile_files(node: Any, cookie: str) -> list[ExtractedFile]:
    found: list[ExtractedFile] = []
    if not isinstance(node, dict):
        return found
    if node.get("type") == "file":
        link = node.get("link")
        if (not link or link == "overloaded") and isinstance(node.get("directLink"), str):
            link = node["directLink"]
        if isinstance(link, str) and link:
            name = node.get("name")
            found.append(
                ExtractedFile(link, name if isinstance(name, str) else None, cookie=cookie)
            )
        return found
    children = node.get("children")
    if isinstance(children, dict):
        for child in children.values():
            found.extend(gofile_files(child, cookie))
    return found


async def extract_gofile(
    url: str, session: aiohttp.ClientSession, ctx: ExtractContext
) -> list[ExtractedFile]:
    content_id = _gofile_content_id(url)
    if not content_id:
        return []
    async with session.post(
        f"{_GOFILE_API}/accounts", json={}, timeout=_within(session, _API_CEILING)
    ) as r:
        if not r.ok:
            return []
        account = json.loads(await _text(r))
    token = account.get("data", {}).get("token") if isinstance(account, dict) else None
    if not isinstance(token, str) or not token:
        return []
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Website-Token": gofile_web_token(ctx.user_agent, token),
        "X-BL": _GOFILE_LANG,
    }
    params = urlencode(
        {
            "contentFilter": "",
            "sortField": "name",
            "sortDirection": "1",
            "pageSize": "1000",
            "page": "1",
        }
    )
    async with session.get(
        f"{_GOFILE_API}/contents/{content_id}?{params}",
        headers=headers,
        timeout=_within(session, _API_CEILING),
        allow_redirects=False,
    ) as r:
        if not r.ok:
            return []
        data = json.loads(await _text(r))
    if not isinstance(data, dict) or data.get("status") != "ok":
        return []
    return gofile_files(data.get("data"), f"accountToken={token}")


def _bunkr_meta_title(soup: BeautifulSoup) -> str | None:
    tag = soup.find("meta", attrs={"property": "og:title"})
    return _attr(tag, "content") if tag else None


def _bunkr_js_vars(soup: BeautifulSoup) -> dict[str, str]:
    for script in soup.find_all("script"):
        text = script.string or ""
        if "var jsCDN" in text:
            return {
                name: raw.strip().strip("\"'").replace("\\/", "/")
                for name, raw in _BUNKR_JS_VAR_RE.findall(text)
            }
    return {}


async def _bunkr_fetch_page(
    session: aiohttp.ClientSession, url: str, *, advanced: bool = False
) -> BeautifulSoup | None:
    parsed = urlsplit(url)
    primary = parsed.hostname or _BUNKR_PAGE_HOSTS[0]
    query = "?advanced=1" if advanced else (f"?{parsed.query}" if parsed.query else "")
    for host in (primary, *(h for h in _BUNKR_PAGE_HOSTS if h != primary)):
        target = f"{parsed.scheme or 'https'}://{host}{parsed.path}{query}"
        try:
            async with session.get(target, timeout=_within(session, _PAGE_CEILING)) as r:
                if r.ok:
                    return _soup(await _text(r))
        except (aiohttp.ClientError, TimeoutError):
            continue
    return None


async def _bunkr_sign(session: aiohttp.ClientSession, path: str) -> tuple[str, int] | None:
    try:
        async with session.get(
            f"{_BUNKR_SIGN_ENDPOINT}?{urlencode({'path': path})}",
            headers=_BUNKR_API_HEADERS,
            timeout=_within(session, _API_CEILING),
        ) as r:
            if not r.ok:
                return None
            data = json.loads(await _text(r))
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None
    token, ex = data.get("token"), data.get("ex")
    return (token, ex) if isinstance(token, str) and token and isinstance(ex, int) else None


async def _bunkr_api_download(
    session: aiohttp.ClientSession, file_id: str
) -> tuple[str, str | None] | None:
    try:
        async with session.post(
            _BUNKR_DL_ENDPOINT,
            headers=_BUNKR_API_HEADERS,
            json={"id": file_id},
            timeout=_within(session, _API_CEILING),
        ) as r:
            if not r.ok:
                return None
            data = json.loads(await _text(r))
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None
    media, path = data.get("mediafiles"), data.get("path")
    if not isinstance(media, str) or not isinstance(path, str):
        return None
    src = media.rstrip("/") + (path if path.startswith("/") else f"/{path}")
    original = data.get("original")
    return src, original if isinstance(original, str) else None


async def _bunkr_finalize(
    session: aiohttp.ClientSession, src: str, name: str | None, page: str
) -> list[ExtractedFile]:
    base = src.split("?", 1)[0]
    signed = await _bunkr_sign(session, urlsplit(base).path)
    if signed is None:
        return []
    token, ex = signed
    fname = name or base.rsplit("/", 1)[-1]
    final = f"{base}?{urlencode({'token': token, 'ex': ex, 'n': fname})}"
    return [ExtractedFile(final, filename=fname, page=page)]


async def _bunkr_file(url: str, session: aiohttp.ClientSession) -> list[ExtractedFile]:
    soup = await _bunkr_fetch_page(session, url)
    if soup is None or "Server under maintenance" in soup.get_text():
        return []
    cdn = _bunkr_js_vars(soup).get("jsCDN")
    if cdn:
        return await _bunkr_finalize(session, cdn, _bunkr_meta_title(soup), url)
    button = soup.select_one("a.btn.ic-download-01")
    href = _attr(button, "href") if button else None
    if not href:
        return []
    file_id = urlsplit(urljoin(url, href)).path.rstrip("/").split("/")[-1]
    got = await _bunkr_api_download(session, file_id)
    return await _bunkr_finalize(session, *got, url) if got else []


def _bunkr_album_files(soup: BeautifulSoup) -> list[dict[str, Any]]:
    # quirk: Bunkr's album page lists its files as a JavaScript array with unquoted keys, which is not JSON
    text = ""
    for script in soup.find_all("script"):
        body = script.string or ""
        if "window.albumFiles" in body:
            text = body
            break
    start = text.find("[", text.find("window.albumFiles"))
    end = text.rfind("];")
    if start < 0 or end < 0:
        return []
    raw = text[start : end + 1].replace("\\'", "'")
    for field in _BUNKR_FILE_FIELDS:
        raw = raw.replace(f" {field}: ", f'"{field}": ')
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return [entry for entry in data if isinstance(entry, dict)]


async def _bunkr_album(
    url: str, session: aiohttp.ClientSession, report: Report = nowhere
) -> list[ExtractedFile]:
    soup = await _bunkr_fetch_page(session, url, advanced=True)
    if soup is None:
        return []
    origin = source_origin(url).rstrip("/")
    entries = [
        entry.get("slug")
        for entry in _bunkr_album_files(soup)
        if isinstance(entry.get("slug"), str) and entry.get("slug")
    ]
    found: list[ExtractedFile] = []
    report(Progress(done_files=0, total_files=len(entries)))
    for done, slug in enumerate(entries, start=1):
        found.extend(await _bunkr_file(f"{origin}/f/{slug}", session))
        report(Progress(done_files=done, total_files=len(entries)))
    return found


async def extract_bunkr(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    segments = [segment for segment in parsed.path.split("/") if segment]
    if not segments:
        return []
    scheme = parsed.scheme or "https"
    if segments[0] == "file" and len(segments) >= 2 and (host.startswith(("get.", "dl."))):
        got = await _bunkr_api_download(session, segments[1])
        return await _bunkr_finalize(session, *got, url) if got else []
    if segments[0] == "a" and len(segments) >= 2:
        return await _bunkr_album(url, session, _ctx.report)
    if segments[0] in ("f", "v", "d", "i") and len(segments) >= 2:
        return await _bunkr_file(f"{scheme}://{host}/f/{segments[-1]}", session)
    if len(segments) == 1:
        return await _bunkr_file(f"{scheme}://{host}/f/{segments[0]}", session)
    return []


def _coomer_file(
    file_info: Any, fallback_base: str, servers: dict[str, str]
) -> ExtractedFile | None:
    # quirk: Coomer's API gives a null server for each file, and its main domain redirects to the real one
    if not isinstance(file_info, dict):
        return None
    path = file_info.get("path")
    if not isinstance(path, str) or not path:
        return None
    inline = file_info.get("server")
    server = (inline if isinstance(inline, str) and inline else servers.get(path)) or fallback_base
    name = file_info.get("name") or path.split("/")[-1]
    query = f"?{urlencode({'f': name})}" if name else ""
    return ExtractedFile(f"{server.rstrip('/')}/data{path}{query}", name or None)


def _coomer_server_registry(data: dict[str, Any]) -> dict[str, str]:
    servers: dict[str, str] = {}
    for key in ("previews", "attachments", "videos"):
        for item in data.get(key) or []:
            if not isinstance(item, dict):
                continue
            path, server = item.get("path"), item.get("server")
            if isinstance(path, str) and path and isinstance(server, str) and server:
                servers.setdefault(path, server)
    return servers


def parse_coomer_post(post_data: Any, fallback_base: str) -> list[ExtractedFile]:
    if isinstance(post_data, dict) and "post" in post_data:
        servers = _coomer_server_registry(post_data)
        posts = [post_data.get("post")]
    else:
        posts = post_data if isinstance(post_data, list) else [post_data]
        servers = {}
    found: list[ExtractedFile] = []
    for post in posts:
        if not isinstance(post, dict):
            continue
        for info in (post.get("file"), *(post.get("attachments") or [])):
            extracted = _coomer_file(info, fallback_base, servers)
            if extracted:
                found.append(extracted)
    return found


async def _coomer_like(
    url: str,
    session: aiohttp.ClientSession,
    ctx: ExtractContext,
    *,
    api_base: str,
    cookie_domain: str,
    passthrough: tuple[str, ...],
) -> list[ExtractedFile]:
    parsed = urlsplit(url)
    if any(segment in parsed.path for segment in passthrough):
        return [ExtractedFile(url)]
    segments = parsed.path.strip("/").split("/")
    if len(segments) < 5 or segments[-2] != "post":
        return []
    service, _, user_id, _, post_id = segments[:5]
    headers = {"Accept": _COOMER_ACCEPT}
    session_cookie = load_session_cookie(ctx.cookies_file, cookie_domain)
    if session_cookie:
        headers["Cookie"] = f"session={session_cookie}"
    api_url = f"{api_base}/api/v1/{service}/user/{user_id}/post/{post_id}"
    async with session.get(
        api_url, headers=headers, timeout=_within(session, _API_CEILING), allow_redirects=False
    ) as r:
        if not r.ok:
            return []
        data = json.loads(await _text(r))
    return parse_coomer_post(data, api_base)


async def extract_coomer(
    url: str, session: aiohttp.ClientSession, ctx: ExtractContext
) -> list[ExtractedFile]:
    return await _coomer_like(
        url,
        session,
        ctx,
        api_base="https://coomer.st",
        cookie_domain="coomer.st",
        passthrough=("/data/", "/files/"),
    )


async def extract_kemono(
    url: str, session: aiohttp.ClientSession, ctx: ExtractContext
) -> list[ExtractedFile]:
    return await _coomer_like(
        url,
        session,
        ctx,
        api_base="https://kemono.cr",
        cookie_domain="kemono.cr",
        passthrough=("/data/", "/thumbnail/"),
    )


def find_pmvhaven_video(html: str) -> str | None:
    soup = _soup(html)
    nuxt = soup.find("script", id="__NUXT_DATA__")
    if nuxt is not None:
        try:
            array = json.loads(nuxt.string or nuxt.get_text())
        except (ValueError, TypeError):
            array = None
        if isinstance(array, list):
            for item in array:
                if isinstance(item, str) and _PMV_VIDEO_RE.match(item):
                    return item
    matches = _PMV_FALLBACK_RE.findall(html)
    return max(matches, key=len) if matches else None


def without_site_name(title: str, site: str) -> str:
    text = title.rstrip()
    if text[-len(site) :].lower() != site.lower():
        return title
    rest = text[: -len(site)].rstrip()
    return rest[:-1].rstrip() if rest.endswith("-") else title


def pmvhaven_title(html: str) -> str | None:
    soup = _soup(html)
    title = soup.title.get_text(strip=True) if soup.title is not None else ""
    return without_site_name(title, "PMVHaven") or None


async def extract_pmvhaven(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    if "/video/" not in urlsplit(url).path:
        return []
    headers = {"Referer": "https://pmvhaven.com/", "Accept-Language": "en-US,en;q=0.9"}
    async with session.get(url, headers=headers, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        html = await _text(r)
    video = find_pmvhaven_video(html)
    if not video:
        return []
    title = pmvhaven_title(html)
    extension = PurePosixPath(urlsplit(video).path).suffix
    return [ExtractedFile(video, filename=f"{title}{extension}" if title else None, title=title)]


def hqporner_player(html: str, page_url: str) -> str | None:
    soup = _soup(html)
    frame = soup.select_one("#playerWrapper iframe[src]")
    src = _attr(frame, "src") if frame is not None else None
    if not src:
        match = _HQPORNER_PLAYER_PARAM_RE.search(html)
        src = match.group(1) if match else None
    if not src:
        return None
    player = urljoin(page_url, src)
    return player if urlsplit(player).scheme in ("http", "https") else None


def hqporner_title(html: str) -> str | None:
    soup = _soup(html)
    title = soup.title.get_text(strip=True) if soup.title is not None else ""
    title = without_site_name(title, "HQporner.com")
    if not title:
        heading = soup.select_one("h1.main-h1")
        title = heading.get_text(" ", strip=True) if heading is not None else ""
    return title or None


def hqporner_best_source(
    html: str, player_url: str, quality: str = QUALITY_COMPATIBLE
) -> str | None:
    rungs: list[tuple[int, str]] = []
    for src, label in _HQPORNER_SOURCE_RE.findall(html):
        address = urljoin(player_url, src)
        if urlsplit(address).scheme not in ("http", "https"):
            continue
        said = _HQPORNER_LABEL_HEIGHT_RE.search(label) or _HQPORNER_FILE_HEIGHT_RE.search(
            urlsplit(address).path
        )
        rungs.append((int(said.group(1)) if said else 0, address))
    return pick_rung(rungs, quality)


async def extract_hqporner(
    url: str, session: aiohttp.ClientSession, ctx: ExtractContext
) -> list[ExtractedFile]:
    if not _HQPORNER_VIDEO_PATH_RE.match(urlsplit(url).path):
        return []
    async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        page = await _text(r)
    player = hqporner_player(page, url)
    if player is None:
        return []
    async with session.get(
        player, headers={"Referer": url}, timeout=_within(session, _PAGE_CEILING)
    ) as r:
        if not r.ok:
            return []
        source = hqporner_best_source(await _text(r), player, ctx.quality)
    if source is None:
        return []
    title = hqporner_title(page)
    extension = PurePosixPath(urlsplit(source).path).suffix
    return [ExtractedFile(source, filename=f"{title}{extension}" if title else None, title=title)]


def parse_sign_response(data: Any) -> tuple[str, str] | None:
    if not isinstance(data, dict):
        return None
    signed = data.get("url")
    if not isinstance(signed, str) or not signed:
        return None
    filename = data.get("original_filename") or data.get("filename") or ""
    return signed, str(filename)


def turbovid_sign_origins(url: str) -> list[str]:
    own = source_origin(url).rstrip("/")
    return list(dict.fromkeys([own, _TURBOVID_PRIMARY]))


async def _turbovid_sign(
    file_id: str, session: aiohttp.ClientSession, origins: Sequence[str]
) -> ExtractedFile | None:
    for origin in origins:
        try:
            async with session.get(
                f"{origin}/api/sign?v={file_id}", timeout=_within(session, _API_CEILING)
            ) as r:
                if not r.ok:
                    continue
                parsed = parse_sign_response(json.loads(await _text(r)))
        except (aiohttp.ClientError, TimeoutError, ValueError):
            continue
        if parsed is None:
            continue
        signed, filename = parsed
        return ExtractedFile(signed, filename or None)
    return None


async def extract_turbovid(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    segments = [segment for segment in urlsplit(url).path.strip("/").split("/") if segment]
    origins = turbovid_sign_origins(url)
    if segments and segments[0] in ("d", "v", "embed"):
        if len(segments) < 2:
            return []
        found = await _turbovid_sign(segments[1], session, origins)
        return [found] if found else []
    if segments and segments[0] == "a":
        async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
            if not r.ok:
                return []
            soup = _soup(await _text(r))
        found_files: list[ExtractedFile] = []
        for row in soup.select("#fileTbody tr[data-id]"):
            data_id = _attr(row, "data-id")
            if data_id:
                found = await _turbovid_sign(data_id, session, origins)
                if found:
                    found_files.append(found)
        return found_files
    return []


def parse_cyberfile_details(html: str) -> list[ExtractedFile]:
    match = _CYBERFILE_DL_RE.search(html)
    if not match:
        return []
    direct = match.group(1)
    name = urlsplit(direct).path.rsplit("/", 1)[-1] or None
    return [ExtractedFile(direct, name)]


async def extract_cyberfile(
    url: str, session: aiohttp.ClientSession, _ctx: ExtractContext
) -> list[ExtractedFile]:
    async with session.get(url, timeout=_within(session, _PAGE_CEILING)) as r:
        if not r.ok:
            return []
        page = await _text(r)
    match = _CYBERFILE_FILEID_RE.search(page)
    if not match:
        return []
    async with session.post(
        f"{_CYBERFILE_BASE}/account/ajax/file_details",
        data={"u": match.group(1)},
        headers={"X-Requested-With": "XMLHttpRequest"},
        timeout=_within(session, _API_CEILING),
    ) as r:
        if not r.ok:
            return []
        detail = json.loads(await _text(r))
    html = detail.get("html") if isinstance(detail, dict) else None
    return parse_cyberfile_details(html) if isinstance(html, str) else []


__all__ = [
    "extract_bunkr",
    "extract_coomer",
    "extract_cyberdrop",
    "extract_cyberfile",
    "extract_fapello",
    "extract_gofile",
    "extract_hqporner",
    "extract_jpg5",
    "extract_kemono",
    "extract_pixeldrain",
    "extract_pmvhaven",
    "extract_turbovid",
    "extract_xbunkr",
    "find_pmvhaven_video",
    "gofile_files",
    "gofile_web_token",
    "hqporner_best_source",
    "hqporner_player",
    "hqporner_title",
    "parse_coomer_post",
    "parse_cyberfile_details",
    "parse_sign_response",
    "pmvhaven_title",
    "turbovid_sign_origins",
]
