# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import shutil
import time
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from enum import StrEnum
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.archives import (
    ArchiveRefused,
    CopyChanged,
    Member,
    OpenArchive,
    copy_settled,
    extract_member,
    is_archive,
)
from sift.kernel.archives import inspect as inspect_archive
from sift.kernel.config import Settings
from sift.kernel.content import (
    FileStillChanging,
    Ingested,
    LocationStatus,
)
from sift.kernel.content.hashing import identity_file
from sift.kernel.content.identity_places import ArchivePlace, KnownPlace
from sift.kernel.ingress import (
    TRANSIENT_REASONS,
    IngressRejected,
    IngressResult,
    Origin,
    Reason,
    verify_format,
    verify_ingress,
)
from sift.kernel.jobs import (
    STOP_TO_PAUSE,
    JobCanceled,
    JobContext,
    JobPaused,
)
from sift.kernel.jobs.retrying import WaitingForSpace, is_disk_full
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import drop_scratch, scratch_folder, system_path, system_tree
from sift.slices.library_roots.asking_for_probes import NEW_FILE as NEW_FILE
from sift.slices.library_roots.asking_for_probes import PROBE as PROBE
from sift.slices.library_roots.asking_for_probes import (
    _probe_if_it_never_was,
    _probe_payload,
    _probe_unless_already_coming,
)
from sift.slices.library_roots.moved_files import MovedFiles
from sift.slices.library_roots.service import LibraryService, TakenWhole
from sift.slices.library_roots.sweeping import _folder_for
from sift.slices.library_roots.walking import _STILL_EXTENSIONS, NO_MOVES, Walked, _root_answer

if TYPE_CHECKING:
    from sift.slices.library_roots.jobs import ArchiveSettled
    from sift.slices.library_roots.walking import FolderMoves, _Rows

log = get_logger(__name__)


NONE_WHOLE: Mapping[str, TakenWhole] = MappingProxyType({})


NANOSECONDS_PER_SECOND = 1_000_000_000


EMPTY_SETTLED_SECONDS = 3_600


LOCAL_COPY_VIDEOS_UP_TO = 64 * 1024**2


BEAT_SECONDS = 2.0


class Heartbeat:
    def __init__(self, context: JobContext) -> None:
        self._context = context
        self._written = float("-inf")

    async def __call__(self) -> bool:
        if self._context.called_off():
            raise JobCanceled(f"job {self._context.job.id} is no longer this worker's")
        if self._context.stopping() == STOP_TO_PAUSE:
            raise JobPaused("Paused between two files")
        now = time.monotonic()
        if now - self._written < BEAT_SECONDS:
            return False
        self._written = now
        await self._context.raise_if_canceled()
        return True


def _empty_and_settled(rejection: IngressRejected, item: Walked) -> bool:
    if rejection.reason is not Reason.EMPTY:
        return False
    return time.time_ns() - item.mtime_ns >= EMPTY_SETTLED_SECONDS * 1_000_000_000


class UnansweredFolder(Exception):
    def __init__(self, directory: Path) -> None:
        super().__init__(directory.name)
        self.directory = directory


async def _unless_its_folder_went(item: Walked) -> None:
    if await lanes.read(item.path, lambda: _root_answer(item.path.parent)) is not None:
        raise UnansweredFolder(item.path.parent)


class Verdict(StrEnum):
    ARCHIVE = "archive"
    ARCHIVE_UNCHANGED = "archive_unchanged"
    REFUSED = "refused"
    UNCHANGED = "unchanged"
    RETURNED = "returned"
    MOVING = "moving"
    READ = "read"

    @property
    def reads(self) -> bool:
        return self in (Verdict.ARCHIVE, Verdict.READ)


async def _decide(
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    service: LibraryService,
    context: _Rows,
    refused: Mapping[str, tuple[int, int]],
    moves: FolderMoves = NO_MOVES,
    whole: Mapping[str, TakenWhole] = NONE_WHOLE,
) -> Verdict:
    recorded_at = moves.before(rel_path)
    if await context.content.moving_at(root_id, recorded_at):
        return Verdict.MOVING
    if is_archive(item.path):
        kept = await _kept_inside(context, item, root_id=root_id, rel_path=recorded_at, whole=whole)
        return Verdict.ARCHIVE if kept is None else Verdict.ARCHIVE_UNCHANGED
    if refused.get(recorded_at) == (item.size, item.mtime_ns):
        return Verdict.REFUSED
    known = await _recorded_state(context, root_id=root_id, rel_path=recorded_at, item=item)
    return Verdict.READ if known is None else known


async def _take_in(
    context: JobContext,
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    settings: Settings,
    service: LibraryService,
    taken_in: list[str],
    archive_settled: ArchiveSettled | None = None,
    beat: Heartbeat,
    verdict: Verdict,
    to_probe: list[str],
    to_check: list[str],
    known: list[str],
    folders: dict[str, str],
    refused: dict[str, tuple[int, int]],
    whole: dict[str, TakenWhole] | None = None,
    moved: MovedFiles,
) -> set[str]:
    if verdict is Verdict.ARCHIVE_UNCHANGED:
        return await _claim_from_rows(
            context, rel_path=rel_path, root_id=root_id, archive_settled=archive_settled
        )
    if verdict is Verdict.ARCHIVE:
        await _no_longer_whole(service, whole, root_id=root_id, rel_path=rel_path)
        async with _archive_in_hand(root_id, rel_path):
            return await _take_in_archive(
                context,
                item,
                rel_path=rel_path,
                root_id=root_id,
                settings=settings,
                service=service,
                taken_in=taken_in,
                known=known,
                archive_settled=archive_settled,
                beat=beat,
            )
    if verdict is not Verdict.READ:
        await _left_as_recorded(context, verdict, root_id=root_id, rel_path=rel_path)
        return {rel_path}
    folder_id = await _folder_for(context, root_id, rel_path, folders)
    if await moved.placed(rel_path):
        await _forget_refusal(service, refused, root_id=root_id, rel_path=rel_path)
        return {rel_path}
    ingested = await _read_in(
        context,
        item,
        rel_path=rel_path,
        root_id=root_id,
        folder_id=folder_id,
        settings=settings,
        service=service,
    )
    if ingested is None:
        return {rel_path}
    await _forget_refusal(service, refused, root_id=root_id, rel_path=rel_path)
    _collect_probe(ingested, taken_in=taken_in, to_probe=to_probe, to_check=to_check, known=known)
    return {rel_path}


async def _read_in(
    context: JobContext,
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    folder_id: str,
    settings: Settings,
    service: LibraryService,
) -> Ingested | None:
    async with _read_once(context, item, settings=settings) as copy:
        if copy is _NOT_READ:
            log.info("library.file_not_readable_now", root_id=root_id, reason="copy")
            return None
        checked = await _let_in(
            context,
            item,
            rel_path=rel_path,
            root_id=root_id,
            settings=settings,
            service=service,
            copy=copy,
        )
        if checked is None:
            return None
        ingested = await _ingest_checked(
            context,
            item,
            checked,
            rel_path=rel_path,
            root_id=root_id,
            folder_id=folder_id,
            copied=copy is not None,
        )
        if ingested is None:
            return None
        if copy is not None and _passes_will_read(ingested):
            await context.content.keep_local_copy(ingested.asset.id, copy)
        return ingested


async def _no_longer_whole(
    service: LibraryService, whole: dict[str, TakenWhole] | None, *, root_id: str, rel_path: str
) -> None:
    if whole is not None and whole.pop(rel_path, None) is not None:
        await service.forget_taken_whole(root_id=root_id, rel_path=rel_path)


async def _forget_refusal(
    service: LibraryService,
    refused: dict[str, tuple[int, int]],
    *,
    root_id: str,
    rel_path: str,
) -> None:
    if refused.pop(rel_path, None) is not None:
        await service.forget_rejection(root_id=root_id, rel_path=rel_path)


async def _ingest_checked(
    context: JobContext,
    item: Walked,
    checked: IngressResult,
    *,
    rel_path: str,
    root_id: str,
    folder_id: str,
    copied: bool,
) -> Ingested | None:
    from sift.slices.library_roots.turn_apart import turn_apart

    try:
        return await context.content.ingest(
            checked,
            root_id=root_id,
            rel_path=rel_path,
            folder_id=folder_id,
            mtime=item.mtime_ns // NANOSECONDS_PER_SECOND if copied else None,
            turn_apart=await turn_apart(checked),
        )
    except FileStillChanging:
        log.info("library.file_still_changing", root_id=root_id)
    except OSError:
        await _unless_its_folder_went(item)
        log.info("library.file_not_readable_now", root_id=root_id, reason="gone")
    return None


async def _removed_before(
    context: JobContext,
    item: Walked,
    checked: IngressResult,
    *,
    rel_path: str,
    root_id: str,
    service: LibraryService,
) -> bool:
    return await service.still_removed(
        root_id=root_id,
        rel_path=rel_path,
        size_bytes=item.size,
        mtime_ns=item.mtime_ns,
        identity=partial(identity_file, checked),
        held=context.content.resolve_by_identity,
    )


_IN_HAND: dict[tuple[str, str], tuple[asyncio.Lock, int]] = {}


@asynccontextmanager
async def _archive_in_hand(root_id: str, rel_path: str) -> AsyncIterator[None]:
    key = (root_id, rel_path)
    lock, holders = _IN_HAND.get(key, (asyncio.Lock(), 0))
    _IN_HAND[key] = (lock, holders + 1)
    try:
        async with lock:
            yield
    finally:
        lock, holders = _IN_HAND[key]
        if holders == 1:
            del _IN_HAND[key]
        else:
            _IN_HAND[key] = (lock, holders - 1)


async def _left_as_recorded(
    context: JobContext, verdict: Verdict, *, root_id: str, rel_path: str
) -> None:
    if verdict in (Verdict.REFUSED, Verdict.MOVING):
        return
    if verdict is Verdict.RETURNED:
        location = await context.content.location_at(root_id, rel_path)
        if location is not None and await context.content.mark_present(  # pragma: no branch
            location.id
        ):
            log.info("library.file_returned", root_id=root_id)
    await _probe_if_it_never_was(context, root_id=root_id, rel_path=rel_path)


_NOT_READ = Path("not-read")


def _worth_a_local_copy(context: JobContext, item: Walked) -> bool:
    if not lanes.storage_for(item.path).remote:
        return False
    if item.path.suffix.lower() in _STILL_EXTENSIONS:
        return True
    return not context.payload.get("scan_only") and item.size <= LOCAL_COPY_VIDEOS_UP_TO


@asynccontextmanager
async def _read_once(
    context: JobContext, item: Walked, *, settings: Settings
) -> AsyncIterator[Path | None]:
    if not _worth_a_local_copy(context, item):
        yield None
        return
    incoming = settings.cache_dir / "incoming"
    try:
        await asyncio.to_thread(os.makedirs, system_path(incoming), exist_ok=True)
        scratch = await asyncio.to_thread(scratch_folder, incoming, "copy-")
    except OSError as error:
        _unless_the_cache_is_full(error)
        raise
    try:
        copy = scratch / item.path.name
        try:
            with timing_hook("library.take_in.copy", file_size=item.size):
                copied = await lanes.read_moving(
                    item.path,
                    lambda moved: copy_settled(item.path, copy, size=item.size, moved=moved),
                )
        except CopyChanged:
            log.info("library.file_still_changing", root_id=context.payload.get("root_id"))
            yield _NOT_READ
            return
        except OSError as error:
            _unless_the_cache_is_full(error)
            await _unless_its_folder_went(item)
            yield _NOT_READ
            return
        lanes.note_read(item.path, copied)
        yield copy
    finally:
        await asyncio.to_thread(shutil.rmtree, system_tree(scratch), True)


def _unless_the_cache_is_full(error: Exception, what: str = "a file on a network share") -> None:
    if is_disk_full(error):
        raise WaitingForSpace(
            f"The disk Sift uses for its cache is full, so Sift can't copy {what} to it. This"
            " task continues when you free up disk space."
        ) from error


IN_AN_ARCHIVE = "a picture inside a .zip file"


def _passes_will_read(ingested: Ingested) -> bool:
    return ingested.asset_is_new or ingested.asset.probed_at is None


async def _through_the_gate(
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    settings: Settings,
    service: LibraryService,
    copy: Path | None = None,
) -> IngressResult | None:
    try:
        if copy is not None:
            return await asyncio.to_thread(
                verify_ingress, copy, origin=Origin.SCAN, settings=settings
            )
        return await lanes.read(
            item.path, partial(verify_ingress, item.path, origin=Origin.SCAN, settings=settings)
        )
    except lanes.StoppedAnswering:
        raise UnansweredFolder(item.path.parent) from None
    except IngressRejected as rejection:
        if rejection.reason is Reason.UNREADABLE:
            await _unless_its_folder_went(item)
        if rejection.reason in TRANSIENT_REASONS and not _empty_and_settled(rejection, item):
            log.info("library.file_not_readable_now", root_id=root_id, reason=str(rejection.reason))
            return None
        await service.remember_rejection(
            root_id=root_id,
            rel_path=rel_path,
            size_bytes=item.size,
            mtime_ns=item.mtime_ns,
            rejection=rejection,
        )
        return None


async def _let_in(
    context: JobContext,
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    settings: Settings,
    service: LibraryService,
    copy: Path | None,
) -> IngressResult | None:
    checked = await _through_the_gate(
        item, rel_path=rel_path, root_id=root_id, settings=settings, service=service, copy=copy
    )
    if checked is None or await _removed_before(
        context, item, checked, rel_path=rel_path, root_id=root_id, service=service
    ):
        return None
    left_out = await _in_a_format_left_out(
        context,
        item,
        checked,
        rel_path=rel_path,
        root_id=root_id,
        settings=settings,
        service=service,
    )
    return None if left_out else checked


async def _in_a_format_left_out(
    context: JobContext,
    item: Walked,
    checked: IngressResult,
    *,
    rel_path: str,
    root_id: str,
    settings: Settings,
    service: LibraryService,
) -> bool:
    try:
        async with lanes.reading(checked.path):
            await verify_format(checked, settings=settings)
    except IngressRejected as rejection:
        try:
            known = await context.content.resolve_by_identity(await identity_file(checked))
        except (FileStillChanging, OSError):
            return True
        if known is not None:
            return False
        await service.remember_rejection(
            root_id=root_id,
            rel_path=rel_path,
            size_bytes=item.size,
            mtime_ns=item.mtime_ns,
            rejection=rejection,
        )
        return True
    return False


_A_MOMENT = frozenset({Reason.UNREADABLE, Reason.TIMED_OUT})


def _collect_probe(
    ingested: Ingested,
    *,
    taken_in: list[str],
    to_probe: list[str],
    to_check: list[str],
    known: list[str],
) -> None:
    if ingested.asset_is_new:
        to_probe.append(ingested.asset.id)
        taken_in.append(ingested.asset.id)
    elif ingested.asset.probed_at is None:
        to_check.append(ingested.asset.id)
    else:
        known.append(ingested.asset.id)


async def _take_in_archive(
    context: JobContext,
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    settings: Settings,
    service: LibraryService,
    taken_in: list[str],
    known: list[str],
    archive_settled: ArchiveSettled | None,
    beat: Heartbeat,
) -> set[str]:
    members = await _archive_members(item, rel_path=rel_path, root_id=root_id, service=service)
    if members is None:
        return set()
    if not members:
        await _taken_whole(service, item, root_id=root_id, rel_path=rel_path, pictures=0)
        return set()

    folder_id = await _folder_for(context, root_id, rel_path)
    scratch = await _scratch_of_its_own(settings)
    claimed: set[str] = set()
    inside: list[str] = []
    left_out = 0
    refused: Counter[str] = Counter()
    removed = await service.removed_inside(root_id=root_id, archive_rel_path=rel_path)
    opened = OpenArchive(item.path)
    try:
        for member in members:
            await beat()
            member_rel = _member_rel_path(rel_path, member.path)
            claimed.add(member_rel)
            if removed.get(member_rel) == member.size_bytes:
                left_out += 1
                continue
            asset_id = await _take_in_member(
                context,
                archive=item.path,
                member=member.path,
                member_rel=member_rel,
                archive_rel_path=rel_path,
                root_id=root_id,
                folder_id=folder_id,
                size_bytes=member.size_bytes,
                mtime_ns=item.mtime_ns,
                settings=settings,
                scratch=scratch / Path(member.path).name,
                taken_in=taken_in,
                known=known,
                opened=opened,
                refused=refused,
            )
            if asset_id is not None:
                inside.append(asset_id)
    finally:
        await asyncio.to_thread(opened.close)
        await asyncio.to_thread(shutil.rmtree, system_tree(scratch), True)
    await _offer_the_set(archive_settled, root_id=root_id, rel_path=rel_path, inside=inside)
    if _every_picture_settled(root_id, inside, refused, owed=len(members) - left_out):
        await _taken_whole(service, item, root_id=root_id, rel_path=rel_path, pictures=len(inside))
    return claimed


def _every_picture_settled(
    root_id: str, inside: list[str], refused: Counter[str], *, owed: int
) -> bool:
    passed_over = sum(refused.values())
    log.info(
        "library.archive_indexed",
        root_id=root_id,
        pictures=len(inside),
        considered=owed,
        passed_over=passed_over,
        refused=dict(refused),
    )
    return len(inside) == owed - passed_over


async def _scratch_of_its_own(settings: Settings) -> Path:
    incoming = settings.cache_dir / "incoming"
    try:
        await asyncio.to_thread(os.makedirs, system_path(incoming), exist_ok=True)
        return await asyncio.to_thread(scratch_folder, incoming, "archive-")
    except OSError as error:
        _unless_the_cache_is_full(error, IN_AN_ARCHIVE)
        raise


async def _taken_whole(
    service: LibraryService, item: Walked, *, root_id: str, rel_path: str, pictures: int
) -> None:
    await service.remember_taken_whole(
        root_id=root_id,
        rel_path=rel_path,
        size_bytes=item.size,
        mtime_ns=item.mtime_ns,
        pictures=pictures,
    )


async def _kept_inside(
    context: _Rows,
    item: Walked,
    *,
    root_id: str,
    rel_path: str,
    whole: Mapping[str, TakenWhole],
) -> list[ArchivePlace] | None:
    taken = whole.get(rel_path)
    if taken is None or (taken.size_bytes, taken.mtime_ns) != (item.size, item.mtime_ns):
        return None
    places = await context.content.known_in_archive(root_id, rel_path)
    mtime = item.mtime_ns // NANOSECONDS_PER_SECOND
    present = [one for one in places if one.status == LocationStatus.PRESENT.value]
    if len(present) != taken.pictures:
        return None
    if any(one.mtime != mtime or not one.probed or one.transient for one in present):
        return None
    return present


async def _claim_from_rows(
    context: JobContext,
    *,
    rel_path: str,
    root_id: str,
    archive_settled: ArchiveSettled | None,
) -> set[str]:
    kept = [
        one
        for one in await context.content.known_in_archive(root_id, rel_path)
        if one.status == LocationStatus.PRESENT.value
    ]
    await _offer_the_set(
        archive_settled,
        root_id=root_id,
        rel_path=rel_path,
        inside=[one.asset_id for one in kept],
    )
    return {one.rel_path for one in kept}


async def _offer_the_set(
    archive_settled: ArchiveSettled | None, *, root_id: str, rel_path: str, inside: list[str]
) -> None:
    if archive_settled is not None and inside:
        try:
            await archive_settled(root_id, rel_path, Path(rel_path).stem, inside)
        except Exception as refused:
            log.warning(
                "library.archive_settle_failed",
                root_id=root_id,
                error_kind=type(refused).__name__,
                error=str(refused),
            )


async def _archive_members(
    item: Walked, *, rel_path: str, root_id: str, service: LibraryService
) -> list[Member] | None:
    if await service.was_already_refused(
        root_id=root_id, rel_path=rel_path, size_bytes=item.size, mtime_ns=item.mtime_ns
    ):
        return None

    try:
        members = await lanes.read(
            item.path, partial(inspect_archive, item.path, wanted=_STILL_EXTENSIONS)
        )
    except ArchiveRefused as refused:
        await _unless_its_folder_went(item)
        await service.remember_rejection(
            root_id=root_id,
            rel_path=rel_path,
            size_bytes=item.size,
            mtime_ns=item.mtime_ns,
            rejection=IngressRejected(Reason.UNREADABLE, detected=str(refused)),
        )
        log.info("library.archive_refused", root_id=root_id, reason=str(refused))
        return None

    await service.forget_rejection(root_id=root_id, rel_path=rel_path)
    return members


def _member_rel_path(archive_rel_path: str, member: str) -> str:
    return f"{archive_rel_path}/{member}"


async def _take_in_member(
    context: JobContext,
    *,
    archive: Path,
    member: str,
    member_rel: str,
    archive_rel_path: str,
    root_id: str,
    folder_id: str | None,
    size_bytes: int,
    mtime_ns: int,
    settings: Settings,
    scratch: Path,
    taken_in: list[str],
    known: list[str],
    opened: OpenArchive | None = None,
    refused: Counter[str] | None = None,
) -> str | None:
    from sift.slices.library_roots.turn_apart import turn_apart

    unchanged = await _unchanged_since_last_scan(
        context,
        root_id=root_id,
        rel_path=member_rel,
        item=Walked(rel_path=member_rel, path=archive, size=size_bytes, mtime_ns=mtime_ns),
    )
    if unchanged:
        await _probe_if_it_never_was(context, root_id=root_id, rel_path=member_rel)
        location = await context.content.location_at(root_id, member_rel)
        return None if location is None else location.asset_id

    try:
        if not await _extracted(
            archive,
            member,
            scratch,
            settings=settings,
            opened=opened,
            root_id=root_id,
            size_bytes=size_bytes,
        ):
            return None

        checked = await _member_through_the_gate(
            scratch, settings=settings, root_id=root_id, refused=refused
        )
        if checked is None:
            return None

        try:
            ingested = await context.content.ingest(
                checked,
                root_id=root_id,
                rel_path=member_rel,
                folder_id=folder_id,
                archive_rel_path=archive_rel_path,
                member_path=member,
                mtime=mtime_ns // NANOSECONDS_PER_SECOND,
                turn_apart=await turn_apart(checked),
            )
        except FileStillChanging:  # pragma: no cover
            return None
        if _passes_will_read(ingested) and lanes.storage_for(archive).remote:
            await context.content.keep_local_copy(ingested.asset.id, scratch, from_archive=True)
    finally:
        await asyncio.to_thread(drop_scratch, scratch)
    return await _member_taken_in(context, ingested, taken_in, known)


async def _member_through_the_gate(
    scratch: Path, *, settings: Settings, root_id: str, refused: Counter[str] | None
) -> IngressResult | None:
    try:
        checked = await asyncio.to_thread(
            partial(verify_ingress, origin=Origin.SCAN, settings=settings, tallied=True), scratch
        )
        await verify_format(checked, settings=settings, tallied=True)
        return checked
    except IngressRejected as rejection:
        if refused is None or rejection.reason in _A_MOMENT:
            log.info("library.archive_member_rejected", root_id=root_id)
        else:
            refused[str(rejection.reason)] += 1
        return None


async def _member_taken_in(
    context: JobContext, ingested: Ingested, taken_in: list[str], known: list[str]
) -> str:
    if ingested.asset_is_new:
        await context.enqueue_child(
            PROBE,
            _probe_payload(context, ingested.asset.id, new=True),
            priority=context.hands_out_at,
        )
        taken_in.append(ingested.asset.id)
    elif ingested.asset.probed_at is None:
        await _probe_unless_already_coming(context, ingested.asset.id)
    else:
        known.append(ingested.asset.id)
    return ingested.asset.id


async def _extracted(
    archive: Path,
    member: str,
    scratch: Path,
    *,
    settings: Settings,
    opened: OpenArchive | None,
    root_id: str,
    size_bytes: int,
) -> bool:
    try:
        with timing_hook("library.take_in.member", file_size=size_bytes):
            written = await lanes.read_moving(
                archive,
                lambda moved: extract_member(
                    archive,
                    member,
                    scratch,
                    cache_dir=settings.cache_dir,
                    opened=opened,
                    moved=moved,
                ),
            )
        lanes.note_read(archive, written)
    except ArchiveRefused as refused:
        _unless_the_cache_is_full(refused, IN_AN_ARCHIVE)
        log.info("library.archive_member_refused", root_id=root_id, reason=str(refused))
        return False
    return True


async def _unchanged_since_last_scan(
    context: JobContext, *, root_id: str, rel_path: str, item: Walked
) -> bool:
    return (
        await _recorded_state(context, root_id=root_id, rel_path=rel_path, item=item)
        is Verdict.UNCHANGED
    )


async def _recorded_state(
    context: _Rows, *, root_id: str, rel_path: str, item: Walked
) -> Verdict | None:
    location = await context.content.location_at(root_id, rel_path)
    if location is None:
        return None
    return _state_of(location.size_bytes, location.mtime, location.status.value, item)


def _state_of(
    size_bytes: int | None, mtime: int | None, status: str, item: Walked
) -> Verdict | None:
    if size_bytes != item.size or mtime is None:
        return None
    if mtime != item.mtime_ns // NANOSECONDS_PER_SECOND:
        return None
    if status == LocationStatus.PRESENT.value:
        return Verdict.UNCHANGED
    return Verdict.RETURNED


def left_alone(
    item: Walked,
    *,
    rel_path: str,
    refused: Mapping[str, tuple[int, int]],
    known: Mapping[str, KnownPlace],
) -> bool:
    if is_archive(item.path) or refused.get(rel_path) == (item.size, item.mtime_ns):
        return False
    place = known.get(rel_path)
    if place is None or not place.probed or place.transient:
        return False
    return _state_of(place.size_bytes, place.mtime, place.status, item) is Verdict.UNCHANGED
