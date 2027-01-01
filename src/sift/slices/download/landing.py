# SPDX-License-Identifier: AGPL-3.0-or-later
"""The landing: who posted a download, and every file it fetched named and let in through the gate."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn

from sift.kernel.destination import resolve_destination
from sift.kernel.ingress import IngressRejected, NoDestination, Origin, Reason
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.jobs.retrying import WaitingForSpace
from sift.kernel.seams import MakeRoom
from sift.slices.download import naming
from sift.slices.download.attempt import ROOM_WAIT_SECONDS, Reach, _free_bytes, on_route
from sift.slices.download.endings import (
    _animated_webp_message,
    _format_message,
    _give_up,
    _quarantined_message,
    _retry_or_give_up,
    _truncated_message,
)
from sift.slices.download.job_seams import (
    _MIN_FREE_DISK_BYTES,
    CreatorReader,
    ImportFile,
    ImportOutcome,
)
from sift.slices.download.service import DownloadService
from sift.slices.download.site_options import SiteOptions
from sift.slices.download.sources.registry import Attribution
from sift.slices.download.sources.resolved import Fetched, NameFacts
from sift.slices.download.url_guard import confine_to


@dataclass
class Who:
    """Who posted a download, and how that was learned, which nothing can work out afterwards."""

    username: str | None
    named_by_resolver: bool = False
    from_page: bool = False


async def who_posted(
    attribution: Attribution,
    fetched: Fetched,
    url: str,
    reach: Reach,
    read_creator: CreatorReader,
) -> Who:
    """Who posted it, settled after the fetch and before the first file is named.

    The same answer names the file, files it and fills the row. The address wins where it names
    somebody; else what resolving it learned; else the page is asked, once, on the held route.
    """
    site = attribution.site
    username = attribution.username
    named_by_resolver = False
    if site is not None and username is None and fetched.username:
        username = fetched.username
        named_by_resolver = True

    from_page = False
    if site is not None and username is None and attribution.names_creators:
        username = await on_route(
            reach, lambda proxy: read_creator(url, proxy=proxy), what="creator"
        )
        from_page = username is not None
    return Who(username, named_by_resolver=named_by_resolver, from_page=from_page)


@dataclass
class Landed:
    """What arrived: the files let in, the names they landed under, and what the last was named from."""

    arrived: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    #: Kept on the row so the naming preview shows a real name from this Site.
    named_from: naming.Facts | None = None
    all_duplicate: bool = True


async def land(
    context: JobContext,
    service: DownloadService,
    import_file: ImportFile,
    fetched: Fetched,
    *,
    download_id: str,
    staging: Path,
    options: SiteOptions,
    site: str | None,
    username: str | None,
    dest_folder_id: str | None,
    hash_value: str,
    make_room: MakeRoom | None = None,
    floor: int = _MIN_FREE_DISK_BYTES,
) -> Landed | None:
    """Every file, named and then handed to the shared pipeline; None once the gate quarantined one.

    Every file, not the last one: an album is one paste and many files, and each needs its site,
    username and person.
    """
    landed = Landed()
    earlier = await asyncio.to_thread(_landed_before, staging)
    for fetched_file in fetched.files:
        confine_to(staging, fetched_file)
        # Let in by an earlier attempt of this job: the tool hands it back, the library has it.
        before = earlier.get(fetched_file.relative_to(staging).as_posix())
        if before is not None:
            landed.arrived.append(before[0])
            landed.names.append(fetched_file.name)
            landed.all_duplicate = landed.all_duplicate and before[1]
            continue
        # Both keyed by the path the fetcher produced, so read before the rename.
        media_key = fetched.item_keys.get(fetched_file)
        about = fetched.names.get(fetched_file, NameFacts())
        # Named in the staging directory, immediately before it is handed over: the import takes
        # its name from the file, and a template never decides where a tool writes.
        landed.named_from = naming.Facts(
            site=site,
            username=username,
            original=naming.without_tool_id(fetched_file.stem),
            id=about.id,
            n=about.n,
            title=about.title,
            posted=about.posted,
        )
        produced = await naming.rename(
            fetched_file, options.naming or naming.DEFAULT_TEMPLATE, landed.named_from
        )
        confine_to(staging, produced)
        try:
            outcome = await _let_in(
                context, service, import_file, produced, download_id, dest_folder_id
            )
        except WaitingForSpace as full:
            held = (service, download_id)
            await _wait_for_room(context, make_room, (dest_folder_id, floor), produced, full, held)
        if outcome is None:
            return None
        earlier[produced.relative_to(staging).as_posix()] = (
            outcome.asset_id,
            outcome.was_duplicate,
        )
        await asyncio.to_thread(_note_landed, staging, earlier)
        landed.arrived.append(outcome.asset_id)
        landed.names.append(produced.name)
        landed.all_duplicate = landed.all_duplicate and outcome.was_duplicate
        # Recorded once the file has been let in, never when merely resolved. Every file gets a
        # row; the asset's own id stands in where the fetcher gave no key.
        await service.record_item(
            hash_value, media_key or f"asset:{outcome.asset_id}", asset_id=outcome.asset_id
        )
    return landed


#: Beside the tool's folder, never in it: which files of this job are already in the library.
_LANDED = "landed.json"


def _landed_before(staging: Path) -> dict[str, tuple[str, bool]]:
    """What earlier attempts of this job let in, by the file's place in the folder; blocking."""
    try:
        kept = json.loads((staging.parent / _LANDED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(kept, dict):
        return {}
    return {
        str(name): (str(one[0]), bool(one[1]))
        for name, one in kept.items()
        if isinstance(one, list) and len(one) == 2
    }


def _note_landed(staging: Path, landed: dict[str, tuple[str, bool]]) -> None:
    """Write down what is in the library, replaced whole so a stop never leaves half; blocking."""
    note = staging.parent / _LANDED
    partial = note.with_name(f".{_LANDED}.partial")
    partial.write_text(
        json.dumps({name: list(one) for name, one in landed.items()}), "utf-8", newline="\n"
    )
    # The tool's own note beside its folder, written whole then named.
    partial.replace(note)  # nosemgrep: sift-no-file-removal-outside-delete-trash


async def _wait_for_room(
    context: JobContext,
    make_room: MakeRoom | None,
    into: tuple[str | None, int],
    produced: Path,
    full: WaitingForSpace,
    held: tuple[DownloadService, str],
) -> NoReturn:
    """The library folder's disk is below the free-space floor with this file on it: waited out
    while finished files move off that disk, the file kept where it arrived; otherwise the wait
    the pipeline asked for. Either way the row says why until it runs again."""
    dest_folder_id, floor = into
    service, download_id = held
    if make_room is not None:
        destination = await resolve_destination(context.library, dest_folder_id)
        disk = Path(destination.root.abs_path)
        size = (await asyncio.to_thread(produced.stat)).st_size
        if await asyncio.to_thread(_free_bytes, disk) < size + floor:
            room = await make_room(disk, size + floor)
            if room is not None and room.coming:
                await service.mark_waiting(download_id, room.said)
                raise WaitingForSpace(room.said, retry_in=ROOM_WAIT_SECONDS) from full
    await service.mark_waiting(download_id, str(full))
    raise full


async def _let_in(
    context: JobContext,
    service: DownloadService,
    import_file: ImportFile,
    produced: Path,
    download_id: str,
    dest_folder_id: str | None,
) -> ImportOutcome | None:
    """One file through the gate, hashing and indexing; None where the gate quarantined it."""
    try:
        return await import_file(
            path=produced,
            origin=Origin.DOWNLOAD,
            dest_folder_id=dest_folder_id,
            ctx=context,
        )
    except NoDestination as gone:
        # The bytes arrived intact and the place they were going is not there. The pipeline's own
        # sentence names the folder and says what to check.
        await _give_up(service, download_id, str(gone))
    except IngressRejected as exc:
        if exc.reason is Reason.NOT_DECODABLE:
            await _retry_or_give_up(context, service, download_id, _truncated_message())
            raise
        # Quarantined, not failed: the file arrived in full and the gate refused what was inside,
        # so a retry would fetch the same bytes and quarantine them again.
        said = {
            Reason.ANIMATED_WEBP_UNREADABLE: _animated_webp_message(),
            Reason.FORMAT_NOT_PROCESSED: _format_message(exc.detected),
        }.get(exc.reason, _quarantined_message())
        await service.mark_quarantined(download_id, error=said)
        return None
