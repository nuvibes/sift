# SPDX-License-Identifier: AGPL-3.0-or-later
"""Work a start owes the library that no scan can do."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import sampling as sampler
from sift.kernel.content import ContentStore
from sift.kernel.jobs import BACKGROUND_PRIORITY, JobQueue
from sift.kernel.log import get_logger
from sift.kernel.ml.weights import try_parked_again
from sift.kernel.version import app_version
from sift.slices import (
    capture,
    download,
    faces,
    importing,
    loops,
    media_jobs,
    performance,
    photo_sets,
    player,
    semantic,
    settings_hub,
)
from sift.wiring.tasks import starts_on_its_own

if TYPE_CHECKING:
    from sift.slices.importing.parked import ParkedFiles

log = get_logger(__name__)

#: The task whose When governs scan work: the walk, the watcher and reading what a scan left.
SCAN_TASK = "scan"

#: The task whose When governs describing for Smart Search, with the set read or the new one.
SMART_SEARCH_TASK = "smart-search"


async def _what_a_stop_left(fetches: download.DownloadService, data_dir: Path) -> None:
    # Downloads whose worker was killed mid-run: only this moment can settle their rows.
    settled = await fetches.settle_orphans()
    if settled:
        log.info("download.interrupted_by_a_restart", how_many=settled)

    # Staged imports whose job is long gone: nothing can ask for their bytes any more.
    swept = await asyncio.to_thread(capture.sweep_staging, data_dir)
    if swept:
        log.info("capture.staging_swept", removed=swept)


async def _files_owed_a_read(
    content: ContentStore, queue: JobQueue, hub: settings_hub.SettingsService
) -> None:
    # Files still on the whole-file digest, brought forward to the sampled identity.
    if await content.legacy_identities_remain():
        await queue.enqueue_when_settled(media_jobs.REIDENTIFY, priority=BACKGROUND_PRIORITY)

    # Files a cut-off scan took in and never read, read to the scan's own floor now: scan work,
    # so none while Scan runs only when pressed.
    if await starts_on_its_own(hub, SCAN_TASK) and await content.any_unread():
        await queue.enqueue_when_settled(media_jobs.READ_UNREAD, priority=BACKGROUND_PRIORITY)


async def _models_put_here(
    queue: JobQueue, recognition: faces.FaceService, parked: ParkedFiles | None
) -> None:
    # Models of any kind copied in while Sift was stopped start what is parked for lack of them,
    # as the end of their download does. Every such task waits in the recognition models' words, so
    # with those here all of them go; with others here, only where one of them would make more.
    if await recognition.weights_problem() is None:
        await try_parked_again(queue, waiting_for=faces.WAITS_FOR_THE_MODELS)
    elif parked is not None and await parked.can_make_more(queue):
        await try_parked_again(queue)


async def _recognition_owed(
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    recognition: faces.FaceService,
    tiles: semantic.WholePicture,
) -> None:
    # Faces described by another model, measured again from their stored pictures.
    if await hub.get_app(faces.ENABLED_KEY) and await recognition.measured_by_another_model():
        await queue.enqueue_when_settled(faces.FACE_REMEASURE, priority=BACKGROUND_PRIORITY)

    # Faces a scan refused for size that the floor now accepts; the pass ends itself.
    if await hub.get_app(faces.ENABLED_KEY) and await recognition.floor_pass_owed():
        await queue.enqueue_when_settled(faces.FACE_FLOOR, priority=BACKGROUND_PRIORITY)

    # The one face in a file a stash-box put somebody on, where nothing has asked about it.
    if await hub.get_app(faces.ENABLED_KEY) and await recognition.box_questions_owed():
        await queue.enqueue_when_settled(faces.FACE_BOX_QUESTIONS, priority=BACKGROUND_PRIORITY)

    # HEIF faces read from one tile, looked at again from the whole picture.
    if await hub.get_app(faces.ENABLED_KEY) and await recognition.tile_pass_owed():
        await queue.enqueue_when_settled(faces.FACE_WHOLE_PICTURE, priority=BACKGROUND_PRIORITY)

    # The same for Smart Search descriptions of HEIF photographs.
    if await hub.get_app(semantic.ENABLED_KEY) and await tiles.tile_pass_owed():
        await queue.enqueue_when_settled(
            semantic.SEMANTIC_WHOLE_PICTURE, priority=BACKGROUND_PRIORITY
        )


async def _sets_owed(
    queue: JobQueue, hub: settings_hub.SettingsService, meaning: semantic.SemanticService
) -> None:
    # Which Smart Search sets this library reads, for the model files the device keeps; and the
    # descriptions of a set it no longer reads, cleared a batch a write.
    await meaning.note_needs()
    if await meaning.clearing_owed():
        await queue.enqueue_when_settled(semantic.SEMANTIC_CLEAR, priority=BACKGROUND_PRIORITY)
    # Files a switch-over somebody began has still to describe with the new models.
    if await starts_on_its_own(hub, SMART_SEARCH_TASK):
        await semantic.resume(queue, meaning)


async def _rows_owed(
    content: ContentStore,
    queue: JobQueue,
    hub: settings_hub.SettingsService,
    sets: photo_sets.PhotoSetService,
    marks: loops.LoopService,
) -> None:
    # Files whose stream rows are missing or from an older reading, probed again.
    if await content.assets_lacking_probe_rows(1):
        await queue.enqueue_when_settled(media_jobs.KEEP_PROBES, priority=BACKGROUND_PRIORITY)

    # Sets Sift made under a raised floor, dissolved: nothing else looks back at a set.
    if await sets.under_floor(photo_sets.MIN_PICTURES):
        await queue.enqueue_when_settled(
            photo_sets.DISSOLVE_UNDER_FLOOR, priority=BACKGROUND_PRIORITY
        )

    # Files an older ingress classifier typed (see `ingress.CLASSIFIER_VERSION`).
    if await content.any_unclassified():
        await queue.enqueue_when_settled(media_jobs.RECLASSIFY, priority=BACKGROUND_PRIORITY)

    # Hover clips built to another shape, rebuilt; asked here since it reads the whole table.
    shape = sampler.preview_shape(str(await hub.get_app(performance.PREVIEW_SHAPE_KEY)))
    if await content.previews_of_another_recipe_count(media_jobs.preview_recipe(shape)):
        await queue.enqueue_when_settled(media_jobs.REBUILD_PREVIEWS, priority=BACKGROUND_PRIORITY)

    # Stills for marks saved before marks had their own picture, as one sweep job.
    if await marks.marks_without_still(1):
        await queue.enqueue_when_settled(loops.LOOP_STILLS, priority=BACKGROUND_PRIORITY)


async def catch_up(
    content: ContentStore,
    queue: JobQueue,
    marks: loops.LoopService,
    fetches: download.DownloadService,
    hub: settings_hub.SettingsService,
    data_dir: Path,
    recognition: faces.FaceService,
    segments: player.SegmentCache,
    sets: photo_sets.PhotoSetService,
    tiles: semantic.WholePicture,
    meaning: semantic.SemanticService | None = None,
    filling: photo_sets.Filling | None = None,
    parked: ParkedFiles | None = None,
    older_files: bool = False,
) -> None:
    """Work a start owes the library that no scan can do, each queued only when owed."""
    # Photo Sets a stop left part way filled, handed back to their task.
    if filling is not None:
        await filling.resume(queue)
    # And a Photo Set's delete a stop cut short, finished as it was asked.
    await photo_sets.deleting.resume(sets, queue)
    if meaning is not None:
        await _sets_owed(queue, hub, meaning)
    await _what_a_stop_left(fetches, data_dir)
    # The defaults this release's update changed, said once on History for whoever never chose.
    await hub.tell_changed_defaults(app_version())
    await _files_owed_a_read(content, queue, hub)
    await _models_put_here(queue, recognition, parked)
    await _recognition_owed(queue, hub, recognition, tiles)
    # What the segment cache wrote before this boot, trimmed under its cap, off the loop.
    await asyncio.to_thread(segments.reload)

    await _rows_owed(content, queue, hub, sets, marks)
    # Looked for by a job of its own: finding none can take a walk of the library.
    if older_files:
        await importing.ask_for_older_files(queue)
