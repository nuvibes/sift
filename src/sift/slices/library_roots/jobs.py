# SPDX-License-Identifier: AGPL-3.0-or-later
"""Walking a library, and watching one.
`scan` reads and hashes without touching a file, refuses without moving one, and enqueues only
`probe`. It is resumable: identity is the content, so a second walk adds nothing."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.access.job_lines import MOST_KEPT, Kept, Run, kept, plain
from sift.kernel.config import Settings
from sift.kernel.content import (
    ROOT_REL_PATH,
    ContentStore,
    FolderRow,
    check_rel_path,
)
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    DEFAULT_PRIORITY,
    WAITED_ON_PRIORITY,
    Ended,
    Ending,
    JobContext,
    JobQueue,
    JobState,
    JobSwitchedOff,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.quiet_hours import AT_NOW
from sift.kernel.jobs.registry import hands_out_walks, keep_a_worker_for
from sift.kernel.jobs.tuning import CATCH_UP_PRIORITY
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.seams import ReindexSeam, SettingsSeam
from sift.kernel.sizes import size_said
from sift.slices.library_roots import quarantine
from sift.slices.library_roots.asking_for_probes import Unfinished
from sift.slices.library_roots.canceling import (
    owed_after_a_cancel,
    owed_by_an_earlier_claim,
)
from sift.slices.library_roots.catch_up import (
    _differences,
    _folders_that_moved,
    how_far_apart,
)
from sift.slices.library_roots.scan_pass import _ScanPass
from sift.slices.library_roots.scan_plan import count_to_read
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.sweeping import (
    _record_what_was_seen,
    _recorded_in,
    _refusals_by_folder,
)
from sift.slices.library_roots.walking import (
    FOLDER_GONE,
    ROOT_GONE,
    FolderIsGone,
    FolderStoppedAnswering,
    RootIsGone,
    RootUnreachable,
    _root_answer,
    _walk_confined,
    look_at,
)
from sift.slices.library_roots.walking import (
    WORTH_OPENING as WORTH_OPENING,
)
from sift.slices.library_roots.whole_walks import one_at_a_time, walked_by

if TYPE_CHECKING:
    from sift.kernel.content.identity_places import MoveRecord
    from sift.slices.library_roots.walking import Walk

log = get_logger(__name__)


SCAN = "scan"

#: Walking a folder and counting what its scan will read, while the scan waits. See `count_scan`.
SCAN_COUNT = "scan_count"

#: One pass over EVERY library folder, with a scan of each hanging off it. See `scan_everything`.
LIBRARY_SCAN = "library_scan"


#: Catching a library up with what changed while Sift was not running. See `reconcile`.
RECONCILE = "library_reconcile"


def scan_shape(root_id: str, folder: FolderRow | None = None) -> dict[str, object]:
    """What identifies one scan: a root, and the folder inside it, unless that folder IS the root.

    A whole-root walk is ONE job whoever asked: the queue dedupes on the payload exactly, so the
    root's own top folder is dropped and `{root_id}` is the only spelling. The key ORDER is
    load-bearing for the same reason: `root_id`, then `folder_id`, then whatever a caller adds.
    """
    shape: dict[str, object] = {"root_id": root_id}
    if folder is not None and folder.rel_path != ROOT_REL_PATH:
        shape["folder_id"] = folder.id
    return shape


async def queue_scan(
    queue: JobQueue,
    shape: Mapping[str, object],
    *,
    requested_by: str | None,
    priority: int = DEFAULT_PRIORITY,
) -> str:
    """Queue a walk, deduped, with the count that runs ahead of it. Returns the walk's id."""
    scan_id = await queue.enqueue(
        SCAN, shape, dedupe=True, priority=priority, requested_by=requested_by
    )
    await count_ahead(queue, scan_id, shape, at=AT_NOW if requested_by is not None else None)
    return scan_id


async def count_ahead(
    queue: JobQueue, scan_id: str, shape: Mapping[str, object], *, at: str | None
) -> None:
    """Queue the count of a walk, outside the scans' share so no other folder's read holds it."""
    # A named-path scan is a few hundred files at most, and nobody waits on its total.
    if "paths" not in shape:
        await queue.enqueue(
            SCAN_COUNT, {"scan_id": scan_id}, dedupe=True, priority=WAITED_ON_PRIORITY, at=at
        )


async def count_scan(context: JobContext, *, service: LibraryService) -> Ended | None:
    """Walk the folder of a scan still waiting and write how many files it will read onto its row.

    The scan lists the folder again when it runs, so this only ever sets the number sooner."""
    await context.set_units(0)
    scan_id = context.require_str(
        "scan_id", "This task needs to know which scan to count files for."
    )
    waiting = await context.queue.get(scan_id)
    if waiting is None or waiting.state is not JobState.QUEUED:
        log.info("library.count_not_needed", scan_id=scan_id)
        return Ended(Ending.NOTHING_TO_DO)
    root = await context.library.get_root(str(waiting.payload.get("root_id")))
    try:
        under = None if root is None else await _scope(context, root.id, waiting.payload)
    except (FolderIsGone, ValueError):
        under = None
    if root is None or under is None:
        # The scan ends as nothing to do when it runs.
        log.info("library.count_not_needed", scan_id=scan_id)
        return Ended(Ending.NOTHING_TO_DO)
    counted = await count_to_read(context, service, root, under=under)
    if counted is None:
        await context.set_note("The library folder gave no answer, so nothing was counted.")
        return None
    written = await context.queue.set_waiting_units(scan_id, counted.files)
    await context.queue.set_to_read(scan_id, counted.kinds, nbytes=counted.size)
    await context.set_note(
        f"{counted.files:,} file{'' if counted.files == 1 else 's'},"
        f" {size_said(counted.size)} to import."
    )
    log.info(
        "library.scan_counted",
        root_id=root.id,
        to_read=counted.files,
        ahead=True,
        written=written,
        waited_seconds=max(0, int(time.time()) - waiting.created_at),
    )
    return None


#: A recurring job, so a server up for months still ages out refused bytes kept in the clear.
QUARANTINE_PRUNE = "quarantine_prune"


#: Daily: the rule is measured in days.
PRUNE_EVERY_SECONDS = 86_400


#: Told about an archive once every picture in it is taken in, with ids in the archive's order.
#: `(root_id, rel_path, name, asset_ids)`: the path alone does not identify an archive.
ArchiveSettled = Callable[[str, str, str, list[str]], Awaitable[None]]


STOPPED_ANSWERING = (
    "The folder stopped answering partway through the scan, so Sift marked nothing in the folder "
    "missing or unreadable. The scan continues once the folder answers."
)


def _went_quiet(folders: int, ids: Sequence[str] = ()) -> list[Run]:
    """What a scan says of the folders that stopped answering: the one by its name, or how many."""
    said = f"{folders:,} folder{'' if folders == 1 else 's'}"
    return [
        Kept("folder", ids[0], said) if folders == 1 and ids else said,
        " stopped answering partway through, so"
        f" nothing in {'it' if folders == 1 else 'them'} was marked missing or unreadable.",
    ]


async def _say_went_quiet(context: JobContext, root_id: str, folders: Collection[str]) -> None:
    """The scan's note, and the folders it is about, which its row on Activity names."""
    found = [
        await context.library.folder_at(root_id, "" if one == "." else one)
        for one in sorted(folders)[:MOST_KEPT]
    ]
    ids = [one.id for one in found if one is not None]
    note = _went_quiet(len(folders), ids)
    which = ("folder", ids if len(folders) > 1 else ())
    # A folder Sift has no entry for is counted in the note and not listed.
    unlisted = len(found) - len(ids)
    await context.keep(kept(note=note, which=which, total=len(folders) - unlisted))
    await context.set_note(plain(note))


async def _walk_for_scan(
    context: JobContext, root_id: str, root_abs: Path, base: Path, named: list[str] | None
) -> Walk:
    # The root is asked first, once, so an unplugged drive stops the pass with a sentence.
    refused = await lanes.read(root_abs / "walk", lambda: _root_answer(root_abs))
    if refused is not None:
        log.warning("library.root_unreachable", root_id=root_id, error=refused.strerror)
        raise RootUnreachable(
            "Waiting for the library folder to answer"
            + (f" ({refused.strerror})" if refused.strerror else "")
            + ". Nothing was changed."
        )
    with timing_hook("library.scan.walk", root_id=root_id):
        # In a thread, handed over as a list, in the root's storage lane: a walk lists every folder,
        # each given the first answer's allowance, and is given up at the first that gives none.
        return await lanes.read_moving(
            root_abs / "walk",
            lambda moved: (
                look_at(root_abs, named, moved)
                if named is not None
                else _walk_confined(root_abs, base, moved)
            ),
            gap=lanes.FIRST_ANSWER_SECONDS,
        )


async def _ask_for_what_settles(context: JobContext, settles_into: Sequence[str]) -> None:
    """Ask for the whole-library passes this walk made worth running again, deduped with `probe`'s."""
    for job_type in settles_into:
        try:
            # Background priority: catch-up nobody watches must not hold the pool. See
            # `BACKGROUND_PRIORITY`.
            await context.queue.enqueue_when_settled(job_type, priority=BACKGROUND_PRIORITY)
        # Switched off; not the scan's decision to argue with.
        except JobSwitchedOff:
            log.info("library.settling_skipped", job_type=job_type, reason="switched off")


async def _decide_and_read(one: _ScanPass, root_id: str) -> None:
    """`scan`'s decide and read; a cancel cleans up, and what was read is logged either way."""
    try:
        await one.decide()
        await one.read()
    except BaseException as error:
        await one.if_ended(error)
        raise
    finally:
        log.info(
            "library.scan_read",
            root_id=root_id,
            files=one.finished,
            read=one.read_whole,
            settled_unread=len(one.moved.paths),
        )


@one_at_a_time
async def scan(
    context: JobContext,
    *,
    settings: Settings,
    service: LibraryService,
    reindexer: ReindexSeam,
    archive_settled: ArchiveSettled | None = None,
    settles_into: Sequence[str] = (),
    record_move: MoveRecord | None = None,
    unfinished: Unfinished | None = None,
) -> None:
    """Walk a root, or one folder of it (`folder_id`), index what is new, and mark what has gone.

    The read and the sweep narrow together (see `_sweep`); without the sweep a deleted file would
    stay on the grid for ever."""
    root_id = _root_id(context)
    await service.ready_to_read(root_id)
    root = await context.library.get_root(root_id)
    if root is None:
        raise RootIsGone(ROOT_GONE)
    under = await _scope(context, root_id, context.payload)
    root_abs = Path(root.abs_path)
    # The files a change notification named, relative to the root, or None for a whole walk.
    named = _named_paths(context)
    lanes.ahead_of_passes(named is not None or "folder_id" in context.payload)
    try:
        walk = await _walk_for_scan(context, root_id, root_abs, root_abs / under, named)
    except (RootUnreachable, lanes.StoppedAnswering):
        await owed_by_an_earlier_claim(context, root_id, reindexer)
        raise
    one = _ScanPass(
        context,
        settings=settings,
        service=service,
        archive_settled=archive_settled,
        root_id=root_id,
        root_abs=root_abs,
        under=under,
        named=named,
        walk=walk,
        reindexer=reindexer,
        record_move=record_move,
        unfinished=unfinished,
    )
    if named is None:
        await one.settle_moved_folders()
    await _decide_and_read(one, root_id)
    # Before the sweep, so a pass that dies on the way out still leaves its files findable.
    await one.index_arrivals()
    if one.went_quiet:
        # What its History line counts: the files read before a folder stopped answering.
        await context.set_units(one.opened)
    if one.ended:
        raise FolderStoppedAnswering(STOPPED_ANSWERING)
    try:
        await one.sweep()
        # Recorded for the catch-up at start, and only after a real listing.
        if named is None:
            await _record_what_was_seen(
                context, root_id=root_id, under=under, walk=walk, unjudged=one.unjudged
            )
    except BaseException as error:
        await one.if_ended(error)
        raise
    await context.set_progress(1.0)
    if one.went_quiet:
        await _say_went_quiet(context, root_id, one.went_quiet)
    await _ask_for_what_settles(context, settles_into)
    await one.forget_plan()
    log.info(
        "library.scan_finished",
        root_id=root_id,
        files=len(one.found),
        whole_root=named is None and under == "",
        named=len(named) if named is not None else None,
    )


#: The watcher asks for the whole folder past this many (`watcher.MOST_NAMED_PATHS` imports it).
MOST_NAMED_PATHS = 200


#: Put before a named file under a top folder such as `~archive`: a payload refuses a leading `~`,
#: which is a home folder to a shell. No recorded path starts with it (`check_rel_path`).
_HERE = "./"


def naming(shape: Mapping[str, object], paths: Iterable[str]) -> dict[str, object]:
    """A scan of these files alone, each relative to its root. The one place they enter a payload,
    so the same files are always the same task."""
    named = [f"{_HERE}{path}" if path.startswith("~") else path for path in paths]
    return {**shape, "paths": named}


def _named_paths(context: JobContext) -> list[str] | None:
    """The files this scan was told about, or None for an ordinary walk; over the cap is refused
    whole."""
    raw = context.payload.get("paths")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("paths must be a list of library paths")
    if len(raw) > MOST_NAMED_PATHS:
        raise ValueError(f"a scan may not name more than {MOST_NAMED_PATHS} paths")
    named: list[str] = []
    for one in raw:
        if not isinstance(one, str):
            raise ValueError("paths must be a list of library paths")
        named.append(check_rel_path(one.removeprefix(_HERE)))
    # Ordered and de-duplicated, so a failing scan reproduces from its payload.
    return list(dict.fromkeys(named))


def _scanned_again(root_ids: Sequence[str], top: FolderRow | None) -> list[Run]:
    """What a pass says of the folders it found being scanned: the one by its name, or how many."""
    if not root_ids:
        return []
    if len(root_ids) > 1:
        return [
            f" {len(root_ids):,} folders are still being scanned. Another scan of each follows."
        ]
    one: Run = "1 folder" if top is None else Kept("folder", top.id, "1 folder")
    return [" ", one, " is still being scanned. Another scan of it follows."]


async def _say_handed_out(
    context: JobContext, *, handed: int, folders: int, again: Sequence[str]
) -> None:
    """The pass's note, and the folders another scan follows in, which its row names."""
    tops = [await context.library.root_folder(one) for one in again[:MOST_KEPT]]
    ids = [one.id for one in tops if one is not None]
    note: list[Run] = [
        f"Started scanning {handed} of {folders} folders.",
        *_scanned_again(again, tops[0] if tops else None),
    ]
    which = ("folder", ids if len(again) > 1 else ())
    await context.keep(kept(note=note, which=which, total=len(again)))
    await context.set_note(plain(note))


async def scan_everything(context: JobContext) -> Ended | None:
    """Scan every library folder, as ONE job with a scan of each hanging off it.

    The roots are read here, now, so a folder added since the screen loaded is not missed. The parts
    are separate jobs so a dozen folders walk side by side and one cancel stops them all. A folder
    whose scan waits is skipped (`is_live`, not `dedupe` alone, which would claim another pass's
    row): that scan will list every file, and a press for now has it start now, where it was held to
    quiet hours. One being walked is scanned once more after it, as files
    added since it was listed are in no scan; the note says how many of each.
    """
    roots = await context.library.roots()
    # Left out rather than false, so ordinary scans keep their dedupe identity.
    narrowed = {"scan_only": True} if context.payload.get("scan_only") else {}
    handed = 0
    again: list[str] = []
    for root in roots:
        await context.raise_if_canceled()
        shape = {**scan_shape(root.id), **narrowed}
        walker = walked_by(root.id)
        if walker is not None:
            again.append(root.id)
        if await context.queue.is_live(SCAN, shape, besides=walker):
            if context.job.timing == AT_NOW:
                held = await context.queue.bring_forward(SCAN, shape, priority=context.hands_out_at)
                if held is not None and walker is None:
                    await count_ahead(context.queue, held, shape, at=AT_NOW)
                    handed += 1
            continue
        # The parts are as urgent as what this pass hands out, so a press is not first in name only.
        # Deduped as well, for two passes that both found nothing waiting.
        scan_id = await context.enqueue_child(
            SCAN, shape, priority=context.hands_out_at, dedupe=True
        )
        if walker is not None:
            # Its files are the ones being read now: counted ahead, each would count twice.
            await context.queue.set_to_read(scan_id, {}, nbytes=0)
            continue
        await count_ahead(context.queue, scan_id, shape, at=context.job.timing)
        handed += 1
    await context.set_progress(1.0)
    # A pass that handed out nothing says so; see `JobContext.set_note`.
    if roots:
        await _say_handed_out(context, handed=handed, folders=len(roots), again=again)
    log.info("library.scan_everything", folders=len(roots), handed=handed, scanned_again=len(again))
    return None if roots else Ended(Ending.NOTHING_TO_DO, "There are no library folders to scan.")


async def _whole_walk_coming(context: JobContext, root_id: str) -> bool:
    """Whether a walk of this whole library is waiting or under way: one that names neither a
    folder inside it nor a list of files (`scan_shape`). Reading only, or reading and building,
    it takes in every file there is."""
    for payload in await context.queue.live_payloads(SCAN):
        if (
            payload.get("root_id") == root_id
            and "folder_id" not in payload
            and "paths" not in payload
        ):
            return True
    return False


async def _root_to_catch_up(context: JobContext, root_id: str) -> Path | None:
    """The root's folder, or None where there is nothing for a catch-up to do."""
    root = await context.library.get_root(root_id)
    if root is None:
        raise RootIsGone(ROOT_GONE)

    # A walk of the whole library already coming takes in every file this would name.
    if await _whole_walk_coming(context, root_id):
        log.info("library.catch_up_covered", root_id=root_id)
        return None

    base = Path(root.abs_path)
    # An unreachable root is left as it is; every folder would read as moved.
    refused = await lanes.read(base / "walk", lambda: _root_answer(base))
    if refused is not None:
        log.warning("library.root_unreachable", root_id=root_id, error=refused.strerror)
        return None
    return base


async def reconcile(context: JobContext, *, service: LibraryService) -> None:
    """Find what changed in a library while Sift was not running, from one stat per folder.
    A same-size rewrite is not caught; a rescan finds it."""
    root_id = _root_id(context)
    await service.ready_to_read(root_id)
    base = await _root_to_catch_up(context, root_id)
    if base is None:
        return
    folders = await context.library.folders_in_root(root_id)
    known = {folder.rel_path for folder in folders}

    moved, walk = await lanes.read_moving(
        base / "walk",
        partial(_folders_that_moved, base, folders),
        gap=lanes.FIRST_ANSWER_SECONDS,
    )

    named = await _what_moved_folders_hold(context, service, root_id, base, moved, known, walk)
    await _ask_for_catch_up_scans(context, root_id, folders, walk, named)

    # Recorded last, after the scans are durable in the queue, for every folder looked at, so the
    # next start does not redo it.
    for folder, seen_at in moved:
        await context.library.record_folder_mtime(folder.id, seen_at)

    log.info(
        "library.caught_up",
        root_id=root_id,
        # A log key containing `folders` is redacted.
        considered=len(folders),
        changed=len(moved),
        walking=len(walk),
        naming=sum(len(one) for one in named.values()),
        **how_far_apart(moved),
    )


async def _what_moved_folders_hold(
    context: JobContext,
    service: LibraryService,
    root_id: str,
    base: Path,
    moved: list[tuple[FolderRow, float]],
    known: set[str],
    walk: set[str],
) -> dict[str, set[str]]:
    """The files each moved folder holds that Sift has not recorded, by folder id; a folder whose
    listing cannot be compared is added to `walk`."""
    named: dict[str, set[str]] = {}
    # Read once, only when a folder moved. See `_recorded_in`.
    refusals = _refusals_by_folder(await service.rejections_of_root(root_id)) if moved else {}
    for folder, _seen_at in moved:
        await context.raise_if_canceled()
        # Only for a folder that really changed.
        recorded = await _recorded_in(context, folder, refusals)
        differences, structural = await lanes.read(
            base / folder.rel_path / "walk", partial(_differences, base, folder, recorded, known)
        )
        if structural:
            walk.add(folder.id)
        if differences:
            named[folder.id] = differences
    return named


async def _ask_for_catch_up_scans(
    context: JobContext,
    root_id: str,
    folders: Sequence[FolderRow],
    walk: set[str],
    named: dict[str, set[str]],
) -> None:
    # Through `scan_shape`, so the root's own folder becomes the whole-root walk. Ahead of the
    # passes' per-file work, so what changed while Sift was off is seen first.
    by_id = {folder.id: folder for folder in folders}
    for folder_id in sorted(walk):
        await context.queue.enqueue(
            SCAN,
            scan_shape(root_id, by_id.get(folder_id)),
            dedupe=True,
            priority=CATCH_UP_PRIORITY,
        )
    for folder_id, paths in sorted(named.items()):
        if folder_id in walk:
            # Its subtree is already being walked.
            continue
        ordered = sorted(paths)
        # In batches, since the cap is a cap.
        for at in range(0, len(ordered), MOST_NAMED_PATHS):
            await context.queue.enqueue(
                SCAN,
                naming(
                    scan_shape(root_id, by_id.get(folder_id)),
                    ordered[at : at + MOST_NAMED_PATHS],
                ),
                dedupe=True,
                priority=CATCH_UP_PRIORITY,
            )


async def _scope(context: JobContext, root_id: str, payload: Mapping[str, object]) -> str:
    """Which folder this scan is of, from the payload's folder id, never a path."""
    folder_id = payload.get("folder_id")
    if folder_id is None:
        return ROOT_REL_PATH
    if not isinstance(folder_id, str):
        raise ValueError("folder_id must be the id of a folder")

    folder = await context.library.get_folder(folder_id)
    if folder is None:
        raise FolderIsGone(FOLDER_GONE)
    if folder.root_id != root_id:
        # Unchecked, the sweep would mark every file in this root missing.
        raise FolderIsGone(FOLDER_GONE)
    return folder.rel_path


def _root_id(context: JobContext) -> str:
    return context.require_str("root_id", "This task needs to know which folder to scan.")


async def prune_quarantine(
    context: JobContext,
    *,
    settings: Settings,
    preferences: SettingsSeam,
    queue: JobQueue,
) -> None:
    """Remove quarantined files older than the retention rule, read fresh on every run.

    Its next run is placed by the one scheduler (`kernel.jobs.clock`), never queued here."""
    del queue
    keep_days = quarantine.keep_days_from(await preferences.get_app(quarantine.KEEP_DAYS_KEY))
    removed = await asyncio.to_thread(quarantine.prune, settings, keep_days=keep_days)
    await context.set_progress(1.0)
    await context.set_note(
        "Nothing was old enough to delete."
        if removed == 0
        else f"Deleted {removed:,} quarantined file{'' if removed == 1 else 's'}."
    )
    log.info("quarantine.prune.finished", removed=removed, keep_days=keep_days)


def register_handlers(
    *,
    settings: Settings,
    service: LibraryService,
    reindexer: ReindexSeam,
    queue: JobQueue,
    preferences: SettingsSeam,
    archive_settled: ArchiveSettled | None = None,
    settles_into: Sequence[str] = (),
    content: ContentStore | None = None,
    record_move: MoveRecord | None = None,
    unfinished: Unfinished | None = None,
) -> None:
    """Claim the job types this slice owns, once at boot, with what each handler needs bound in.

    `settles_into` names other features' whole-library passes a walk makes worth running, handed
    down by the composition root because a slice never imports another; `record_move` is the
    organizer's record of a move, for one a scan finds another program made; `unfinished` says
    which files still lack something made for a file as it is imported."""
    register_handler(
        SCAN,
        partial(
            scan,
            settings=settings,
            service=service,
            reindexer=reindexer,
            archive_settled=archive_settled,
            settles_into=settles_into,
            record_move=record_move,
            unfinished=unfinished,
        ),
        name="Scanning folder",
        family=Family.SCAN,
        goes_with_its_folder=True,
    )
    if content is not None:
        # A walk canceled waiting, as well as running, owes its files their probes.
        queue.listen_for_settled(SCAN, partial(owed_after_a_cancel, queue, content, reindexer))
    register_handler(
        SCAN_COUNT,
        partial(count_scan, service=service),
        name="Counting folder",
        family=Family.SCAN,
        # One at a time: a walk holds a place on its share for as long as it lists.
        alone=True,
    )
    # The count of a second folder never waits out the read of the first.
    keep_a_worker_for(SCAN_COUNT)
    register_handler(
        LIBRARY_SCAN,
        scan_everything,
        name="Scanning every folder",
        family=Family.SCAN,
    )
    hands_out_walks(LIBRARY_SCAN)
    register_handler(
        RECONCILE,
        partial(reconcile, service=service),
        name="Checking folders for changes",
        goes_with_its_folder=True,
    )
    register_handler(
        QUARANTINE_PRUNE,
        partial(prune_quarantine, settings=settings, preferences=preferences, queue=queue),
        name="Deleting old quarantined files",
        # Upkeep nobody watches: shown on Tasks and History, not Activity.
        unlisted=True,
    )
