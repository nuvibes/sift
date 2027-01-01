# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sift.kernel.access.creator_studios import Verdict, read_studio
from sift.kernel.content.perceptual import distance
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.site_icons import is_a_label, name_for, slug_for_name
from sift.kernel.urls import about_somebody, username_in

if TYPE_CHECKING:  # pragma: no cover
    from sift.slices.stash_boxes.adapter import Box

_EXACT_ALGORITHMS = frozenset({"OSHASH", "MD5"})


def _host_of(endpoint: str) -> str:
    from urllib.parse import urlsplit

    return (urlsplit(endpoint).hostname or endpoint).lower()


def _site_of(one: Mapping[str, Any]) -> dict[str, Any]:
    site = one.get("site")
    return site if isinstance(site, dict) else {}


def _posting_site(one: Mapping[str, Any]) -> bool:
    site = _site_of(one)
    return not about_somebody(str(site.get("url") or one.get("url") or ""), site.get("category"))


def _accounts(raw: Mapping[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for one in raw.get("urls") or []:
        if not isinstance(one, dict) or not one.get("url") or not _posting_site(one):
            continue
        url = str(one.get("url"))
        handle = username_in(url)
        if not handle:
            continue
        out.append({"site": name_for(url) or "", "handle": handle, "url": url})
    return out


def _reference_links(raw: Mapping[str, Any]) -> list[str]:
    return [
        str(one.get("url"))
        for one in raw.get("urls") or []
        if isinstance(one, dict)
        and one.get("url")
        and (not _posting_site(one) or not username_in(str(one.get("url"))))
    ]


def _person(box: Box, raw: Mapping[str, Any], *, confidence: float) -> FoundRecord:
    measurements = [
        raw.get("band_size"),
        raw.get("cup_size"),
        raw.get("waist_size"),
        raw.get("hip_size"),
    ]
    fields: dict[str, object] = {
        "name": raw.get("name"),
        "aliases": [one for one in (raw.get("aliases") or []) if isinstance(one, str)],
        "disambiguation": raw.get("disambiguation"),
        "gender": raw.get("gender"),
        "birth_date": raw.get("birth_date"),
        "country": raw.get("country"),
        "ethnicity": raw.get("ethnicity"),
        "eye_color": raw.get("eye_color"),
        "hair_color": raw.get("hair_color"),
        "height_cm": raw.get("height"),
        "measurements": "-".join(str(one) for one in measurements if one),
        "breast_type": raw.get("breast_type"),
        "career_start_year": raw.get("career_start_year"),
        "career_end_year": raw.get("career_end_year"),
        "tattoos": _marks(raw.get("tattoos")),
        "piercings": _marks(raw.get("piercings")),
        "links": _reference_links(raw),
        "accounts": _accounts(raw),
    }
    return FoundRecord(
        source_id=box.id,
        remote_id=str(raw.get("id") or ""),
        subject=Subject.PERSON,
        name=str(raw.get("name") or ""),
        disambiguation=raw.get("disambiguation") or None,
        image_url=_picture(raw.get("images")),
        pictures=_pictures(raw.get("images")),
        file_count=raw.get("scene_count"),
        fields={key: value for key, value in fields.items() if value not in (None, "", [])},
        extra=_extra(raw, taken=_PERSON_TAKEN),
        confidence=confidence,
    )


def _site(box: Box, raw: Mapping[str, Any], *, confidence: float) -> FoundRecord:
    parent = raw.get("parent") if isinstance(raw.get("parent"), dict) else {}
    own = str(raw.get("name") or "").strip()
    aliases = [one for one in (raw.get("aliases") or []) if isinstance(one, str)]
    name = own if parent else network_name(own)
    if name != own:
        aliases.append(own)
    box_parent = str((parent or {}).get("name") or "").strip()
    parent_name = network_name(box_parent) if box_parent else ""
    if parent_name.casefold() == (name or own).casefold():
        parent_name = ""
    fields: dict[str, object] = {
        "name": name or None,
        "aliases": aliases,
        "parent": parent_name or None,
        "links": [
            one.get("url")
            for one in (raw.get("urls") or [])
            if isinstance(one, dict) and one.get("url")
        ],
    }
    parent_id = str((parent or {}).get("id") or "")
    refs = (
        {Subject.SITE.value: dict.fromkeys((parent_name, box_parent), parent_id)}
        if parent_name and parent_id
        else {}
    )
    return FoundRecord(
        source_id=box.id,
        remote_id=str(raw.get("id") or ""),
        subject=Subject.SITE,
        name=str(raw.get("name") or ""),
        disambiguation=(parent or {}).get("name"),
        image_url=_picture(raw.get("images")),
        fields={key: value for key, value in fields.items() if value not in (None, "", [])},
        confidence=confidence,
        refs=refs,
    )


def without_network_word(name: str, *, bracketed: bool) -> str:
    # quirk: A regex with spaces on both sides of an optional bracket takes cubic time over a run of spaces
    text = name.rstrip()
    closed = text.endswith(")")
    inner = text[:-1].rstrip() if closed else text
    if inner[-7:].lower() != "network":
        return name
    before = inner[:-7].rstrip()
    opened = before.endswith("(")
    if bracketed and not (opened and closed):
        return name
    return before[:-1] if opened else before


def network_name(name: str) -> str:
    cleaned = name.strip()
    bare = without_network_word(cleaned, bracketed=True).strip()
    return bare or cleaned


def _person_from_studio(box: Box, raw: Mapping[str, Any], *, confidence: float) -> FoundRecord:
    parent = raw.get("parent") if isinstance(raw.get("parent"), dict) else {}
    fields: dict[str, object] = {
        "name": raw.get("name"),
        "aliases": [one for one in (raw.get("aliases") or []) if isinstance(one, str)],
        "links": [
            one.get("url")
            for one in (raw.get("urls") or [])
            if isinstance(one, dict) and one.get("url")
        ],
    }
    return FoundRecord(
        source_id=box.id,
        remote_id=str(raw.get("id") or ""),
        subject=Subject.PERSON,
        name=str(raw.get("name") or ""),
        disambiguation=(parent or {}).get("name"),
        image_url=_picture(raw.get("images")),
        fields={key: value for key, value in fields.items() if value not in (None, "", [])},
        confidence=confidence,
    )


def _tag(box: Box, raw: Mapping[str, Any], *, confidence: float) -> FoundRecord:
    category = raw.get("category") if isinstance(raw.get("category"), dict) else {}
    fields: dict[str, object] = {
        "name": raw.get("name"),
        "description": raw.get("description"),
        "aliases": [one for one in (raw.get("aliases") or []) if isinstance(one, str)],
        "category": (category or {}).get("name"),
    }
    return FoundRecord(
        source_id=box.id,
        remote_id=str(raw.get("id") or ""),
        subject=Subject.TAG,
        name=str(raw.get("name") or ""),
        disambiguation=(category or {}).get("name"),
        fields={key: value for key, value in fields.items() if value not in (None, "", [])},
        confidence=confidence,
    )


def _evidence(raw: Mapping[str, Any], sent: Mapping[str, str]) -> tuple[bool, int | None]:
    exact = False
    nearest: int | None = None
    for one in raw.get("fingerprints") or ():
        if not isinstance(one, Mapping):
            continue
        algorithm = str(one.get("algorithm") or "").upper()
        value = str(one.get("hash") or "").lower()
        if not value:
            continue
        if algorithm in _EXACT_ALGORITHMS and sent.get(algorithm) == value:
            exact = True
        elif algorithm == "PHASH" and "PHASH" in sent:
            apart = distance(sent["PHASH"], value)
            if apart is not None and (nearest is None or apart < nearest):
                nearest = apart
    return exact, nearest


def _scene(box: Box, raw: Mapping[str, Any], *, confidence: float) -> FoundRecord:
    studio = raw.get("studio") if isinstance(raw.get("studio"), dict) else {}
    creator = (studio or {}).get("name") if box.studios_are_people else None
    people = [
        one.get("as") or (one.get("performer") or {}).get("name")
        for one in (raw.get("performers") or [])
        if isinstance(one, dict)
    ]
    account = (
        None
        if box.studios_are_people
        else creator_account(studio or {}) or creator_store(studio or {}, _credited(raw))
    )
    refs = _scene_refs(box, raw, studio or {}, creator, account)
    fields: dict[str, object] = {
        "title": raw.get("title"),
        "details": raw.get("details"),
        "release_date": raw.get("release_date"),
        "production_date": raw.get("production_date"),
        "site_code": raw.get("code"),
        "duration_ms": (raw.get("duration") or 0) * 1000 or None,
        "site": None
        if box.studios_are_people or account is not None
        else (studio or {}).get("name"),
        "accounts": [account.entry()] if account is not None else None,
        "creator": creator,
        "people": [one for one in [creator, *people] if one],
        "tags": [
            str(one.get("name"))
            for one in (raw.get("tags") or [])
            if isinstance(one, dict) and one.get("name")
        ],
        "links": [
            one.get("url")
            for one in (raw.get("urls") or [])
            if isinstance(one, dict) and one.get("url")
        ],
    }
    return FoundRecord(
        source_id=box.id,
        remote_id=str(raw.get("id") or ""),
        subject=Subject.ASSET,
        name=str(raw.get("title") or "Untitled"),
        disambiguation=(studio or {}).get("name"),
        image_url=_picture(raw.get("images")),
        fields={key: value for key, value in fields.items() if value not in (None, "", [])},
        confidence=confidence,
        refs=refs,
    )


def _scene_refs(
    box: Box,
    raw: Mapping[str, Any],
    studio: Mapping[str, Any],
    creator: object,
    account: CreatorAccount | None = None,
) -> dict[str, dict[str, str]]:
    people: dict[str, str] = {}
    sites: dict[str, str] = {}
    usernames: dict[str, str] = {}
    studio_id = str(studio.get("id") or "")
    if creator and studio_id:
        people[str(creator)] = studio_id
    elif account is not None and studio_id:
        usernames[account.handle] = studio_id
    elif not box.studios_are_people and studio.get("name") and studio_id:
        sites[str(studio["name"])] = studio_id
    for one in raw.get("performers") or []:
        if not isinstance(one, dict):
            continue
        performer = one.get("performer") if isinstance(one.get("performer"), dict) else {}
        name = one.get("as") or (performer or {}).get("name")
        remote_id = str((performer or {}).get("id") or "")
        if name and remote_id:
            people.setdefault(str(name), remote_id)
    refs: dict[str, dict[str, str]] = {}
    if people:
        refs[Subject.PERSON.value] = people
    if sites:
        refs[Subject.SITE.value] = sites
    if usernames:
        refs[USERNAME_REFS] = usernames
    return refs


USERNAME_REFS = "username"


def creator_studio(name: str) -> tuple[str, str] | None:
    if not name.endswith(")") or name.count("(") != 1 or name.count(")") != 1:
        return None
    before, _, network = name[:-1].partition("(")
    handle = before.rstrip()
    if not network or handle == before or not handle:
        return None
    return handle, network


@dataclass(frozen=True, slots=True)
class CreatorAccount:
    site: str
    handle: str
    url: str | None

    def entry(self) -> dict[str, str]:
        return {"site": self.site, "handle": self.handle, "url": self.url or ""}


def creator_account(studio: Mapping[str, Any]) -> CreatorAccount | None:
    parent = studio.get("parent") if isinstance(studio.get("parent"), dict) else {}
    network = without_network_word(str((parent or {}).get("name") or ""), bracketed=False).strip()
    shaped = creator_studio(str(studio.get("name") or "").strip())
    if not network or shaped is None:
        return None
    if shaped[1].strip().casefold() != network.casefold():
        return None
    handle = shaped[0].strip()
    for one in studio.get("urls") or []:
        url = str(one.get("url") or "").strip() if isinstance(one, dict) else ""
        site = name_for(url) if url else None
        if site:
            return CreatorAccount(site=site, handle=handle, url=url)
    if is_a_label(network) or slug_for_name(network) is None:
        return None
    return CreatorAccount(site=network, handle=handle, url=None)


def _credited(raw: Mapping[str, Any]) -> list[str]:
    names: list[str] = []
    for one in raw.get("performers") or []:
        if not isinstance(one, dict):
            continue
        performer = one.get("performer") if isinstance(one.get("performer"), dict) else {}
        for name in (one.get("as"), (performer or {}).get("name")):
            if isinstance(name, str) and name.strip():
                names.append(name)
    return names


def creator_store(studio: Mapping[str, Any], credited: list[str]) -> CreatorAccount | None:
    name = str(studio.get("name") or "").strip()
    if not name:
        return None
    aliases = [one for one in (studio.get("aliases") or []) if isinstance(one, str)]
    links = [
        str(one.get("url"))
        for one in (studio.get("urls") or [])
        if isinstance(one, dict) and one.get("url")
    ]
    reading = read_studio(name, aliases, links, [credited])
    if reading.verdict is not Verdict.USERNAME or reading.home is None:
        return None
    home = reading.home
    return CreatorAccount(site=home.site, handle=home.handle, url=home.url)


_PERSON_TAKEN = frozenset(
    {
        "id",
        "name",
        "disambiguation",
        "aliases",
        "gender",
        "birth_date",
        "country",
        "ethnicity",
        "eye_color",
        "hair_color",
        "height",
        "cup_size",
        "band_size",
        "waist_size",
        "hip_size",
        "breast_type",
        "career_start_year",
        "career_end_year",
        "tattoos",
        "piercings",
        "images",
        "urls",
        "merged_into_id",
    }
)


def _extra(raw: Mapping[str, Any], *, taken: frozenset[str]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in raw.items():
        if key in taken or value is None or value == "" or value == [] or value == {}:
            continue
        out[key] = value
    return out


def ranked(found: list[FoundRecord], term: str) -> list[FoundRecord]:
    words = [one for one in term.casefold().split() if one]
    if not words:
        return found
    marked = [
        dataclasses.replace(one, every_word=all(word in _every_name(one) for word in words))
        for one in found
    ]
    return [one for one in marked if one.every_word] + [one for one in marked if not one.every_word]


def _every_name(found: FoundRecord) -> str:
    aliases = found.fields.get("aliases")
    spellings = [found.name, found.disambiguation or ""]
    if isinstance(aliases, list):
        spellings.extend(str(one) for one in aliases)
    return " ".join(spellings).casefold()


def _marks(raw: Any) -> list[str]:
    out = []
    for one in raw or []:
        if not isinstance(one, dict):
            continue
        where, what = one.get("location"), one.get("description")
        out.append(f"{where}: {what}" if where and what else str(where or what or ""))
    return [one for one in out if one]


def _picture(images: Any) -> str | None:
    every = _pictures(images)
    return every[0] if every else None


def _pictures(images: Any) -> tuple[str, ...]:
    sized: list[dict[str, Any]] = []
    unsized: list[dict[str, Any]] = []
    for one in images or []:
        if not isinstance(one, dict) or not one.get("url"):
            continue
        width, height = one.get("width"), one.get("height")
        if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
            sized.append(one)
        else:
            unsized.append(one)
    ranked = sorted(sized, key=lambda one: -(one["width"] * one["height"])) + unsized
    return tuple(dict.fromkeys(str(one["url"]) for one in ranked))
