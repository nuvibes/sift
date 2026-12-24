# SPDX-License-Identifier: AGPL-3.0-or-later
"""Describing the library, as background jobs: one file, the tile pass, and the model download."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from contextlib import suppress

from sift.kernel.access.job_lines import Kept, Run, kept, plain
from sift.kernel.jobs import JobContext, JobQueue, backs_off, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.slices.semantic import weights
from sift.slices.semantic.service import SemanticService
from sift.slices.semantic.whole_picture import WholePicture

log = get_logger(__name__)

SEMANTIC_DESCRIBE = "semantic_describe"
SEMANTIC_FETCH_MODELS = "semantic_fetch_models"
SEMANTIC_FORGET = "semantic_forget"
#: The tile pass: HEIF stills described from one tile, described again from the whole picture.
SEMANTIC_WHOLE_PICTURE = "semantic_whole_picture"

#: The switch-over to the set every device runs: the walk that hands out one job a file, each
#: file's job, the look once they stop landing that switches, and the clearing of a set no
#: longer kept.
SEMANTIC_SWITCH = "semantic_switch"
SEMANTIC_DESCRIBE_BESIDE = "semantic_describe_beside"
SEMANTIC_SWITCH_CHECK = "semantic_switch_check"
SEMANTIC_CLEAR = "semantic_clear"

#: Files handed out per write of the walk.
SWITCH_PAGE = 500

#: How many times the walk goes over the library again when files are still waiting once its
#: jobs are done: each walk hands out what landed or was read during the one before. Past the
#: last, what still waits (a file whose job failed) is said on the pane beside Switch now.
SWITCH_WALKS = 3

#: Said on the check once somebody canceled the switch-over's tasks: it waits for a press.
SWITCH_ON_HOLD = (
    "Describing with the new models is on hold because its tasks were canceled. To continue, "
    "press Describe again in Settings > Smart Search, or press Stop and delete there to keep "
    "the models Smart Search uses now."
)

#: Once a second rather than once a chunk, so the write lock is not held for the download.
_PROGRESS_TICK = 1.0


async def on_hold(queue: JobQueue, service: SemanticService, *, asking: int = 0) -> bool:
    """Whether a cancel holds the switch-over: one is under way, nothing of it is outstanding but
    the `asking` walk, and a task of it was canceled since its newest walk was asked for."""
    if (await service.library_set()).beside is None:
        return False
    if await queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH) > asking:
        return False
    return await queue.canceled_since_newest(
        SEMANTIC_SWITCH, [SEMANTIC_SWITCH, SEMANTIC_DESCRIBE_BESIDE]
    )


async def ask_for_walk(
    queue: JobQueue, service: SemanticService, *, requested_by: str, at: str | None = None
) -> str:
    """Queue a walk of the switch-over, and the new models' download where any is missing."""
    if await asyncio.to_thread(weights.download_bytes, weights.STANDARD, service.settings):
        await queue.enqueue(
            SEMANTIC_FETCH_MODELS, {}, dedupe=True, requested_by=requested_by, at=at
        )
    return await queue.enqueue(SEMANTIC_SWITCH, {}, dedupe=True, requested_by=requested_by, at=at)


async def carry_on(
    queue: JobQueue, service: SemanticService, *, requested_by: str, at: str | None = None
) -> list[str]:
    """Queue the walk of a switch-over on hold, which Smart Search's Run now adds; else nothing."""
    if not await service.enabled() or not await on_hold(queue, service):
        return []
    job_id = await ask_for_walk(queue, service, requested_by=requested_by, at=at)
    log.info("semantic.switch.carried_on", job_id=job_id)
    return [job_id]


async def switch_walk(context: JobContext, *, service: SemanticService) -> None:
    """Hand out one job per file the set written beside has still to describe, a page a write."""
    walk = service.walked()
    after = ""
    handed = 0
    while True:
        await context.raise_if_canceled()
        page, after, done = await service.beside_page(after=after, limit=SWITCH_PAGE)
        if page:
            await context.enqueue_children(
                SEMANTIC_DESCRIBE_BESIDE,
                [{"asset_id": asset_id} for asset_id in page],
                priority=context.job.priority,
            )
            handed += len(page)
        if done:
            break
    await context.set_progress(1.0)
    log.info("semantic.switch.walked", files=handed, walk=walk)
    if not handed:
        # Nothing to hand out: decided here, as no file's job will ask.
        await _conclude(context, service=service, asking=1)
        return
    await context.set_note(f"{handed:,} files queued to describe with the new models.")
    # Asked once the files stop landing; each file's job asks again as it finishes.
    await context.queue.enqueue_when_settled(SEMANTIC_SWITCH_CHECK)


async def describe_beside(context: JobContext, *, service: SemanticService) -> None:
    """Describe one file with the set a switch-over writes; then ask whether it is done."""
    asset_id = str(context.payload["asset_id"])
    frames = await service.describe_beside(asset_id)
    await context.queue.settle_into([SEMANTIC_SWITCH_CHECK])
    await context.set_progress(1.0)
    log.info("semantic.described_beside", asset_id=asset_id, frames=frames)


async def switch_check(context: JobContext, *, service: SemanticService) -> None:
    """Once the switch-over's files stop landing: switch when nothing is left to describe, walk
    again when files arrived meanwhile, and leave it to Switch now past the last walk. A cancel of
    its tasks holds it: no walk follows until somebody asks for one."""
    await context.set_progress(1.0)
    if await context.queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH):
        # A job still to finish, or paused, asks again as it finishes.
        return
    await _conclude(context, service=service)


async def _conclude(context: JobContext, *, service: SemanticService, asking: int = 0) -> None:
    if (await service.library_set()).beside is None:
        return
    if not await service.held_back():
        await service.switch_now()
        await context.queue.enqueue_when_settled(SEMANTIC_CLEAR, delay=0)
        await context.set_note("Every file was described with the new models, so Sift switched.")
        return
    if await on_hold(context.queue, service, asking=asking):
        await context.set_note(SWITCH_ON_HOLD)
        log.info("semantic.switch.held")
        return
    if service.walks < SWITCH_WALKS:
        await context.queue.enqueue(SEMANTIC_SWITCH, {}, dedupe=True)
        return
    held = await service.held_back_ids()
    note = _held_back_said(held)
    which = ("asset", held if len(held) > 1 else ())
    await context.keep(kept(note=note, which=which, total=len(held)))
    await context.set_note(plain(note))


def _held_back_said(held: Sequence[str]) -> list[Run]:
    """What the switch-over waits for: the one file by its name, or how many."""
    files: Run = Kept("asset", held[0], "1 file") if len(held) == 1 else f"{len(held):,} files"
    return [
        files,
        " couldn't be described with the new models, and may be on a drive that isn't connected. "
        "Press Switch now in Settings > Smart Search to use the new models anyway.",
    ]


async def clear(context: JobContext, *, service: SemanticService) -> None:
    """Clear what no set kept holds, a batch a write, timing the longest hold."""
    if not await service.clearing_owed():
        await context.set_progress(1.0)
        return
    longest = [0.0]

    def written(seconds: float) -> None:
        longest[0] = max(longest[0], seconds)

    frames = await service.clear_unkept(written=written)
    await context.set_progress(1.0)
    log.info("semantic.cleared", frames=frames, longest_write_ms=round(longest[0] * 1000, 1))


async def describe(
    context: JobContext, *, service: SemanticService, settles_into: Sequence[str] = ()
) -> None:
    """Describe one file, then ask for the passes that read descriptions (`settles_into`)."""
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_DESCRIBE, reason="switched off")
        return

    asset_id = str(context.payload["asset_id"])
    frames = await service.describe_asset(asset_id)
    if frames:
        await context.queue.settle_into(settles_into)
    await context.set_progress(1.0)
    log.info("semantic.described", asset_id=asset_id, frames=frames)


async def tile_pass(context: JobContext, *, service: SemanticService, tiles: WholePicture) -> None:
    """Describe again, from the whole picture, every HEIF still described from one tile."""
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_WHOLE_PICTURE, reason="switched off")
        return
    after = ""
    queued = 0
    while True:
        page, after = await tiles.read_from_a_tile(after=after)
        for asset_id in page:
            await tiles.take_back(asset_id)
            # The file alone, so a start finding the same files collapses onto the queued jobs.
            await context.enqueue_child(SEMANTIC_DESCRIBE, {"asset_id": asset_id}, dedupe=True)
        queued += len(page)
        if not after:
            break
    await context.set_progress(1.0)
    photos = "photo" if queued == 1 else "photos"
    await context.set_note(
        f"{queued:,} {photos} queued to describe again from the whole picture."
        if queued
        else "Every photo was already described from the whole picture."
    )
    log.info("semantic.tile_pass.queued", files=queued)


async def fetch_models(context: JobContext, *, service: SemanticService) -> None:
    """Download the models; the callback only records, and a ticker reports and cancels."""
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_FETCH_MODELS, reason="switched off")
        return

    latest = [0, 0]
    # Which file of the set is being fetched, so three bars in a row do not read as retries.
    at = {"index": 0, "of": 0}
    role = ""
    stop = False

    def note(written: int, total: int) -> bool:
        latest[0], latest[1] = written, total
        return not stop

    def starting(index: int, of: int, what: str) -> None:
        nonlocal role
        at["index"], at["of"] = index, of
        role = what
        latest[0] = latest[1] = 0

    async def report() -> None:
        nonlocal stop
        while True:
            await asyncio.sleep(_PROGRESS_TICK)
            written, total = latest
            index, of = at["index"], at["of"]
            if of:
                # Across the whole set, so the bar only ever goes forward.
                within = min(written / total, 1.0) if total else 0.0
                await context.set_progress(min((index + within) / of, 1.0))
                await context.set_note(f"{role}, {index + 1} of {of}")
            elif total > 0:
                await context.set_progress(min(written / total, 1.0))
            try:
                await context.raise_if_canceled()
            except BaseException:
                # A flag, not a cancel: a partial file resumes, where a torn write could not be
                # trusted.
                stop = True
                raise

    ticker = asyncio.create_task(report())
    try:
        # `again` is the repair path for a file that exists but refuses to load.
        again = bool(context.payload.get("again"))
        installed = await service.install_models(progress=note, force=again, on_file=starting)
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker

    await context.set_progress(1.0)
    log.info("semantic.models.job_finished", installed=len(installed))


def register_handlers(
    *, service: SemanticService, tiles: WholePicture, settles_into: Sequence[str] = ()
) -> None:
    register_handler(
        SEMANTIC_DESCRIBE,
        lambda context: describe(context, service=service, settles_into=settles_into),
        name="Generating Smart Search description",
        family=Family.SEMANTIC,
        counts="files described for Smart Search",
        by_itself=True,
    )
    register_handler(
        SEMANTIC_WHOLE_PICTURE,
        lambda context: tile_pass(context, service=service, tiles=tiles),
        name="Describing photos again from the whole picture",
        family=Family.SEMANTIC,
        # One at a time: two copies would queue the same files twice.
        alone=True,
    )
    register_handler(
        SEMANTIC_FETCH_MODELS,
        lambda context: fetch_models(context, service=service),
        name="Downloading Smart Search model",
        alone=True,
    )
    backs_off(SEMANTIC_FETCH_MODELS)
    register_handler(
        SEMANTIC_FORGET,
        lambda context: forget(context, service=service),
        name="Deleting the Smart Search index",
        alone=True,
    )
    register_handler(
        SEMANTIC_SWITCH,
        lambda context: switch_walk(context, service=service),
        name="Checking what to describe with the new Smart Search models",
        family=Family.SEMANTIC,
        alone=True,
    )
    register_handler(
        SEMANTIC_DESCRIBE_BESIDE,
        lambda context: describe_beside(context, service=service),
        name="Describing with the new Smart Search models",
        family=Family.SEMANTIC,
        counts="files described with the new Smart Search models",
    )
    register_handler(
        SEMANTIC_SWITCH_CHECK,
        lambda context: switch_check(context, service=service),
        name="Checking whether Smart Search can switch to the new models",
        alone=True,
    )
    register_handler(
        SEMANTIC_CLEAR,
        lambda context: clear(context, service=service),
        name="Clearing the old Smart Search descriptions",
        alone=True,
    )


async def forget(context: JobContext, *, service: SemanticService) -> None:
    """Delete the index for whoever pressed it. See `SemanticService.clear_index`."""
    await service.clear_index(Actor.user(context.pressed_by) if context.pressed_by else None)
    await context.set_progress(1.0)
