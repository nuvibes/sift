# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a file a walk found into the library: the decision, the read, an archive, the probe.

**On a share, a file's bytes cross the network once.** The take-in copies a picture, or a video
small enough that the passes after it read it whole (`LOCAL_COPY_VIDEOS_UP_TO`), into the cache in
one sequential read in its storage's lane; the gate, the identity and every pass after it read that
copy (`ContentStore.keep_local_copy`, `media_sources.resolve`). A picture out of an archive on a
share is kept where the passes look for it, rather than pulled out again by each. Every read of a
share here takes a place in its lane: the gate's, the archive's index and its members.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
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
    verify_ingress,
)
from sift.kernel.jobs import (
    JobCanceled,
    JobContext,
)
from sift.kernel.jobs.retrying import WaitingForSpace, is_disk_full
from sift.kernel.log import get_logger, timing_hook
from sift.slices.library_roots.moved_files import placed_by_its_move
from sift.slices.library_roots.service import LibraryService, TakenWhole
from sift.slices.library_roots.sweeping import _folder_for
from sift.slices.library_roots.walking import _STILL_EXTENSIONS, NO_MOVES, Walked, _root_answer

if TYPE_CHECKING:
    from sift.slices.library_roots.jobs import ArchiveSettled
    from sift.slices.library_roots.walking import FolderMoves, _Rows

log = get_logger(__name__)


#: What `probe` is enqueued as: a slice does not import another slice; the fan-out test holds it.
PROBE = "probe"
#: A probe's payload field for a file this scan brought into the library.
NEW_FILE = "new"


#: No archive remembered whole: every one is opened.
NONE_WHOLE: Mapping[str, TakenWhole] = MappingProxyType({})


#: For turning the walk's nanosecond mtime into the whole seconds a location row stores.
NANOSECONDS_PER_SECOND = 1_000_000_000


#: How long a file has to have sat at zero bytes before it is an empty file rather than one about to
#: be written: an hour leaves any writer room to start, and a byte written later brings it back.
EMPTY_SETTLED_SECONDS = 3_600


#: The largest video the take-in copies whole from a share for the passes after it: a short clip's
#: passes read it whole several times over (4.8 to 5.6 times its size, measured), a long film's
#: seek into it and read a small part. Pictures are always copied: every pass reads one whole.
LOCAL_COPY_VIDEOS_UP_TO = 64 * 1024**2


#: How often a scan's loops write their heartbeat. A cancel is heard sooner: the worker pool's own
#: beat wakes on it and leaves it in `stopping()`.
BEAT_SECONDS = 2.0


class Heartbeat:
    """A scan's heartbeat by the clock, not by the file: each beat is a turn of the one writer."""

    def __init__(self, context: JobContext) -> None:
        self._context = context
        self._written = float("-inf")

    async def __call__(self) -> bool:
        """Stop if the job was cancelled or handed back; whether this call wrote a beat."""
        if self._context.called_off():
            raise JobCanceled(f"job {self._context.job.id} is no longer this worker's")
        now = time.monotonic()
        if now - self._written < BEAT_SECONDS:
            return False
        self._written = now
        await self._context.raise_if_canceled()
        return True


def _empty_and_settled(rejection: IngressRejected, item: Walked) -> bool:
    """Whether an empty file has been empty longer than `EMPTY_SETTLED_SECONDS`, not a moment."""
    if rejection.reason is not Reason.EMPTY:
        return False
    return time.time_ns() - item.mtime_ns >= EMPTY_SETTLED_SECONDS * 1_000_000_000


class UnansweredFolder(Exception):
    """A file could not be opened and the folder holding it no longer answers."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory.name)
        self.directory = directory


async def _unless_its_folder_went(item: Walked) -> None:
    if await lanes.read(item.path, lambda: _root_answer(item.path.parent)) is not None:
        raise UnansweredFolder(item.path.parent)


class Verdict(StrEnum):
    """What a pass will do with one file the walk found, decided from the rows before any read."""

    ARCHIVE = "archive"
    #: An archive as it was when every picture in it was last taken in, each picture still there,
    #: read and settled: its pictures are claimed from the rows and it is not opened.
    ARCHIVE_UNCHANGED = "archive_unchanged"
    REFUSED = "refused"
    UNCHANGED = "unchanged"
    #: A copy marked missing whose bytes are back, the size and age they were: marked present.
    RETURNED = "returned"
    #: One end of a move between disks in progress: neither a new file nor a missing one.
    MOVING = "moving"
    READ = "read"

    @property
    def reads(self) -> bool:
        """Whether the file is opened at all. An archive is: its members are read out of it."""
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
    """Which of the things a take-in will do, from the rows alone, so a scan can count what it is
    about to read. `moves` is for a plan: the file is looked up where the rows record it now.
    `whole` is `archives_taken_whole` of the root, read once by the caller."""
    recorded_at = moves.before(rel_path)
    # Asked first: once the move ends, the rows answer for the path it left the file at.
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
    decided: Verdict,
    to_probe: list[str],
    to_check: list[str],
    folders: dict[str, str],
    refused: dict[str, tuple[int, int]],
    whole: dict[str, TakenWhole] | None = None,
) -> set[str]:
    """One file: the gate, the digest, the rows, and `probe`.

    `folders`, `refused` and `whole` are the pass's memory across its files; `to_probe` and
    `to_check` where it collects the probes to hand out once every read is done. `rel_path` is
    relative to the ROOT, `item.rel_path` to wherever the walk started. Returns the location paths
    this claimed, which the sweep is judged against: one per file, one per picture of an archive.
    """
    verdict = decided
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
                archive_settled=archive_settled,
                beat=beat,
            )
    if verdict is not Verdict.READ:
        await _left_as_recorded(context, verdict, root_id=root_id, rel_path=rel_path)
        return {rel_path}
    folder_id = await _folder_for(context, root_id, rel_path, folders)
    if await placed_by_its_move(
        context, item, rel_path=rel_path, root_id=root_id, folder_id=folder_id, service=service
    ):
        await _forget_refusal(service, refused, root_id=root_id, rel_path=rel_path)
        return {rel_path}
    async with _read_once(context, item, settings=settings) as copy:
        if copy is _NOT_READ:
            log.info("library.file_not_readable_now", root_id=root_id, reason="copy")
            return {rel_path}
        checked = await _through_the_gate(
            item, rel_path=rel_path, root_id=root_id, settings=settings, service=service, copy=copy
        )
        if checked is None or await _removed_before(
            context, item, checked, rel_path=rel_path, root_id=root_id, service=service
        ):
            return {rel_path}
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
            return {rel_path}
        if copy is not None and _passes_will_read(ingested):
            await context.content.keep_local_copy(ingested.asset.id, copy)
    await _forget_refusal(service, refused, root_id=root_id, rel_path=rel_path)
    _collect_probe(ingested, taken_in=taken_in, to_probe=to_probe, to_check=to_check)
    return {rel_path}


async def _no_longer_whole(
    service: LibraryService, whole: dict[str, TakenWhole] | None, *, root_id: str, rel_path: str
) -> None:
    """An archive remembered whole and opened anyway: until its take-in is whole again, a pass cut
    short must not leave the archive walked past."""
    if whole is not None and whole.pop(rel_path, None) is not None:
        await service.forget_taken_whole(root_id=root_id, rel_path=rel_path)


async def _forget_refusal(
    service: LibraryService,
    refused: dict[str, tuple[int, int]],
    *,
    root_id: str,
    rel_path: str,
) -> None:
    """The file here came in, so a refusal kept against its path describes bytes that are gone,
    and could keep a later file out. Only where one exists: deleting no row is a write."""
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
    """The rows of one file that passed the gate, or None while it cannot be read whole."""
    try:
        return await context.content.ingest(
            checked,
            root_id=root_id,
            rel_path=rel_path,
            folder_id=folder_id,
            # The walk's for a copy: its own stamp would read "changed" on every later pass.
            mtime=item.mtime_ns // NANOSECONDS_PER_SECOND if copied else None,
            turn_apart=await _turn_apart(checked),
        )
    except FileStillChanging:
        # Somebody is writing to it right now: not a refusal, so the next pass or the watcher
        # comes back to it.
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
    """Whether somebody removed these bytes from Sift: still claimed, so nothing is swept, and
    left out. The identity is read only where a removed file had this size."""
    return await service.still_removed(
        root_id=root_id,
        rel_path=rel_path,
        size_bytes=item.size,
        mtime_ns=item.mtime_ns,
        identity=partial(identity_file, checked),
        held=context.content.resolve_by_identity,
    )


#: The archives a take-in holds right now, each with the take-ins holding or waiting on it.
_IN_HAND: dict[tuple[str, str], tuple[asyncio.Lock, int]] = {}


@asynccontextmanager
async def _archive_in_hand(root_id: str, rel_path: str) -> AsyncIterator[None]:
    """One take-in of an archive at a time, however many scans meet it.

    A file needs no such claim: its identity is one write, and a second scan reading it at the
    same moment finds the row the first made. An archive is many writes and then a grouping, so
    two scans side by side (the watcher's and a pressed Scan) would each pull every picture out
    and each make the set. The second waits instead, then finds every picture unchanged and opens
    nothing. Keyed on the library and the path, as the set it makes is.
    """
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
    """A file the rows already answer for: refused before, unchanged, back where it was, or one
    end of a move that will answer for itself."""
    if verdict in (Verdict.REFUSED, Verdict.MOVING):
        # Refused before, and unchanged since: not said again. Still CLAIMED, so the sweep does not
        # decide the file has gone because this pass declined to look at it again.
        return
    if verdict is Verdict.RETURNED:
        # The bytes are back where a row already describes them, the size and age it recorded.
        # Marked present and not read: a drive plugged back in is not thousands of new files.
        location = await context.content.location_at(root_id, rel_path)
        # Read as missing a moment ago; only a writer racing this pass could make this false.
        if (
            location is not None
            and await context.content.mark_present(  # pragma: no branch (a race)
                location.id
            )
        ):
            log.info("library.file_returned", root_id=root_id)
    await _probe_if_it_never_was(context, root_id=root_id, rel_path=rel_path)


#: What `_read_once` answers for a file it could not copy, compared by identity: left for the next
#: pass, as a gate's unreadable file is.
_NOT_READ = Path("not-read")


def _worth_a_local_copy(context: JobContext, item: Walked) -> bool:
    """Whether the take-in copies this file whole from a share for the passes after it."""
    if not lanes.storage_for(item.path).remote:
        return False
    if item.path.suffix.lower() in _STILL_EXTENSIONS:
        return True
    # A scan that builds nothing reads a video's identity and its probe's few hundred kilobytes.
    return not context.payload.get("scan_only") and item.size <= LOCAL_COPY_VIDEOS_UP_TO


@asynccontextmanager
async def _read_once(
    context: JobContext, item: Walked, *, settings: Settings
) -> AsyncIterator[Path | None]:
    """The file copied whole into the cache in one read in its storage's lane, for the gate, the
    identity and the passes to read; None for a file read where it lies (`_worth_a_local_copy`),
    `_NOT_READ` for one that would not copy. The scratch folder goes on the way out."""
    if not _worth_a_local_copy(context, item):
        yield None
        return
    incoming = settings.cache_dir / "incoming"
    try:
        await asyncio.to_thread(incoming.mkdir, parents=True, exist_ok=True)
        scratch = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="copy-", dir=incoming))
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
        await asyncio.to_thread(shutil.rmtree, scratch, True)


def _unless_the_cache_is_full(error: Exception, what: str = "a file on a network share") -> None:
    # A full cache is a wait for room, never a file skipped for this pass without a word.
    if is_disk_full(error):
        raise WaitingForSpace(
            f"Waiting for space, because the disk Sift keeps its cache on is full and {what} "
            "couldn't be copied there to be read. Free some space and the task continues."
        ) from error


#: What a full cache kept from being copied in, in the words of the wait.
IN_AN_ARCHIVE = "a picture inside an archive"


async def _turn_apart(checked: IngressResult) -> bool | None:
    """Whether a browser and ffmpeg turn this JPEG photograph apart, read here from the head of
    the copy the take-in holds so no pass reads it again; None for any other file."""
    # Here, not at the top: nothing at start needs it.
    from sift.kernel import jpeg_turn

    if not jpeg_turn.looked_at(checked.media.mime, str(checked.media.kind)):
        return None
    head = await lanes.read(checked.path, partial(_head_of, checked.path, jpeg_turn.HEAD_BYTES))
    return jpeg_turn.drawn_apart_in(head)


def _head_of(path: Path, size: int) -> bytes:
    with path.open("rb") as source:
        return source.read(size)


def _passes_will_read(ingested: Ingested) -> bool:
    """Whether anything after the take-in will read this file: a new one, or one never probed."""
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
    """The file as the ingress gate passed it, or None where it was turned away. `copy` is the
    local copy read in its place; otherwise the read is a place in the file's storage lane."""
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
        # A refusal is remembered against the BYTES at a path. A file that could not be opened
        # just now, or was empty a moment after it was made, is a fact about a moment, and is
        # looked at again next time; one that has stayed empty is not (`_empty_and_settled`).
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


#: The refusals of a picture inside an archive that say nothing about its bytes: the scratch file
#: could not be read, or the decoder did not answer. An empty member stays empty.
_A_MOMENT = frozenset({Reason.UNREADABLE, Reason.TIMED_OUT})


def _collect_probe(
    ingested: Ingested, *, taken_in: list[str], to_probe: list[str], to_check: list[str]
) -> None:
    """`probe` and nothing else: it starts the thumbnail, the preview and the sprite itself. An
    asset whose probe was lost is asked of the queue (`_probe_unless_already_coming`)."""
    if ingested.asset_is_new:
        to_probe.append(ingested.asset.id)
        # Collected rather than indexed here: telling the search index per file is a write and an
        # orphan sweep per file. The caller says it once for the whole walk.
        taken_in.append(ingested.asset.id)
    elif ingested.asset.probed_at is None:
        to_check.append(ingested.asset.id)


async def _take_in_archive(
    context: JobContext,
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    settings: Settings,
    service: LibraryService,
    taken_in: list[str],
    archive_settled: ArchiveSettled | None,
    beat: Heartbeat,
) -> set[str]:
    """A ZIP of pictures: every picture inside it, indexed where it lies.

    **The archive never becomes an asset**: what appears on the Browse wall is the pictures, and a
    photo set holding them. **Nothing is unpacked**: each picture is written to a scratch file, put
    through the ordinary gate, hashed, recorded, and DELETED again; the full-size picture is pulled
    out into the cache the first time somebody looks at it (`ContentStore._materialised`).

    The scratch file is removed in a `finally`: otherwise a refused picture or a cancelled scan
    leaves partial bytes in the cache, which is served. Every picture carries the ARCHIVE's mtime, so
    an unchanged archive is answered from its index without anything being decompressed.
    """
    members = await _archive_members(item, rel_path=rel_path, root_id=root_id, service=service)
    if members is None:
        return set()
    if not members:
        await _taken_whole(service, item, root_id=root_id, rel_path=rel_path, pictures=0)
        return set()

    # The folder the ARCHIVE sits in, resolved once: a member's parent would make a folder row
    # named after the `.zip`, a directory that is not on disk.
    folder_id = await _folder_for(context, root_id, rel_path)
    scratch = await _scratch_of_its_own(settings)
    claimed: set[str] = set()
    inside: list[str] = []
    left_out = 0
    refused: Counter[str] = Counter()
    # Removed from Sift by somebody. The archive is not Sift's to change, so without this the next
    # scan brings the picture back under a new id.
    removed = await service.removed_inside(root_id=root_id, archive_rel_path=rel_path)
    # Opened once for every picture: on a share each opening reads the archive's index again.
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
                opened=opened,
                refused=refused,
            )
            if asset_id is not None:
                inside.append(asset_id)
    finally:
        await asyncio.to_thread(opened.close)
        await asyncio.to_thread(shutil.rmtree, scratch, True)
    await _offer_the_set(archive_settled, root_id=root_id, rel_path=rel_path, inside=inside)
    if _every_picture_settled(root_id, inside, refused, owed=len(members) - left_out):
        await _taken_whole(service, item, root_id=root_id, rel_path=rel_path, pictures=len(inside))
    return claimed


def _every_picture_settled(
    root_id: str, inside: list[str], refused: Counter[str], *, owed: int
) -> bool:
    """Whether the archive may be remembered as taken in whole: every picture owed came through
    or was refused for what it is. One that would not come out, or that met a moment at the gate
    (a share that dropped, a full cache), is asked again next pass. One per recorded picture, as
    `_kept_inside` counts."""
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
    """A directory for one take-in, unique by construction and removed once its members are
    through (each member's own file goes as it is taken in)."""
    incoming = settings.cache_dir / "incoming"
    try:
        await asyncio.to_thread(incoming.mkdir, parents=True, exist_ok=True)
        return Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="archive-", dir=incoming))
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
    """The pictures a pass claims from the rows without opening this archive, or None where it
    must be opened: never taken in whole, changed since, or a picture of it missing, never read,
    or kept from a feature by a moment. One read of the rows, and only for a remembered archive."""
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
    """An archive decided unchanged: its pictures claimed as the rows record them, and offered
    to the grouping as a take-in would, so a set switched on since is made. Nothing is opened.
    Every present one is claimed, whatever a moment since the decision did to it: the archive
    holding it is unchanged, and the next pass decides it again."""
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
    """The archive's pictures offered to the grouping as one set, once every picture is in."""
    if archive_settled is not None and inside:
        # After every picture, never per picture: a set is the archive. A listener that refuses must
        # not take the scan down with it: the scan would be re-run for a grouping, a convenience.
        try:
            await archive_settled(root_id, rel_path, Path(rel_path).stem, inside)
        except Exception as refused:  # a grouping is a convenience; a scan is not
            log.warning(
                "library.archive_settle_failed",
                root_id=root_id,
                error_kind=type(refused).__name__,
                error=str(refused),
            )


async def _archive_members(
    item: Walked, *, rel_path: str, root_id: str, service: LibraryService
) -> list[Member] | None:
    """The pictures an archive lists, or None where it was refused before or is refused now."""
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
        # Remembered the same way a rejected file is, against the ARCHIVE's own path, so a bomb or a
        # password-protected file is opened once rather than on every pass for ever.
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
    """Where a picture inside an archive is recorded: the archive's path, then its name inside."""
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
    opened: OpenArchive | None = None,
    refused: Counter[str] | None = None,
) -> str | None:
    """One picture out of an archive. Its asset id, unchanged ones too, or None if refused.

    The gate is the ordinary one, which is why the member is written to a real file first. On a
    share that file is kept for the passes after it, where they look for it (`keep_local_copy`).
    A member the gate refuses for what it is, not for a moment, is counted into `refused` by its
    reason: its bytes cannot change while the archive does not.
    """
    unchanged = await _unchanged_since_last_scan(
        context,
        root_id=root_id,
        rel_path=member_rel,
        item=Walked(rel_path=member_rel, path=archive, size=size_bytes, mtime_ns=mtime_ns),
    )
    if unchanged:
        await _probe_if_it_never_was(context, root_id=root_id, rel_path=member_rel)
        # Still offered to the grouping, so a set switched on since the last pass is made now.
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
                # The ARCHIVE's: a scratch copy's own timestamp would answer "changed" against the
                # archive on every later pass.
                mtime=mtime_ns // NANOSECONDS_PER_SECOND,
                turn_apart=await _turn_apart(checked),
            )
        except FileStillChanging:  # pragma: no cover (the scratch file is written and closed here)
            return None
        if _passes_will_read(ingested) and lanes.storage_for(archive).remote:
            await context.content.keep_local_copy(ingested.asset.id, scratch, from_archive=True)
    finally:
        # The whole point of indexing in place: the bytes do not stay. Removed whichever way this
        # went, including the cancelled path, or the cache fills with a second copy of the library.
        await asyncio.to_thread(scratch.unlink, True)
    return await _member_taken_in(context, ingested, taken_in)


async def _member_through_the_gate(
    scratch: Path, *, settings: Settings, root_id: str, refused: Counter[str] | None
) -> IngressResult | None:
    """A member's scratch file as the gate passed it, or None where it was turned away."""
    try:
        return await asyncio.to_thread(
            partial(verify_ingress, origin=Origin.SCAN, settings=settings, tallied=True), scratch
        )
    except IngressRejected as rejection:
        # Not remembered by itself: a member borrows the archive's size and mtime, so one bad
        # picture would file a refusal every other picture in that archive matches.
        if refused is None or rejection.reason in _A_MOMENT:
            log.info("library.archive_member_rejected", root_id=root_id)
        else:
            refused[str(rejection.reason)] += 1
        return None


async def _member_taken_in(context: JobContext, ingested: Ingested, taken_in: list[str]) -> str:
    """A member's probe asked for where it is new or was never probed; its asset id."""
    if ingested.asset_is_new:
        await context.enqueue_child(
            PROBE,
            _probe_payload(context, ingested.asset.id, new=True),
            priority=context.hands_out_at,
        )
        taken_in.append(ingested.asset.id)
    elif ingested.asset.probed_at is None:
        await _probe_unless_already_coming(context, ingested.asset.id)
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
    """One member written to `scratch`, or False where the archive refused it."""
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
    """Whether this exact file is already indexed, unchanged, and needs nothing doing to it.

    The saving is the whole cost of a rescan; the caller has already recorded this path as seen, so
    the sweep will not mark it missing.

    **Size and mtime, not a digest**, the same test `was_already_refused` makes: a digest would mean
    reading the file. A file rewritten to the same length inside the same second reads as
    unchanged, and that is not a security boundary: the derivative jobs put the file through the
    gate again themselves before they touch it.
    """
    return (
        await _recorded_state(context, root_id=root_id, rel_path=rel_path, item=item)
        is Verdict.UNCHANGED
    )


async def _recorded_state(
    context: _Rows, *, root_id: str, rel_path: str, item: Walked
) -> Verdict | None:
    """What the rows already say about the file at this path, or None for one they do not know.

    UNCHANGED for a present copy of the same size and age, which the pass leaves alone. RETURNED
    for a copy marked missing whose bytes are back with the same size and age (a drive plugged
    in again, a share that came back), which the pass marks present and leaves alone in the same
    way. A file that came back CHANGED is None like any new file: it is read, and the digest says
    whether it is the content the row named.
    """
    location = await context.content.location_at(root_id, rel_path)
    if location is None:
        return None
    return _state_of(location.size_bytes, location.mtime, location.status.value, item)


def _state_of(
    size_bytes: int | None, mtime: int | None, status: str, item: Walked
) -> Verdict | None:
    """`_recorded_state`'s answer from a location's size, age and status."""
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
    """Whether `_decide` would answer UNCHANGED from the rows and the take-in then do nothing (read
    once, no transient verdict), decided from the folder's known places with no read of its own.
    False is "ask the rows": a file the map does not hold is decided one read at a time."""
    if is_archive(item.path) or refused.get(rel_path) == (item.size, item.mtime_ns):
        return False
    place = known.get(rel_path)
    if place is None or not place.probed or place.transient:
        return False
    return _state_of(place.size_bytes, place.mtime, place.status, item) is Verdict.UNCHANGED


async def _probe_if_it_never_was(context: JobContext, *, root_id: str, rel_path: str) -> None:
    """The recovery for a file the shortcut above would otherwise leave stranded forever.

    Skipping an unchanged file decides on the LOCATION, not on whether the asset was ever read: an
    asset whose probe was lost would be skipped by every later pass. One indexed row by id.
    """
    location = await context.content.location_at(root_id, rel_path)
    if location is None:
        return
    # Seen present and unchanged: whatever a moment kept a feature from doing is not true now.
    # Read first: almost no file has one, and the delete is a turn of the writer.
    if any(one.transient for one in await context.content.verdicts_of(location.asset_id)):
        await context.content.forget_transient_verdicts(location.asset_id)
    asset = await context.content.get(location.asset_id)
    if asset is None or asset.probed_at is not None:
        return
    await _probe_unless_already_coming(context, asset.id)


def _probe_payload(context: JobContext, asset_id: str, *, new: bool = False) -> dict[str, object]:
    """What to ask `probe` for, carrying whether this scan wants anything BUILT from the file.

    Everything after the reading (the pictures, the faces, the descriptions) is handed out by
    `probe`, which is right for a file ARRIVING and wrong for somebody who pressed Scan: they asked
    for one stage. `scan_only`, set by that button and nothing else, says so. One function, because
    the flag has to reach every probe a scan hands out. `new`: the file came into the library
    with this scan, and is counted new where its probe counts it.
    """
    payload: dict[str, object] = {"asset_id": asset_id}
    if context.payload.get("scan_only"):
        payload["scan_only"] = True
    if new:
        payload[NEW_FILE] = True
    return payload


async def _probe_unless_already_coming(context: JobContext, asset_id: str) -> None:
    """Queue a probe for an asset that has none recorded, unless one is already on its way.

    The check is against the queue, because "is it being read right now" is answered only by the
    work: a running probe is about to write down exactly what is missing. `dedupe` as well: the
    check covers the running case the collapse will not, and the collapse covers two scans racing
    between the check and the enqueue.
    """
    # EVERY SHAPE, because `is_live` matches the payload exactly and a scan-only probe, or one of
    # a new file, carries a field an ordinary one does not: one question (is anything already
    # reading this file?), so a new field would have to be added here.
    for shape in (
        {"asset_id": asset_id, **scan_only, **new}
        for scan_only in ({}, {"scan_only": True})
        for new in ({}, {NEW_FILE: True})
    ):
        if await context.queue.is_live(PROBE, shape):
            return
    await context.enqueue_child(
        PROBE, _probe_payload(context, asset_id), dedupe=True, priority=context.hands_out_at
    )
