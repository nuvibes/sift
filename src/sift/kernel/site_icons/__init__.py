# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from sift.kernel.version import app_version

_HERE = Path(__file__).resolve().parent

ICONS_DIR = _HERE / "icons"

MANIFEST = _HERE / "manifest.json"

ICON_PIXELS = 256


@dataclass(frozen=True, slots=True)
class SiteIcon:
    slug: str
    name: str
    hosts: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    tone: str = "colour"
    quality: str = "high"


TONES = frozenset({"light", "dark", "colour"})


def _read() -> dict[str, object]:
    try:
        return dict(json.loads(MANIFEST.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


@cache
def every() -> tuple[SiteIcon, ...]:
    return _entries("icons")


def withheld() -> tuple[SiteIcon, ...]:
    return _entries("withheld")


def _entries(key: str) -> tuple[SiteIcon, ...]:
    entries = _read().get(key)
    if not isinstance(entries, list):
        return ()
    found: list[SiteIcon] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        slug = str(entry.get("slug") or "")
        hosts = entry.get("hosts")
        if not slug or not isinstance(hosts, list):
            continue
        also = entry.get("aliases")
        found.append(
            SiteIcon(
                slug=slug,
                name=str(entry.get("name") or slug),
                hosts=tuple(str(host).lower() for host in hosts if host),
                aliases=tuple(str(one) for one in also if one) if isinstance(also, list) else (),
                tone=tone if (tone := str(entry.get("tone") or "")) in TONES else "colour",
                quality="high" if entry.get("quality") == "high" else "low",
            )
        )
    return tuple(found)


@cache
def _slugs() -> frozenset[str]:
    return frozenset(icon.slug for icon in every())


@cache
def _by_slug() -> dict[str, SiteIcon]:
    index: dict[str, SiteIcon] = {}
    for icon in every():
        index.setdefault(icon.slug, icon)
    return index


@cache
def _by_host() -> dict[str, str]:
    index: dict[str, str] = {}
    for icon in (*every(), *withheld()):
        for host in icon.hosts:
            index.setdefault(host, icon.slug)
    return index


@cache
def _by_name() -> dict[str, str]:
    index: dict[str, str] = {}
    known = (*every(), *withheld())
    for icon in known:
        index.setdefault(icon.name.strip().lower(), icon.slug)
    for icon in known:
        for alias in icon.aliases:
            index.setdefault(alias.strip().lower(), icon.slug)
    return index


def host_of(address: str) -> str:
    cleaned = address.strip()
    if not cleaned:
        return ""
    host = urlsplit(cleaned if "//" in cleaned else f"//{cleaned}").hostname or ""
    return host.lower().removeprefix("www.")


INDEX_HOSTS = frozenset(
    {
        "theporndb.net",
        "stashdb.org",
        "fansdb.cc",
        "pmvstash.org",
        "iafd.com",
        "freeones.com",
        "indexxx.com",
        "babepedia.com",
        "boobpedia.com",
        "data18.com",
        "adultfilmdatabase.com",
        "wikipedia.org",
        "imdb.com",
    }
)


def is_index_host(address: str) -> bool:
    host = host_of(address)
    return any(host == one or host.endswith(f".{one}") for one in INDEX_HOSTS) if host else False


def slug_for(address: str) -> str | None:
    host = host_of(address)
    return _by_host().get(host) if host else None


LINK_KIND = "link kind"


@dataclass(frozen=True, slots=True)
class _Names:
    by_host: dict[str, str]
    labels: frozenset[str]


@cache
def _names_in(manifest: Path) -> _Names:
    try:
        raw = dict(json.loads(manifest.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raw = {}
    by_host: dict[str, str] = {}
    names: set[str] = set()
    aliases: set[str] = set()
    link_kinds: set[str] = set()
    for key in ("icons", "withheld"):
        entries = raw.get(key)
        for entry in entries if isinstance(entries, list) else ():
            if not isinstance(entry, dict) or not str(entry.get("name") or "").strip():
                continue
            name = str(entry["name"]).strip()
            also = entry.get("aliases")
            words = (
                [str(one).strip() for one in also if str(one).strip()]
                if isinstance(also, list)
                else []
            )
            if entry.get("reason") == LINK_KIND:
                link_kinds.update(word.casefold() for word in (name, *words))
                continue
            names.add(name.casefold())
            aliases.update(word.casefold() for word in words)
            hosts = entry.get("hosts")
            for host in hosts if isinstance(hosts, list) else ():
                by_host.setdefault(host_of(str(host)), name)
    missing = raw.get("missing")
    for entry in missing if isinstance(missing, list) else ():
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        host = host_of(str(entry.get("host") or ""))
        if name and host:
            names.add(name.casefold())
            by_host.setdefault(host, name)
    by_host.pop("", None)
    return _Names(
        by_host=by_host,
        labels=frozenset(link_kinds | (aliases - names)),
    )


def name_for(address: str) -> str | None:
    host = host_of(address)
    if not host:
        return None
    known = _names_in(MANIFEST).by_host
    labels = host.split(".")
    for start in range(len(labels) - 1):
        found = known.get(".".join(labels[start:]))
        if found is not None:
            return found
    return None


def is_a_label(name: str) -> bool:
    folded = name.strip().casefold()
    return bool(folded) and folded in _names_in(MANIFEST).labels


def path_of(slug: str) -> Path | None:
    if slug not in _slugs():
        return None
    candidate = ICONS_DIR / f"{_by_slug()[slug].slug}.png"
    return candidate if candidate.is_file() else None


def slug_for_name(name: str) -> str | None:
    return _by_name().get(name.strip().lower()) if name.strip() else None


def icon_for(address: str | None, name: str | None = None) -> Path | None:
    slug = _slug_of(address, name)
    return None if slug is None else path_of(slug)


def ships_a_good_one(address: str | None, name: str | None = None) -> bool:
    slug = _slug_of(address, name)
    icon = _by_slug().get(slug) if slug is not None else None
    return icon is not None and icon.quality == "high" and path_of(icon.slug) is not None


def _slug_of(address: str | None, name: str | None) -> str | None:
    slug = slug_for(address) if address and is_a_sites_own(address) else None
    if slug is None and name:
        slug = slug_for_name(name)
    return slug


def is_a_sites_own(address: str) -> bool:
    cleaned = address.strip()
    path = urlsplit(cleaned if "//" in cleaned else f"//{cleaned}").path
    return path in ("", "/")


@cache
def token_of(path: Path) -> str:
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        digest = "unread"
    return f"{app_version() or 'dev'}-{digest}"


def icon_token(address: str | None, name: str | None = None) -> str | None:
    found = icon_for(address, name)
    return None if found is None else token_of(found)


__all__ = [
    "ICONS_DIR",
    "ICON_PIXELS",
    "LINK_KIND",
    "MANIFEST",
    "TONES",
    "SiteIcon",
    "every",
    "host_of",
    "icon_for",
    "icon_token",
    "is_a_label",
    "is_a_sites_own",
    "name_for",
    "path_of",
    "ships_a_good_one",
    "slug_for",
    "slug_for_name",
    "token_of",
    "withheld",
]
