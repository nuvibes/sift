# SPDX-License-Identifier: AGPL-3.0-or-later
"""From an asset to a file a decoder can open."""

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


#: How long a job whose copies are all out of reach waits before it looks again, attempt handed back.
AWAY_WAIT = 600.0


class MissingAsset(NoLongerApplies):
    """The file has left the library, itself or with its folder: its task ends, and did not fail."""

    def __init__(self, message: str = NOT_IN_THE_LIBRARY) -> None:
        super().__init__(message)


class InNoFolder(MissingAsset):
    """Every library folder the file was in has been removed. Its row is kept, for one added again."""


class NoReadableCopy(Exception):
    """No copy of this asset could be read: one of the two below."""


class CopiesAway(NoReadableCopy, JobHeld):
    """A drive or share a copy lives on is not answering: the job waits for it, attempt handed back."""

    def __init__(self, message: str, *, retry_in: float = AWAY_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


class CopiesGone(NoReadableCopy, JobFailedPermanently):
    """Every copy is gone from where Sift last saw it, its folder answering: no retry finds it."""

    expected = True

    def __init__(self, message: str, *, gone: Sequence[Location] = ()) -> None:
        super().__init__(message)
        self.gone = gone


@dataclass(frozen=True, slots=True)
class Source:
    """An asset, a file of it a decoder can open (`path`), and the user's own file (`original`).

    Where the file was read from a share at its take-in and that copy is still kept, both are the
    local copy: the same bytes, so no pass after the take-in reads the share again."""

    asset: Asset
    location: Location
    path: Path
    original: Path


#: What a task says of a picture its archive will not give up.
UNREAD_ARCHIVE = (
    "Sift couldn't read the picture out of the archive the picture is in. The archive may be "
    "damaged or only partly downloaded."
)

_AWAY = "away"
_GONE = "gone"


async def resolve(store: ContentStore, asset_id: str) -> Source:
    """Find an asset and the first copy that opens; a location known to be missing is not tried."""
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

    # In no library folder: its folder was removed, before this task or while it looked.
    if not await store.locations(asset_id):
        raise InNoFolder
    if lost[_AWAY]:
        raise CopiesAway(
            f"None of the {len(locations)} known copies of this file could be opened. The drive "
            "or network share the file is on may not be connected, so the task waits for the "
            "drive or share."
        )
    raise CopiesGone(
        f"None of the {len(locations)} known copies of this file is where it was. The file may "
        "have been moved or deleted, and scanning its folder brings the library up to date.",
        gone=lost[_GONE],
    )


async def _answered(store: ContentStore, location: Location) -> Path | str | None:
    """`_where`, `_AWAY` where it stopped answering, or None where the location cannot be used."""
    try:
        return await _where(store, location)
    except lanes.StoppedAnswering:
        log.warning("media.copy_stopped_answering", location_id=location.id)
        return _AWAY
    except (LookupError, ValueError) as exc:
        log.warning("media.location_unusable", location_id=location.id, reason=str(exc))
        return None


async def _where(store: ContentStore, location: Location) -> Path | str:
    """The file holding this copy, or whether its drive is away or the file gone from it."""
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
    """A yes or no about `path` from its drive or share, given up on as every read of it is."""
    return await lanes.ask(path, question)


async def _opened(store: ContentStore, location: Location, container: Path) -> Path | None:
    """A path a decoder can open for a copy whose file is there; None if reading it out failed
    on the way, as a share that drops does."""
    if not location.inside_an_archive:
        return container
    try:
        return await store.path_of(location)
    except ArchiveRefused as refused:
        if is_disk_full(refused):
            raise WaitingForSpace(
                "Waiting for space. The disk Sift keeps its cache on is full, so a picture "
                "inside an archive couldn't be read out. Free some space and the task "
                "continues."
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


#: How many seeked moments a video's products ask for, at the fewest, when a whole read is weighed
#: against seeking over the share.
SEEKED_MOMENTS = 4

#: This machine's measured rates for a file, as the self-test kept them (`rates_from`).
_RATES: list[Callable[[Path], Awaitable[ReadRates | None]]] = []


def rates_from(provider: Callable[[Path], Awaitable[ReadRates | None]] | None) -> None:
    """Where `spooled` asks a share's measured rates; None forgets it."""
    _RATES[:] = [] if provider is None else [provider]


async def spool_bound(store: ContentStore, source: Source) -> int:
    """The largest file read whole into the cache before a tool opens it, in bytes; 0 for none.

    Only where the storage's places are the scarce thing: a capped lane (a share, or a storage
    measured to few places) with every place taken or asked for as the file is opened. A local
    disk, and a share with a place free (as few decoders as places, a weak processor), keep the
    tools reading the file itself, so the copy never costs where the places are not short. Then:
    room = min(budget / 16, free - max(budget, disk / 10)) over the cache's copies budget and its
    disk, so the spool never fills the disk nor takes more than its share of the budget.
    A picture is read whole by its decoder anyway: bound = room. A video is spooled only while its
    whole read is no slower than seeking it over the share, as the self-test measured the share:
    bound = min(room, rate * seek_seconds * SEEKED_MOMENTS); with no self-test, none."""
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
    """`source`, read from a share's file into the cache first where it is small enough
    (`spool_bound`): the share's place is held for one sequential read, and no tool's decode holds
    it after. Each running task spools only its own file, so the files waiting in the spool are
    never more than the tasks the hardware budget lets run."""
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
    """`resolve`, and a readable copy where a decoder cannot read the file itself: an animated WebP,
    a HEIF photograph, a JPEG a browser turns."""
    source = await spooled(store, await resolve(store, asset_id))
    # Here, not at the top: the WebP module imports this one.
    from sift.kernel import jpeg_turn, webp

    # ffmpeg reads one tile of a HEIF photograph; libheif reads it whole.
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
