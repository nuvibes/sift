# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Sift/0.1 (+https://github.com/nuvibes/sift) site icon pack, fetched once"


REQUEST_TIMEOUT = 8.0


MAX_HOSTS = 2


def host_of(address: str) -> str:
    cleaned = address.strip()
    if not cleaned:
        return ""
    parsed = urllib.parse.urlsplit(cleaned if "//" in cleaned else f"//{cleaned}")
    return (parsed.hostname or "").lower().removeprefix("www.")


class _CountingRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, first: str) -> None:
        self.hosts = {first}

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        host = host_of(newurl)
        if host and host not in self.hosts:
            self.hosts.add(host)
        if len(self.hosts) > MAX_HOSTS:
            raise urllib.error.HTTPError(newurl, code, "redirected too far", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url: str, limit: int) -> bytes:
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("not a web address")
    opener = urllib.request.build_opener(_CountingRedirects(host_of(url)))
    request = urllib.request.Request(  # noqa: S310
        url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}
    )
    with opener.open(request, timeout=REQUEST_TIMEOUT) as answer:
        return bytes(answer.read(limit + 1)[:limit])


_LINK = re.compile(r"<link\b[^>]*>", re.IGNORECASE)


_REL = re.compile(r"\brel\s*=\s*[\"']?([^\"'>]+)", re.IGNORECASE)


_HREF = re.compile(r"\bhref\s*=\s*[\"']([^\"']+)", re.IGNORECASE)


_SIZES = re.compile(r"\bsizes\s*=\s*[\"']?(\d+)", re.IGNORECASE)


_SVG_TYPE = re.compile(r"\btype\s*=\s*[\"']?image/svg\+xml", re.IGNORECASE)


def declared_icons(page: str, base: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for tag in _LINK.findall(page[:200_000]):
        rel = (_REL.search(tag) or [None, ""])[1].lower()
        if "icon" not in rel:
            continue
        href = _HREF.search(tag)
        if href is None:
            continue
        size = _SIZES.search(tag)
        if "mask-icon" in rel:
            # quirk: Safari's mask-icon is a flat silhouette for the page to colour, never the site's logo
            continue
        vector = href.group(1).lower().split("?")[0].endswith(".svg") or bool(_SVG_TYPE.search(tag))
        weight = -1 if vector else int(size.group(1)) if size else 0
        found.append((weight, urllib.parse.urljoin(base, href.group(1))))
    return sorted(found, key=lambda one: -one[0])


_MANIFEST_LINK = re.compile(r"<link\b[^>]*\brel\s*=\s*[\"']?manifest[\"'\s>][^>]*>", re.IGNORECASE)


_MANIFEST_PATHS = ("/manifest.json", "/site.webmanifest")


def manifest_addresses(page: str, base: str) -> list[str]:
    found: list[str] = []
    for tag in _MANIFEST_LINK.findall(page[:200_000]):
        href = _HREF.search(tag)
        if href is not None:
            found.append(urllib.parse.urljoin(base, href.group(1)))
    found.extend(urllib.parse.urljoin(base, path) for path in _MANIFEST_PATHS)
    return list(dict.fromkeys(found))


def manifest_icons(raw: bytes, base: str) -> list[tuple[int, str]]:
    try:
        held = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return []
    icons = held.get("icons") if isinstance(held, dict) else None
    if not isinstance(icons, list):
        return []
    found: list[tuple[int, str]] = []
    for one in icons:
        if not isinstance(one, dict) or not one.get("src"):
            continue
        sizes = [int(number) for number in re.findall(r"\d+", str(one.get("sizes") or ""))]
        found.append((max(sizes) if sizes else 0, urllib.parse.urljoin(base, str(one["src"]))))
    return sorted(found, key=lambda one: -one[0])


_OG_IMAGE = re.compile(
    r"<meta\b[^>]*(?:property|name)\s*=\s*[\"']og:image[\"'][^>]*>", re.IGNORECASE
)


_CONTENT = re.compile(r"\bcontent\s*=\s*[\"']([^\"']+)", re.IGNORECASE)


def og_image(page: str, base: str) -> str | None:
    for tag in _OG_IMAGE.findall(page[:200_000]):
        content = _CONTENT.search(tag)
        if content is not None:
            return urllib.parse.urljoin(base, content.group(1))
    return None


_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)


_SRC = re.compile(r"\b(?:data-src|src)\s*=\s*[\"']([^\"']+)", re.IGNORECASE)


_ALT = re.compile(r"\b(?:alt|title)\s*=\s*[\"']([^\"']*)", re.IGNORECASE)


_LOGO_MARKED = re.compile(
    r"<[a-z][a-z0-9]*\b[^>]*\b(?:class|id)\s*=\s*[\"'][^\"']*logo[^\"']*[\"'][^>]*>", re.IGNORECASE
)


_BLOCK_END = re.compile(
    r"</(?:a|div|span|header|h1|figure|picture)>|<(?:button|nav|input|form)\b", re.IGNORECASE
)


_SMALL_SVG = re.compile(
    r"\b(?:width|height)\s*=\s*[\"']?(\d+(?:\.\d+)?)(?:px)?[\"'\s>]", re.IGNORECASE
)


_SVG_START = re.compile(r"<svg\b", re.IGNORECASE)


_SVG_END = re.compile(r"</svg\s*>", re.IGNORECASE)


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def page_logos(page: str, base: str, names: tuple[str, ...]) -> list[str]:
    head = page[:400_000]
    words = {_letters(name) for name in names if len(_letters(name)) >= 4}
    found: list[str] = []
    for marked in _LOGO_MARKED.finditer(head):
        after = marked.end()
        close = _BLOCK_END.search(head, after)
        stop = close.start() if close else after + 1500
        stop = min(stop, after + 1500)
        svg = _SVG_START.search(head, marked.start(), stop)
        img = _IMG.search(head, marked.start(), stop)
        if svg is not None and (img is None or svg.start() < img.start()):
            end = _SVG_END.search(head, svg.start())
            opening = head[svg.start() : head.find(">", svg.start()) + 1]
            sizes = [float(size) for size in _SMALL_SVG.findall(opening)]
            if sizes and max(sizes) <= 32:
                continue
            if end is not None and end.end() - svg.start() < 200_000:
                markup = head[svg.start() : end.end()]
                if "xmlns" not in markup[:300]:
                    markup = markup.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
                encoded = base64.b64encode(markup.encode("utf-8")).decode("ascii")
                found.append(f"data:image/svg+xml;base64,{encoded}")
        elif img is not None:
            src = _SRC.search(img.group(0))
            alt = _ALT.search(img.group(0))
            said = _letters(
                (urllib.parse.urlsplit(src.group(1)).path if src else "")
                + (alt.group(1) if alt else "")
            )
            if src is not None and ("logo" in said or any(word in said for word in words)):
                found.append(urllib.parse.urljoin(base, src.group(1)))
    for tag in _IMG.findall(head):
        alt = _ALT.search(tag)
        src = _SRC.search(tag)
        said = _letters(alt.group(1)) if alt else ""
        if src and "logo" in tag.lower() and any(word in said for word in words):
            found.append(urllib.parse.urljoin(base, src.group(1)))
    return [
        one for one in dict.fromkeys(found) if one.startswith(("https://", "http://", "data:"))
    ][:3]
