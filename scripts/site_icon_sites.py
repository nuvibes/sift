# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import site_icon_catalog as catalog
from site_icon_pages import host_of

from sift.slices.download.sources.sites.catalog import SITES


@dataclass
class Candidate:
    host: str
    name: str
    source: str
    studio_id: str | None = None
    scenes: int | None = None
    hosts: set[str] = field(default_factory=set)
    aliases: tuple[str, ...] = ()
    slug: str = ""
    box_icons: list[str] = field(default_factory=list)
    studio_image: str | None = None


PACK_EXTRAS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("imgur.com", "Imgur", ()),
    ("vixen.com", "Vixen", ()),
    ("tushy.com", "Tushy", ()),
    ("blacked.com", "Blacked", ()),
    ("deeper.com", "Deeper", ()),
    ("slayed.com", "Slayed", ()),
    ("milfy.com", "Milfy", ()),
    ("blackedraw.com", "BlackedRaw", ("Blacked Raw",)),
    ("tushyraw.com", "TushyRaw", ("Tushy Raw",)),
)


def named_sites() -> list[Candidate]:
    return [
        Candidate(host=host, name=name, source="named", hosts={host}, aliases=aliases)
        for host, name, aliases in (*PACK_EXTRAS, *catalog.NAMED_SITES)
    ]


def by_name_only() -> list[Candidate]:
    return [
        Candidate(host="", name=name, source="kind", slug=slug, aliases=also)
        for slug, name, also in catalog.LINK_KINDS
    ]


_SECOND_LEVEL = frozenset({"com", "co", "net", "org", "ac", "gov", "edu", "ne", "or", "go"})


def slug_of(host: str, taken: dict[str, str]) -> str:
    labels = [part for part in host.split(".") if part]
    if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        labels = labels[:-1]
    stem = labels[-2] if len(labels) > 1 else labels[0]
    base = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "site"
    if taken.get(base) in (None, host):
        return base
    widened = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-")
    return widened


def sift_supported() -> list[Candidate]:
    found: list[Candidate] = []
    for record in SITES:
        hosts = {host_of(one) for one in record.hosts}
        hosts.discard("")
        if not hosts:
            continue
        first = host_of(record.hosts[0])
        found.append(Candidate(host=first, name=record.site, source="sift", hosts=hosts))
    return found


def merge(layers: list[list[Candidate]]) -> list[Candidate]:
    by_host: dict[str, Candidate] = {}
    for layer in layers:
        for one in layer:
            for host in list(one.hosts | {one.host}):
                joined = catalog.HOST_JOINS.get(host)
                if joined:
                    one.hosts.add(joined)
                    if one.host == host:
                        one.host = joined
            held = next(
                (by_host[host] for host in sorted(one.hosts | {one.host}) if host in by_host), None
            )
            if held is None:
                held = one
            elif held is not one:
                held.hosts |= one.hosts
                held.aliases = tuple(dict.fromkeys((*held.aliases, *one.aliases, one.name)))
                held.box_icons = list(dict.fromkeys((*held.box_icons, *one.box_icons)))
                held.studio_image = held.studio_image or one.studio_image
                if one.scenes is not None and (held.scenes or 0) < one.scenes:
                    held.scenes = one.scenes
                    held.studio_id = held.studio_id or one.studio_id
            for host in held.hosts | {held.host}:
                by_host[host] = held
    once = {id(one): one for one in by_host.values()}
    _name_by_the_catalog(once.values())
    return sorted(
        once.values(),
        key=lambda one: (0 if one.source == "sift" else 1, -(one.scenes or 0), one.host),
    )


def _name_by_the_catalog(merged: Iterable[Candidate]) -> None:
    for one in merged:
        named = next((catalog.NAMES[h] for h in sorted(one.hosts) if h in catalog.NAMES), None)
        if named and named != one.name:
            one.aliases = (*one.aliases, one.name)
            one.name = named
        extra = [word for host in sorted(one.hosts) for word in catalog.ALIASES.get(host, ())]
        own = one.name.strip().lower()
        one.aliases = tuple(
            word
            for word in dict.fromkeys((*one.aliases, *extra))
            if word.strip() and word.strip().lower() != own
        )


def held_sites(held: dict[str, Any]) -> list[Candidate]:
    found: list[Candidate] = []
    for entry in [*held.get("icons", []), *held.get("withheld", [])]:
        if not isinstance(entry, dict):
            continue
        hosts = [str(one) for one in entry.get("hosts") or []]
        if not hosts:
            continue
        picture, address = str(entry.get("picture") or ""), str(entry.get("picture_url") or "")
        found.append(
            Candidate(
                host=hosts[0],
                name=str(entry.get("name") or entry["slug"]),
                source=str(entry.get("source") or "held"),
                studio_id=entry.get("studio_id"),
                scenes=entry.get("files"),
                hosts=set(hosts),
                aliases=tuple(str(one) for one in entry.get("aliases") or []),
                slug=str(entry["slug"]),
                studio_image=address if picture == "stash-box studio logo" else None,
                box_icons=[address] if picture == "stash-box site icon" else [],
            )
        )
    for entry in held.get("missing", []):
        host = str(entry.get("host") or "") if isinstance(entry, dict) else ""
        if "." in host:
            found.append(
                Candidate(
                    host=host, name=str(entry.get("name") or host), source="held", hosts={host}
                )
            )
    return found


def withheld_reason(one: Candidate) -> str | None:
    return catalog.withheld_reason(one.hosts | {one.host} - {""}, kind=one.source == "kind")


def withheld_entry(one: Candidate, reason: str) -> dict[str, object]:
    return {
        "slug": one.slug,
        "name": one.name,
        "hosts": sorted(one.hosts - {""}),
        **({"aliases": sorted(one.aliases)} if one.aliases else {}),
        "source": one.source,
        "studio_id": one.studio_id,
        "files": one.scenes,
        "reason": reason,
        "why": catalog.WITHHELD_WHY[reason],
    }
