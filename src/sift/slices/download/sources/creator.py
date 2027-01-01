# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import json
from typing import Any

from sift.kernel.threads import in_turn
from sift.slices.download.sources import curl
from sift.slices.download.sources.hosts import source_host
from sift.slices.download.sources.page_tags import Tag, tags
from sift.slices.download.sources.registry import classify, match_site

_TIME_LIMIT = 12.0

_READ = frozenset({"meta", "script"})
_LD_JSON = "application/ld+json"
_NAMING = ("ld+json", "og:url")

_MEDIA_TYPES = frozenset({"videoobject", "imageobject", "mediaobject", "audioobject"})

_CREATOR_KEYS = ("creator", "author", "uploader")

_MAX_NAME = 64


def _blocks(read: list[Tag]) -> list[Any]:
    found: list[Any] = []
    for tag in read:
        if tag.name == "script" and tag.attributes.get("type", "").strip().lower() == _LD_JSON:
            with contextlib.suppress(ValueError):
                found.append(json.loads(tag.body))
    return found


def _flatten(block: Any) -> list[dict[str, Any]]:
    if isinstance(block, list):
        return [item for entry in block for item in _flatten(entry)]
    if not isinstance(block, dict):
        return []
    found = [block]
    graph = block.get("@graph")
    if isinstance(graph, list):
        found.extend(item for entry in graph for item in _flatten(entry))
    return found


def _types_of(node: dict[str, Any]) -> set[str]:
    raw = node.get("@type")
    if isinstance(raw, str):
        return {raw.lower()}
    if isinstance(raw, list):
        return {entry.lower() for entry in raw if isinstance(entry, str)}
    return set()


def _person_name(value: Any) -> str | None:
    if isinstance(value, list):
        for entry in value:
            name = _person_name(entry)
            if name is not None:
                return name
        return None
    if not isinstance(value, dict) or "person" not in _types_of(value):
        return None
    name = value.get("name")
    return name.strip() if isinstance(name, str) and name.strip() else None


def _site_names(nodes: list[dict[str, Any]], url: str) -> set[str]:
    names = {
        node["name"].strip().casefold()
        for node in nodes
        if ("organization" in _types_of(node) or "website" in _types_of(node))
        and isinstance(node.get("name"), str)
        and node["name"].strip()
    }
    host = source_host(url) or ""
    label = host.removeprefix("www.").split(".")[0]
    if label:
        names.add(label.casefold())
    return names


def creator_in_page(html: str, *, url: str) -> str | None:
    read = tags(html, _READ, naming=_NAMING)
    nodes = [node for block in _blocks(read) for node in _flatten(block)]
    forbidden = _site_names(nodes, url) if nodes else set()
    for node in nodes:
        if not (_types_of(node) & _MEDIA_TYPES):
            continue
        for key in _CREATOR_KEYS:
            name = _person_name(node.get(key))
            if name is None or len(name) > _MAX_NAME:
                continue
            if name.casefold() in forbidden:
                continue
            return name
    return _creator_in_address(read, url=url)


def _creator_in_address(read: list[Tag], *, url: str) -> str | None:
    for tag in read:
        content = tag.attributes.get("content")
        if (
            tag.name != "meta"
            or tag.attributes.get("property", "").lower() != "og:url"
            or content is None
        ):
            continue
        own = content.strip()
        asked = match_site(url)
        if asked is None or match_site(own) is not asked:
            return None
        said = classify(own)
        return said.username if said.username_is_a_person else None
    return None


async def creator_of(url: str, *, proxy: str | None = None) -> str | None:
    try:
        fetched = await curl.guarded_get(url, proxy=proxy, time_limit=_TIME_LIMIT)
    except Exception:
        return None
    if fetched.status_code != 200:
        return None
    return await in_turn(creator_in_page, fetched.text, url=url)
