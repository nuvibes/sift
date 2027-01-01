# SPDX-License-Identifier: AGPL-3.0-or-later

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

SCAN_COUNT = "scan_count"

LIBRARY_SCAN = "library_scan"


RECONCILE = "library_reconcile"


def scan_shape(root_id: str, folder: FolderRow | None = None) -> dict[str, object]:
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
    scan_id = await queue.enqueue(
        SCAN, shape, dedupe=True, priority=priority, requested_by=requested_by
    )
    await count_ahead(queue, scan_id, shape, at=AT_NOW if requested_by is not None else None)
    return scan_id


async def count_ahead(
    queue: JobQueue, scan_id: str, shape: Mapping[str, object], *, at: str | None
) -> None:
    if "paths" not in shape:
        await queue.enqueue(
            SCAN_COUNT, {"scan_id": scan_id}, dedupe=True, priority=WAITED_ON_PRIORITY, at=at
        )


async def count_scan(context: JobContext, *, service: LibraryService) -> Ended | None:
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
        log.info("library.count_not_needed", scan_id=scan_id)
        return Ended(Ending.NOTHING_TO_DO)
    counted = await count_to_read(context, service, root, under=under)
    if counted is None:
        await context.set_note(
            "Sift couldn't connect to the library folder, so it didn't count its files."
        )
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


QUARANTINE_PRUNE = "quarantine_prune"


PRUNE_EVERY_SECONDS = 86_400


ArchiveSettled = Callable[[str, str, str, list[str]], Awaitable[None]]


STOPPED_ANSWERING = (
    "Sift lost its connection to the folder during the scan. The scan continues when it's back."
)


def _went_quiet(folders: int, ids: Sequence[str] = ()) -> list[Run]:
    said = f"{folders:,} folder{'' if folders == 1 else 's'}"
    return [
        "Sift lost its connection to ",
        Kept("folder", ids[0], said) if folders == 1 and ids else said,
        " during the scan.",
    ]


async def _say_went_quiet(context: JobContext, root_id: str, folders: Collection[str]) -> None:
    found = [
        await context.library.folder_at(root_id, "" if one == "." else one)
        for one in sorted(folders)[:MOST_KEPT]
    ]
    ids = [one.id for one in found if one is not None]
    note = _went_quiet(len(folders), ids)
    which = ("folder", ids if len(folders) > 1 else ())
    unlisted = len(found) - len(ids)
    await context.keep(kept(note=note, which=which, total=len(folders) - unlisted))
    await context.set_note(plain(note))


async def _walk_for_scan(
    context: JobContext, root_id: str, root_abs: Path, base: Path, named: list[str] | None
) -> Walk:
    refused = await lanes.read(root_abs / "walk", lambda: _root_answer(root_abs))
    if refused is not None:
        log.warning("library.root_unreachable", root_id=root_id, error=refused.strerror)
        raise RootUnreachable(
            "Waiting to reconnect to the library folder"
            + (f" ({refused.strerror})" if refused.strerror else "")
            + ". Nothing was changed."
        )
    with timing_hook("library.scan.walk", root_id=root_id):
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
    for job_type in settles_into:
        try:
            await context.queue.enqueue_when_settled(job_type, priority=BACKGROUND_PRIORITY)
        except JobSwitchedOff:
            log.info("library.settling_skipped", job_type=job_type, reason="switched off")


async def _decide_and_read(one: _ScanPass, root_id: str) -> None:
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
    root_id = _root_id(context)
    await service.ready_to_read(root_id)
    root = await context.library.get_root(root_id)
    if root is None:
        raise RootIsGone(ROOT_GONE)
    under = await _scope(context, root_id, context.payload)
    root_abs = Path(root.abs_path)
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
    await one.index_arrivals()
    if one.went_quiet:
        await context.set_units(one.opened)
    if one.ended:
        raise FolderStoppedAnswering(STOPPED_ANSWERING)
    try:
        await one.sweep()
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


MOST_NAMED_PATHS = 200


_HERE = "./"


def naming(shape: Mapping[str, object], paths: Iterable[str]) -> dict[str, object]:
    named = [f"{_HERE}{path}" if path.startswith("~") else path for path in paths]
    return {**shape, "paths": named}


def _named_paths(context: JobContext) -> list[str] | None:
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
    return list(dict.fromkeys(named))


def _scanned_again(root_ids: Sequence[str], top: FolderRow | None) -> list[Run]:
    if not root_ids:
        return []
    if len(root_ids) > 1:
        return [
            f" Sift is still scanning {len(root_ids):,} folders. It scans them again afterwards."
        ]
    one: Run = "1 folder" if top is None else Kept("folder", top.id, "1 folder")
    return [" ", one, " is still being scanned. Sift scans it again afterwards."]


async def _say_handed_out(
    context: JobContext, *, handed: int, folders: int, again: Sequence[str]
) -> None:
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
    roots = await context.library.roots()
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
        scan_id = await context.enqueue_child(
            SCAN, shape, priority=context.hands_out_at, dedupe=True
        )
        if walker is not None:
            await context.queue.set_to_read(scan_id, {}, nbytes=0)
            continue
        await count_ahead(context.queue, scan_id, shape, at=context.job.timing)
        handed += 1
    await context.set_progress(1.0)
    if roots:
        await _say_handed_out(context, handed=handed, folders=len(roots), again=again)
    log.info("library.scan_everything", folders=len(roots), handed=handed, scanned_again=len(again))
    return (
        None
        if roots
        else Ended(Ending.NOTHING_TO_DO, "You don't have any library folders to scan.")
    )


async def _whole_walk_coming(context: JobContext, root_id: str) -> bool:
    for payload in await context.queue.live_payloads(SCAN):
        if (
            payload.get("root_id") == root_id
            and "folder_id" not in payload
            and "paths" not in payload
        ):
            return True
    return False


async def _root_to_catch_up(context: JobContext, root_id: str) -> Path | None:
    root = await context.library.get_root(root_id)
    if root is None:
        raise RootIsGone(ROOT_GONE)

    if await _whole_walk_coming(context, root_id):
        log.info("library.catch_up_covered", root_id=root_id)
        return None

    base = Path(root.abs_path)
    refused = await lanes.read(base / "walk", lambda: _root_answer(base))
    if refused is not None:
        log.warning("library.root_unreachable", root_id=root_id, error=refused.strerror)
        return None
    return base


async def reconcile(context: JobContext, *, service: LibraryService) -> None:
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

    for folder, seen_at in moved:
        await context.library.record_folder_mtime(folder.id, seen_at)

    log.info(
        "library.caught_up",
        root_id=root_id,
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
    named: dict[str, set[str]] = {}
    refusals = _refusals_by_folder(await service.rejections_of_root(root_id)) if moved else {}
    for folder, _seen_at in moved:
        await context.raise_if_canceled()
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
            continue
        ordered = sorted(paths)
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
    folder_id = payload.get("folder_id")
    if folder_id is None:
        return ROOT_REL_PATH
    if not isinstance(folder_id, str):
        raise ValueError("folder_id must be the id of a folder")

    folder = await context.library.get_folder(folder_id)
    if folder is None:
        raise FolderIsGone(FOLDER_GONE)
    if folder.root_id != root_id:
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
    del queue
    keep_days = quarantine.keep_days_from(await preferences.get_app(quarantine.KEEP_DAYS_KEY))
    removed = await asyncio.to_thread(quarantine.prune, settings, keep_days=keep_days)
    await context.set_progress(1.0)
    await context.set_note(
        "There weren't any quarantined files old enough to delete."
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
        queue.listen_for_settled(SCAN, partial(owed_after_a_cancel, queue, content, reindexer))
    register_handler(
        SCAN_COUNT,
        partial(count_scan, service=service),
        name="Counting folder",
        family=Family.SCAN,
        alone=True,
    )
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
        unlisted=True,
    )
