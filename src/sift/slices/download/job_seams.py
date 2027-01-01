# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sift.kernel.ingress import Origin
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.seams import MakeRoom
from sift.kernel.sizes import GIGABYTE
from sift.kernel.tunnels import EgressRouter
from sift.slices.download.site_options import SiteOptions
from sift.slices.download.sources import progress
from sift.slices.download.sources.registry import match_site
from sift.slices.download.sources.resolved import Fetched

_NOTHING_SPECIAL = SiteOptions()

_MIN_FREE_DISK_BYTES = 5 * GIGABYTE

Stopping = Callable[[], str | None]


class ImportOutcome(Protocol):
    @property
    def asset_id(self) -> str: ...
    @property
    def was_duplicate(self) -> bool: ...


class ImportFile(Protocol):
    async def __call__(
        self,
        *,
        path: Path,
        origin: Origin,
        dest_folder_id: str | None,
        ctx: JobContext,
    ) -> ImportOutcome: ...


ItemCheck = Callable[[str], Awaitable[bool]]


class Fetcher(Protocol):
    def handles(self, url: str) -> bool: ...

    async def fetch(
        self,
        url: str,
        *,
        into: Path,
        cookies_file: Path | None = None,
        proxy: str | None = None,
        already_have: ItemCheck | None = None,
        report: progress.Report = progress.nowhere,
    ) -> Fetched: ...


PreferenceReader = Callable[[], Awaitable[bool]]

FloorReader = Callable[[], Awaitable[object]]


async def _default_floor() -> object:
    return _MIN_FREE_DISK_BYTES // GIGABYTE


def floor_bytes(stored: object) -> int:
    try:
        gigabytes = int(str(stored))
    except (TypeError, ValueError):
        return _MIN_FREE_DISK_BYTES
    if gigabytes <= 0:
        return _MIN_FREE_DISK_BYTES
    return gigabytes * GIGABYTE


async def _never() -> bool:
    return False


async def _always_remember() -> bool:
    return True


async def _answer(chosen: bool | None, setting: PreferenceReader) -> bool:
    if chosen is not None:
        return chosen
    return bool(await setting())


Router = EgressRouter


def _direct_only() -> EgressRouter:
    return EgressRouter({})


CreatorReader = Callable[..., Awaitable[str | None]]


async def _no_creator(url: str, *, proxy: str | None = None) -> str | None:
    return None


MusicReader = Callable[..., Awaitable[str | None]]


async def _no_music(url: str, *, proxy: str | None = None) -> str | None:
    return None


Handler = Callable[[JobContext], Awaitable[None]]

OptionReader = Callable[[str | None], Awaitable[SiteOptions]]


async def _options_for(read: OptionReader | None, url: str) -> SiteOptions:
    if read is None:
        return SiteOptions()
    record = match_site(url)
    return await read(record.key if record is not None else None)


ArtKeeper = Callable[[str, str | None, str | None], Awaitable[None]]

Filer = Callable[..., Awaitable[int]]


@dataclass(frozen=True)
class Seams:
    may_create_people: PreferenceReader = _never
    read_creator: CreatorReader = _no_creator
    read_music: MusicReader = _no_music
    read_disk_floor: FloorReader = _default_floor
    remember_downloads: PreferenceReader = _always_remember
    router: Router | None = None
    keep_art: ArtKeeper | None = None
    file_under: Filer | None = None
    make_room: MakeRoom | None = None
