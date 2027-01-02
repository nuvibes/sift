# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from contextlib import suppress
from time import monotonic

from sift.kernel.access import Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.sentences import files as files_counted
from sift.kernel.access.sentences import people as people_counted
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.jobs import (
    JobBlocked,
    JobContext,
    JobQueue,
    JobSwitchedOff,
    WaitingForPassword,
    WaitsFor,
    backs_off,
    register_handler,
)
from sift.kernel.jobs.families import AGAIN, Family
from sift.kernel.jobs.tuning import BATCH_SETTLE_SECONDS
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.ml.weights import WeightError, try_parked_again
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.seams import BoxPicturesSeam
from sift.kernel.workbench import DOER, Named, Piece, Preview, Recorded, Worded
from sift.slices.faces.folder_import import FACE_FOLDER_IMPORT, import_folder
from sift.slices.faces.models import Depth, ScanStatus
from sift.slices.faces.service import (
    ASKED_ONLY_QUEUE,
    FACE_STARTERS,
    REMEASURE_PAGE,
    STARTERS_PER_PERSON,
    STARTERS_QUEUE,
    FaceService,
    next_remeasure_page,
)
from sift.slices.faces.store_left_out import LeftOutStore

log = get_logger(__name__)

FACE_SCAN = "face_scan"
FACE_REMATCH = "face_rematch"
FACE_REGROUP = "face_regroup"
FACE_FETCH_WEIGHTS = "face_fetch_weights"
FACE_SWEEP = "face_sweep"
FACE_FORGET = "face_forget"
FACE_REMEASURE = "face_remeasure"
FACE_FLOOR = "face_floor"
FACE_WHOLE_PICTURE = "face_whole_picture"
FACE_FILED_ANSWER = "face_filed_answer"
FACE_PEOPLE_FROM_FILES = "face_people_from_files"
FACE_BOX_QUESTIONS = "face_box_questions"

SWEEP_PAGE = MAX_PAGE_SIZE

GALLERY_SETTLE_SECONDS = 2


async def ask_for_grouping(
    queue: JobQueue, *, delay: int = BATCH_SETTLE_SECONDS, full: bool = False
) -> None:
    await queue.enqueue_when_settled(FACE_REGROUP, {"full": True} if full else None, delay=delay)


async def ask_for_rematching(
    queue: JobQueue, *, delay: int = GALLERY_SETTLE_SECONDS, regroup_fully: bool = False
) -> None:
    await queue.enqueue_when_settled(
        FACE_REMATCH, {"regroup": "full"} if regroup_fully else None, delay=delay
    )


_PROGRESS_TICK = 1.0


_LEFT_SOMETHING_UNCLAIMED = frozenset({ScanStatus.NONE_IDENTIFIED, ScanStatus.SOME_IDENTIFIED})


async def scan(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_SCAN, reason="switched off")
        return

    asset_id = str(context.payload["asset_id"])
    requested = context.payload.get("depth")
    depth = Depth(str(requested)) if requested else None
    run = context.payload.get("run")
    run_id = str(run) if run else None
    waiting = await service.weights_problem(run=run_id)
    if waiting is not None:
        log.info("faces.scan.held", asset_id=asset_id, reason="models not installed")
        raise JobBlocked(waiting, WaitsFor.FACE_MODELS)
    again = context.payload.get(AGAIN) is True
    if not again and not await service.wants_a_look(asset_id, depth=depth, run=run_id):
        log.info("faces.job.skipped", job=FACE_SCAN, reason="already looked at")
        await context.set_progress(1.0)
        return
    try:
        status = await service.scan(asset_id, depth=depth, run=run_id, again=again)
    except WeightError:
        waiting = await service.weights_problem(run=run_id)
        if waiting is None:
            raise
        log.info("faces.scan.held", asset_id=asset_id, reason="models missing at load")
        raise JobBlocked(waiting, WaitsFor.FACE_MODELS) from None
    if status in _LEFT_SOMETHING_UNCLAIMED:
        await ask_for_grouping(context.queue)
    if await service.fingerprints_match_file(asset_id):
        await ask_for_fingerprints(context.queue)
    await context.set_progress(1.0)
    if context.job.requested_by is not None:
        announce_now(EVERY_ADMIN, About.LIBRARY)
    log.info("faces.scan.finished", asset_id=asset_id, status=status.value)


async def sweep(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_SWEEP, reason="switched off")
        return

    viewer = await service.viewer_for(str(context.payload["viewer"]))
    if viewer is None:
        log.info("faces.job.skipped", job=FACE_SWEEP, reason="the user that asked is gone")
        return

    offset = int(context.payload.get("offset") or 0)
    force = bool(context.payload.get("force"))
    queued_before = int(context.payload.get("queued") or 0)
    run = str(context.payload.get("run") or context.job.id)
    if context.payload.get("run") is None:
        await service.start_run(run)
    waiting, total, walked = await service.needs_scanning_page(
        viewer, offset=offset, limit=SWEEP_PAGE, force=force
    )
    for asset_id in waiting:
        await context.enqueue_child(
            FACE_SCAN, {"asset_id": asset_id, "run": run}, priority=context.hands_out_at
        )

    reached = offset + walked
    queued = queued_before + len(waiting)
    await context.set_progress(1.0 if total == 0 else min(1.0, reached / total))

    done = walked == 0 or reached >= total
    if done:
        await ask_for_grouping(context.queue, full=True)
        await ask_for_rematching(context.queue)
    if not done:
        await context.enqueue_child(
            FACE_SWEEP,
            {
                "viewer": viewer.id,
                "offset": reached,
                "force": force,
                "queued": queued,
                "run": run,
            },
            priority=context.hands_out_at,
        )
    await context.set_note(_swept(queued=queued, done=done))
    log.info("faces.sweep.queued", queued=queued, seen=reached, total=total, force=force)


def _swept(*, queued: int, done: bool) -> str:
    files = "file" if queued == 1 else "files"
    if not done:
        return f"{queued:,} {files} queued to scan so far."
    if queued == 0:
        return "Sift already scanned every file with these settings."
    return f"{queued:,} {files} queued to scan."


async def floor_pass(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_FLOOR, reason="switched off")
        return
    after = ""
    queued = 0
    while True:
        page = await service.under_an_earlier_floor(after=after, limit=SWEEP_PAGE)
        if not page:
            break
        for asset_id in page:
            await context.enqueue_child(FACE_SCAN, {"asset_id": asset_id}, dedupe=True)
        queued += len(page)
        after = page[-1]
    await context.set_progress(1.0)
    files = "file" if queued == 1 else "files"
    await context.set_note(
        f"{queued:,} {files} queued to scan again for smaller faces."
        if queued
        else "Lowering the minimum size didn't add any new faces."
    )
    log.info("faces.floor_pass.queued", files=queued)


async def box_questions(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_BOX_QUESTIONS, reason="switched off")
        return
    named: set[str] = set()
    asked = await service.ask_for_the_boxes(boxes=named)
    await context.set_progress(1.0)
    faces = "face" if asked == 1 else "faces"
    by = say.and_then(sorted(named)) or "a stash-box"
    await context.set_note(
        f"Asked about {asked:,} {faces} in files {by} matched to a Person."
        if asked
        else "There weren't any faces in files matched by a stash-box that needed your input."
    )


async def tile_pass(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_WHOLE_PICTURE, reason="switched off")
        return
    after = ""
    queued = 0
    while True:
        tiles, after = await service.read_from_a_tile(after=after, limit=SWEEP_PAGE)
        for asset_id in tiles:
            await context.enqueue_child(FACE_SCAN, {"asset_id": asset_id, AGAIN: True}, dedupe=True)
        queued += len(tiles)
        if not after:
            break
    await context.set_progress(1.0)
    files = "photo" if queued == 1 else "photos"
    await context.set_note(
        f"{queued:,} {files} queued to scan again using the whole picture."
        if queued
        else "Sift already scanned every photo at full size."
    )
    log.info("faces.tile_pass.queued", files=queued)


async def rematch(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_REMATCH, reason="switched off")
        return
    run = context.job.id
    attributed = await service.rematch(run=run) + await service.name_clear_groups(run=run)
    await service.say_which_names_went()
    full = context.payload.get("regroup") == "full"
    if attributed or full:
        await ask_for_grouping(context.queue, delay=0, full=full)
    await context.set_progress(1.0)
    log.info("faces.rematch.finished", attributed=attributed)


async def remeasure(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_REMEASURE, reason="switched off")
        return
    done_before = int(context.payload.get("done") or 0)
    size = max(1, int(context.payload.get("page") or REMEASURE_PAGE))
    started = monotonic()
    page = await service.remeasure(limit=size)
    took = monotonic() - started
    for asset_id in page.to_scan:
        await context.enqueue_child(FACE_SCAN, {"asset_id": asset_id, AGAIN: True}, dedupe=True)
    done = done_before + page.files + page.references
    if page.remaining:
        await context.enqueue_child(
            FACE_REMEASURE, {"done": done, "page": next_remeasure_page(size=size, seconds=took)}
        )
        await context.set_progress(done / (done + page.remaining) if done else 0.0)
    else:
        await ask_for_rematching(context.queue, delay=0, regroup_fully=True)
        await context.set_progress(1.0)
    await context.set_note(_remeasured(done=done, remaining=page.remaining))
    log.info(
        "faces.remeasure.finished",
        files=page.files,
        references=page.references,
        remaining=page.remaining,
        page=size,
        took_ms=round(took * 1000),
    )


def _remeasured(*, done: int, remaining: int) -> str:
    if not remaining:
        return f"Measured {done:,} faces again"
    return f"Measured {done:,} faces again, {remaining:,} to go"


async def regroup(
    context: JobContext, *, service: FaceService, settles_into: Sequence[str] = ()
) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_REGROUP, reason="switched off")
        return
    full = bool(context.payload.get("full"))
    piles = await service.regroup(full=full)
    await context.set_progress(1.0)
    log.info("faces.regroup.finished", piles=piles, full=full)
    if full:
        for job_type in settles_into:
            with suppress(JobSwitchedOff):
                await context.queue.enqueue_when_settled(job_type)


async def ask_for_fingerprints(queue: JobQueue, *, delay: int = BATCH_SETTLE_SECONDS) -> None:
    await queue.enqueue_when_settled(FACE_PEOPLE_FROM_FILES, delay=delay)


async def people_from_files(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_PEOPLE_FROM_FILES, reason="switched off")
        return
    run = await service.recognize_from_fingerprints()
    if run.made or run.claimed:
        await ask_for_rematching(context.queue, delay=0)
    await context.set_progress(1.0)
    await context.set_note(_placed(made=len(run.made), claimed=len(run.claimed), asked=run.asked))
    log.info(
        "faces.job.people_from_files",
        made=len(run.made),
        claimed=len(run.claimed),
        asked=run.asked,
    )


def _placed(*, made: int, claimed: int, asked: int) -> str:
    parts = []
    if made:
        parts.append(f"added {people_counted(made)}")
    if claimed:
        parts.append(f"added fingerprints to {people_counted(claimed)} already here")
    if asked:
        parts.append(f"{asked:,} waiting for your input")
    if not parts:
        return "No faces matched these facial fingerprints"
    said = ", ".join(parts)
    return said[0].upper() + said[1:]


async def fetch_weights(context: JobContext, *, service: FaceService) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_FETCH_WEIGHTS, reason="switched off")
        return

    latest = [0, 0]
    stop = False

    def note(written: int, total: int) -> bool:
        latest[0], latest[1] = written, total
        return not stop

    async def report() -> None:
        nonlocal stop
        while True:
            await asyncio.sleep(_PROGRESS_TICK)
            written, total = latest
            if total > 0:
                await context.set_progress(min(written / total, 1.0))
            try:
                await context.raise_if_canceled()
            except BaseException:
                stop = True
                raise

    ticker = asyncio.create_task(report())
    try:
        installed = await service.install_models(
            progress=note, force=context.payload.get("again") is True
        )
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker

    await context.set_progress(1.0)
    log.info("faces.weights.job_finished", installed=len(installed))
    if installed:
        released = await try_parked_again(context.queue, waiting_for=WaitsFor.FACE_MODELS)
        if released:
            log.info("faces.scans.released", count=len(released))
        if await service.measured_by_another_model():
            await context.queue.enqueue_when_settled(FACE_REMEASURE, delay=0)


async def starters(
    context: JobContext, *, service: FaceService, door: BoxPicturesSeam | None
) -> None:
    if not await service.enabled():
        log.info("faces.job.skipped", job=FACE_STARTERS, reason="switched off")
        return
    if door is None:
        log.warning("faces.starter.no_door")
        return
    waiting = await service.weights_problem()
    if waiting is not None:
        log.info("faces.starter.held", reason="models not installed")
        raise JobBlocked(waiting, WaitsFor.FACE_MODELS)
    key = await context.master_key()
    if key is None:
        raise WaitingForPassword("the stash-box keys")
    named = context.payload.get("people")
    people = (
        [str(one) for one in named]
        if isinstance(named, list)
        else await service.starters_wanted(await door.linked_people(with_picture_lists=True))
    )
    filed: dict[str, list[str]] = {}
    sources: set[str] = set()
    any_came = False
    last = monotonic()
    try:
        for done, person_id in enumerate(people, start=1):
            if await service.wants_starters([person_id]):
                pictures = await door.pictures_of(person_id, key, most=STARTERS_PER_PERSON)
                any_came = any_came or bool(pictures)
                filed[person_id] = (
                    [] if pictures is None else await service.file_starters(person_id, pictures)
                )
                if filed[person_id] and pictures is not None:
                    sources.update(source for source, _ in pictures)
            if monotonic() - last >= _PROGRESS_TICK:
                await context.set_progress(done / len(people))
                last = monotonic()
    finally:
        await service.record_starters(filed, sorted(sources))
        if any(filed.values()):
            await ask_for_rematching(context.queue)
    await context.set_progress(1.0)
    await context.set_note(_started(filed, any_came=any_came))
    log.info("faces.starter.finished", people=len(people), filed=sum(map(len, filed.values())))


def _started(filed: dict[str, list[str]], *, any_came: bool) -> str:
    pictures = sum(len(ids) for ids in filed.values())
    people = sum(1 for ids in filed.values() if ids)
    if not any_came:
        return "None of your stash-boxes had a starter picture"
    if pictures == 0:
        return "None of the stash-box pictures were good enough to use"
    return (
        f"Added {pictures:,} starter {'picture' if pictures == 1 else 'pictures'} "
        f"for {people:,} {'Person' if people == 1 else 'People'}"
    )


class StarterRecords:
    name = STARTERS_QUEUE
    reversible = True

    def __init__(self, service: FaceService) -> None:
        self._service = service

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        try:
            held = json.loads(payload).get("references") or {}
        except (ValueError, AttributeError):
            return False
        ids = [str(one) for ids in held.values() for one in ids]
        await self._service.retire_starters(ids)
        return True

    def worded(self, recorded: Recorded) -> Worded | None:
        held = recorded.held()
        references = held.get("references")
        if not isinstance(references, dict):
            return None
        counts = {
            str(person): len(ids)
            for person, ids in references.items()
            if isinstance(ids, list) and ids
        }
        if (
            recorded.page is not None
            and recorded.page[0] == "person"
            and recorded.page[1] in counts
        ):
            counts = {recorded.page[1]: counts[recorded.page[1]]}
            narrowed = True
        else:
            narrowed = False
        pictures = sum(counts.values())
        if not pictures:
            return None
        boxes = held.get("boxes")
        if isinstance(boxes, list) and boxes and all(isinstance(one, str) for one in boxes):
            source: str | None = " and ".join(boxes)
        else:
            shape = _STARTERS_FROM.fullmatch(recorded.title.strip())
            source = shape["boxes"] if shape else None
        if narrowed and source is not None and " and " in source:
            source = None
        who: tuple[Piece, ...] = (
            (Named(kind="person", id=next(iter(counts))),)
            if len(counts) == 1
            else (f"{len(counts):,} People",)
        )
        added = f" added {pictures:,} starter {'picture' if pictures == 1 else 'pictures'}"
        where: tuple[Piece, ...] = (f" from {source}",) if source else ()
        more: tuple[Piece, ...] = (recorded.detail,) if recorded.detail else ()
        return Worded(said=(DOER, added, *where, " for ", *who), more=more)


_STARTERS_FROM = re.compile(r"Added [\d,]+ starter pictures? from (?P<boxes>.+?) for .+")


class AskedOnlyRecords:
    name = ASKED_ONLY_QUEUE
    reversible = False

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return False

    def worded(self, recorded: Recorded) -> Worded | None:
        held = recorded.held()
        count, people = held.get("files"), held.get("people")
        if not isinstance(count, int) or count < 1 or not isinstance(people, dict) or not people:
            return None
        where = f" from {files_counted(count)}, where Sift had only asked"
        who: tuple[Piece, ...] = (
            (Named(kind="person", id=str(next(iter(people)))),)
            if len(people) == 1
            else (f"{len(people):,} People",)
        )
        more: tuple[Piece, ...] = (recorded.detail,) if recorded.detail else ()
        return Worded(said=(DOER, " removed ", *who, where), more=more)


def _register_passes(service: FaceService, regroup_settles_into: Sequence[str]) -> None:
    register_handler(
        FACE_REMATCH,
        lambda context: rematch(context, service=service),
        name="Matching faces to People again",
        family=Family.IDENTIFY,
        alone=True,
    )
    register_handler(
        FACE_REGROUP,
        lambda context: regroup(context, service=service, settles_into=regroup_settles_into),
        name="Grouping unnamed faces",
        family=Family.IDENTIFY,
    )


def register_handlers(
    *,
    service: FaceService,
    door: BoxPicturesSeam | None = None,
    regroup_settles_into: Sequence[str] = (),
    left_out: LeftOutStore | None = None,
) -> None:
    register_handler(
        FACE_SCAN,
        lambda context: scan(context, service=service),
        name="Scanning for faces",
        counts="files checked for faces",
        family=Family.IDENTIFY,
        by_itself=True,
    )
    register_handler(
        FACE_SWEEP,
        lambda context: sweep(context, service=service),
        name="Checking for new faces",
        family=Family.IDENTIFY,
    )
    register_handler(
        FACE_REMEASURE,
        lambda context: remeasure(context, service=service),
        name="Processing faces with the new model",
        family=Family.IDENTIFY,
    )
    register_handler(
        FACE_FLOOR,
        lambda context: floor_pass(context, service=service),
        name="Scanning again for smaller faces",
        family=Family.IDENTIFY,
        alone=True,
    )
    register_handler(
        FACE_WHOLE_PICTURE,
        lambda context: tile_pass(context, service=service),
        name="Scanning photos again at full size",
        family=Family.IDENTIFY,
        alone=True,
    )
    register_handler(
        FACE_BOX_QUESTIONS,
        lambda context: box_questions(context, service=service),
        name="Checking faces in files matched by a stash-box",
        family=Family.OTHER,
        alone=True,
    )
    _register_passes(service, regroup_settles_into)
    register_handler(
        FACE_PEOPLE_FROM_FILES,
        lambda context: people_from_files(context, service=service),
        name="Recognizing People from facial fingerprints",
        family=Family.OTHER,
        alone=True,
    )
    register_handler(
        FACE_STARTERS,
        lambda context: starters(context, service=service, door=door),
        name="Adding starter pictures from stash-boxes",
        family=Family.OTHER,
        alone=True,
    )
    _register_one_at_a_time(service, left_out)


async def _fingerprints_now(queue: JobQueue) -> None:
    await ask_for_fingerprints(queue, delay=0)


def _register_one_at_a_time(service: FaceService, left_out: LeftOutStore | None) -> None:
    register_handler(
        FACE_FETCH_WEIGHTS,
        lambda context: fetch_weights(context, service=service),
        name="Downloading facial recognition model",
        alone=True,
    )
    backs_off(FACE_FETCH_WEIGHTS)
    register_handler(
        FACE_FORGET,
        lambda context: forget(context, service=service),
        name="Deleting face data",
        alone=True,
    )
    register_handler(
        FACE_FOLDER_IMPORT,
        lambda context: import_folder(
            context, service=service, ask=_fingerprints_now, left_out=left_out
        ),
        name="Importing a folder of People",
        family=Family.OTHER,
        alone=True,
    )


async def forget(context: JobContext, *, service: FaceService) -> None:
    by = Actor.user(context.pressed_by) if context.pressed_by else Actor.sift("faces")
    await service.forget_everything(actor=by, progress=context.set_progress)
