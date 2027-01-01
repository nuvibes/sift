# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from sift.kernel.config import Settings
from sift.kernel.long_paths import tool_path
from sift.kernel.media import FFmpegError, run_json
from sift.kernel.subprocess import Priority
from sift.kernel.urls import INSTAGRAM_WORDS

FIELDS: Final[tuple[str, str]] = ("Artist", "ImageDescription")

SITE_ADDRESSES: Final[Mapping[str, str]] = {"Instagram": "instagram.com"}

_NOT_A_USERNAME: Final[frozenset[str]] = INSTAGRAM_WORDS

AGREEING_PICTURES: Final[int] = 2

_USERNAME = re.compile(r"^[A-Za-z0-9._]{1,30}$")

READ_TIMEOUT_SECONDS: Final[float] = 20.0


@dataclass(frozen=True, slots=True)
class Fields:
    artist: str = ""
    description: str = ""


def probe_args(path: Path, *, settings: Settings) -> list[str]:
    return [
        settings.ffprobe_path,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-read_intervals",
        "%+#1",
        "-show_entries",
        f"frame_tags={','.join(FIELDS)}",
        "-of",
        "json",
        tool_path(path),
    ]


def understand(payload: Mapping[str, Any]) -> Fields:
    frames = payload.get("frames") or []
    if not frames or not isinstance(frames[0], Mapping):
        return Fields()
    tags = frames[0].get("tags") or {}
    if not isinstance(tags, Mapping):
        return Fields()
    kept = {name: str(tags.get(name) or "").strip() for name in FIELDS}
    return Fields(artist=kept["Artist"], description=kept["ImageDescription"])


async def read_fields(path: Path, *, settings: Settings) -> Fields:
    try:
        payload = await run_json(
            probe_args(path, settings=settings),
            time_limit=READ_TIMEOUT_SECONDS,
            priority=Priority.BACKGROUND,
            reads=path,
        )
    except FFmpegError:
        return Fields()
    return understand(payload)


def _username_of(text: str) -> str:
    return text.strip().lstrip("@").casefold()


def username_in_address(address: str) -> str | None:
    parts = [one for one in urlsplit(address).path.split("/") if one]
    if len(parts) != 1 or parts[0].casefold() in _NOT_A_USERNAME:
        return None
    return parts[0] if _USERNAME.match(parts[0]) else None


def names_the_site(address: str, site: str) -> bool:
    host = SITE_ADDRESSES.get(site)
    if host is None:
        return False
    where = urlsplit(address)
    if where.scheme not in ("http", "https"):
        return False
    name = where.hostname or ""
    return name == host or name.endswith(f".{host}")


def agreed_name(readings: Sequence[Fields], site: str) -> tuple[str, int] | None:
    said: dict[str, str] = {}
    spoke = 0
    for reading in readings:
        if not reading.artist or not _USERNAME.match(reading.artist.strip().lstrip("@")):
            continue
        if not names_the_site(reading.description, site):
            continue
        named = username_in_address(reading.description)
        if named is not None and _username_of(named) != _username_of(reading.artist):
            return None
        spoke += 1
        said.setdefault(_username_of(reading.artist), reading.artist.strip().lstrip("@"))
        if len(said) > 1:
            return None
    if spoke < AGREEING_PICTURES or not said:
        return None
    return next(iter(said.values())), spoke
