# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from sift.slices.download import naming

MediaType = Literal["video", "image", "gif", "other"]

FetchRoute = Literal["direct", "ytdlp", "gallerydl"]


@dataclass(frozen=True, slots=True)
class ResolvedItem:
    index: int
    url: str
    media_type: MediaType
    ext: str
    referer: str = ""
    expected_bytes: int | None = None
    duration_sec: float | None = None
    filename: str | None = None
    backend: FetchRoute = "direct"
    fallback_backend: FetchRoute | None = None
    refetch_url: str | None = None
    accept: str | None = None
    cookie: str | None = None
    media_key: str | None = None
    item_id: str | None = None

    @classmethod
    def subprocess(
        cls,
        *,
        source_url: str,
        backend: FetchRoute,
        fallback_backend: FetchRoute | None = None,
        index: int = 0,
        referer: str = "",
    ) -> ResolvedItem:
        return cls(
            index=index,
            url=source_url,
            media_type="other",
            ext="",
            referer=referer,
            backend=backend,
            fallback_backend=fallback_backend,
        )


def stable_key(item: ResolvedItem) -> str:
    if item.media_key:
        return item.media_key
    split = urlsplit(item.url)
    return f"{split.netloc}{split.path}" if split.path else item.url


@dataclass(frozen=True, slots=True)
class ResolvedMedia:
    site: str
    source_url: str
    source_host: str
    items: list[ResolvedItem] = field(default_factory=list)
    username: str | None = None
    title: str | None = None
    post_id: str | None = None
    posted: datetime | date | None = None


@dataclass(frozen=True, slots=True)
class NameFacts:
    id: str | None = None
    n: int | None = None
    title: str | None = None
    posted: datetime | date | None = None


@dataclass(frozen=True, slots=True)
class LeftOut:
    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class Fetched:
    files: list[Path]
    username: str | None = None
    item_keys: dict[Path, str] = field(default_factory=dict)
    names: dict[Path, NameFacts] = field(default_factory=dict)
    offered: int = 0
    left_out: list[LeftOut] = field(default_factory=list)


def item_name_facts(media: ResolvedMedia, item: ResolvedItem) -> NameFacts:
    return NameFacts(
        id=item.item_id or media.post_id,
        n=item.index + 1 if len(media.items) > 1 else None,
        title=media.title,
        posted=media.posted,
    )


_PICTURE_OF_POST = r"{post_id}_(?P<n>\d{{1,4}})"


def tool_file_name_facts(
    media: ResolvedMedia, path: Path, said: NameFacts | None, *, one_of: int
) -> NameFacts:
    number: int | None = None
    if media.post_id and one_of > 1:
        found = re.fullmatch(_PICTURE_OF_POST.format(post_id=re.escape(media.post_id)), path.stem)
        number = int(found.group("n")) if found else None
    return NameFacts(
        id=(said.id if said else None) or naming.tool_id(path.stem) or media.post_id,
        n=number,
        title=media.title or (said.title if said else None),
        posted=media.posted or (said.posted if said else None),
    )


__all__ = [
    "FetchRoute",
    "Fetched",
    "LeftOut",
    "MediaType",
    "NameFacts",
    "ResolvedItem",
    "ResolvedMedia",
    "item_name_facts",
    "stable_key",
    "tool_file_name_facts",
]
