# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from zipfile import BadZipFile

from sift.kernel import heif, lanes
from sift.kernel.archives import ArchiveRefused
from sift.kernel.config import Settings
from sift.kernel.content import Asset, ContentStore, Location, LocationStatus
from sift.kernel.jobs.file_gone import NOT_IN_THE_LIBRARY, found_at
from sift.kernel.jobs.queue_rows import JobFailedPermanently, JobHeld, NoLongerApplies
from sift.kernel.jobs.retrying import WaitingForSpace, is_disk_full
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path

if TYPE_CHECKING:
    from sift.kernel.media_frames import ReadRates

log = get_logger("sift.kernel.media")


AWAY_WAIT = 600.0


class MissingAsset(NoLongerApplies):
    def __init__(self, message: str = NOT_IN_THE_LIBRARY) -> None:
        super().__init__(message)


class InNoFolder(MissingAsset):
    pass


class NoReadableCopy(Exception):
    pass


class CopiesAway(NoReadableCopy, JobHeld):
    def __init__(self, message: str, *, retry_in: float = AWAY_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


class CopiesGone(NoReadableCopy, JobFailedPermanently):
    expected = True

    def __init__(self, message: str, *, gone: Sequence[Location] = ()) -> None:
        super().__init__(message)
        self.gone = gone


@dataclass(frozen=True, slots=True)
class Source:
    asset: Asset
    location: Location
    path: Path
    original: Path


UNREAD_ARCHIVE = (
    "Sift couldn't open the .zip file this picture is in. It may be incomplete or damaged."
)

_AWAY = "away"
_GONE = "gone"


async def resolve(store: ContentStore, asset_id: str) -> Source:
    asset = await store.get(asset_id)
    if asset is None:
        raise MissingAsset

    locations = await store.locations(asset_id)
    present = [one for one in locations if one.status is LocationStatus.PRESENT]
    if present and (kept := await store.local_copy(asset_id)) is not None:
        return Source(asset=asset, location=present[0], path=kept, original=kept)
    lost: dict[str, list[Location]] = {_AWAY: [], _GONE: []}
    for location in locations:
        if location.status is not LocationStatus.PRESENT:
            continue
        found_at(location)
        found = await _answered(store, location)
        if found is None:
            continue
        if isinstance(found, str):
            lost[found].append(location)
            continue
        path = await _opened(store, location, found)
        if path is not None:
            return Source(asset=asset, location=location, path=path, original=path)
        lost[_AWAY].append(location)

    if not await store.locations(asset_id):
        raise InNoFolder
    if lost[_AWAY]:
        raise CopiesAway(
            f"Sift couldn't open {_copies(len(locations))}. This task"
            " waits until its drive or network share is connected."
        )
    raise CopiesGone(
        f"Sift couldn't find {_copies(len(locations))}. It may"
        " have been moved or deleted. Scan the file's folder to update your library.",
        gone=lost[_GONE],
    )


def _copies(count: int) -> str:
    return "this file" if count == 1 else f"any of the {count} copies of this file"


async def _answered(store: ContentStore, location: Location) -> Path | str | None:
    try:
        return await _where(store, location)
    except lanes.StoppedAnswering:
        log.warning("media.copy_stopped_answering", location_id=location.id)
        return _AWAY
    except (LookupError, ValueError) as exc:
        log.warning("media.location_unusable", location_id=location.id, reason=str(exc))
        return None


async def _where(store: ContentStore, location: Location) -> Path | str:
    if location.inside_an_archive:
        container = await store.container_path_of(location)
    else:
        container = await store.path_of(location)
    if await _asked(container, partial(os.path.isfile, system_path(container))):
        return container
    depth = len(PurePosixPath(location.archive_rel_path or location.rel_path).parts)
    root = container.parents[depth - 1] if 0 < depth <= len(container.parents) else None
    if root is not None and await _asked(root / "any", partial(os.path.isdir, system_path(root))):
        return _GONE
    return _AWAY


async def _asked(path: Path, question: Callable[[], bool]) -> bool:
    return await lanes.ask(path, question)


async def _opened(store: ContentStore, location: Location, container: Path) -> Path | None:
    if not location.inside_an_archive:
        return container
    try:
        return await store.path_of(location)
    except ArchiveRefused as refused:
        if is_disk_full(refused):
            raise WaitingForSpace(
                "The disk Sift uses for its cache is full. This task continues when you free up"
                " disk space."
            ) from refused
        if isinstance(refused.__cause__, OSError):
            log.warning("media.archive_unread", location_id=location.id, reason=str(refused))
            return None
        if refused.__cause__ is not None and not isinstance(
            refused.__cause__, (KeyError, BadZipFile)
        ):
            raise
        log.warning("media.archive_refused", location_id=location.id, reason=str(refused))
        raise JobFailedPermanently(UNREAD_ARCHIVE) from refused


SEEKED_MOMENTS = 4

_RATES: list[Callable[[Path], Awaitable[ReadRates | None]]] = []


def rates_from(provider: Callable[[Path], Awaitable[ReadRates | None]] | None) -> None:
    _RATES[:] = [] if provider is None else [provider]


async def spool_bound(store: ContentStore, source: Source) -> int:
    installed = lanes.installed()
    lane = None if installed is None else installed.lane_for(source.path)
    if lane is None or not lane.capped or lane.active + lane.waiting < lane.places:
        return 0
    room = await store.spool_room()
    if room <= 0 or source.asset.media_type != "video":
        return max(0, room)
    rates = await _RATES[0](source.path) if _RATES else None
    share = None if rates is None else rates.storage
    if share is None:
        return 0
    return min(room, int(share.megabytes_per_second * 1e6 * share.seek_seconds * SEEKED_MOMENTS))


async def spooled(store: ContentStore, source: Source) -> Source:
    location, asset = source.location, source.asset
    if location.inside_an_archive or source.path != source.original:
        return source
    size = location.size_bytes or asset.size_bytes or 0
    if size <= 0 or size > await spool_bound(store, source):
        return source
    try:
        kept = await store.spooled(asset.id, source.path)
    except OSError as error:
        log.info("media.spool_unread", asset_id=asset.id, reason=str(error))
        return source
    if kept is None:
        return source
    return Source(asset=asset, location=location, path=kept, original=source.original)


async def resolve_decodable(store: ContentStore, asset_id: str, *, settings: Settings) -> Source:
    source = await spooled(store, await resolve(store, asset_id))
    from sift.kernel import jpeg_turn, webp

    # quirk: ffmpeg reads one tile of a HEIF photograph
    if heif.is_heif_still(source.asset):
        readable = await heif.readable_copy(store, source.asset, source.path, settings=settings)
    elif webp.needs_a_readable_copy(source.asset):
        readable = await webp.readable_copy(store, source.asset, source.path, settings=settings)
    elif turned := await jpeg_turn.as_the_browser_draws(store, source, settings=settings):
        readable = turned
    else:
        return source
    return Source(
        asset=source.asset, location=source.location, path=readable, original=source.original
    )
