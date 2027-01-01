# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from contextlib import suppress
from functools import partial

from sift.kernel.access.job_lines import Kept, Run, kept, plain
from sift.kernel.content import Reach
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    JobCanceled,
    JobContext,
    JobHeld,
    JobPaused,
    JobQueue,
    backs_off,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.ml.weights import try_parked_again
from sift.slices.semantic import weights
from sift.slices.semantic.service import SemanticService
from sift.slices.semantic.whole_picture import WholePicture

log = get_logger(__name__)

SEMANTIC_DESCRIBE = "semantic_describe"
SEMANTIC_FETCH_MODELS = "semantic_fetch_models"
SEMANTIC_FORGET = "semantic_forget"
SEMANTIC_WHOLE_PICTURE = "semantic_whole_picture"

SEMANTIC_SWITCH = "semantic_switch"
SEMANTIC_DESCRIBE_BESIDE = "semantic_describe_beside"
SEMANTIC_SWITCH_CHECK = "semantic_switch_check"
SEMANTIC_CLEAR = "semantic_clear"

SWITCH_PAGE = 500

_AGAIN = {"again": True}

_HELD = "held"

SWITCH_ON_HOLD = (
    "You canceled the tasks for the new models. To continue, click Process again in"
    " Settings > Smart Search. To keep your current models, click Stop and delete."
)

SWITCH_CANNOT_RUN = "Waiting for Smart Search to start before processing files with the new models."

SWITCHED = "Sift processed every file with the new models and changed to them."
SWITCHED_WITH_NOTHING = "There weren't any files to process, so Sift changed to the new models."

_PROGRESS_TICK = 1.0


async def on_hold(queue: JobQueue, service: SemanticService, *, asking: int = 0) -> bool:
    if (await service.library_set()).beside is None:
        return False
    if await queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH) > asking:
        return False
    if await queue.canceled_since_newest(
        SEMANTIC_SWITCH, [SEMANTIC_SWITCH, SEMANTIC_DESCRIBE_BESIDE]
    ):
        return True
    walked = await queue.newest_of(SEMANTIC_SWITCH, limit=1)
    return any(
        check.payload.get(_HELD) and (not walked or check.id > walked[0].id)
        for check in await queue.newest_of(SEMANTIC_SWITCH_CHECK, limit=3)
    )


async def walks_again(queue: JobQueue, service: SemanticService) -> bool:
    return bool(await queue.newest_of(SEMANTIC_SWITCH, limit=1)) and not await on_hold(
        queue, service
    )


async def ask_for_walk(
    queue: JobQueue,
    service: SemanticService,
    *,
    requested_by: str | None,
    at: str | None = None,
    priority: int | None = None,
) -> str:
    if await asyncio.to_thread(weights.download_bytes, weights.STANDARD, service.settings):
        await queue.enqueue(
            SEMANTIC_FETCH_MODELS,
            {},
            dedupe=True,
            requested_by=requested_by,
            at=at,
            priority=priority,
        )
    return await queue.enqueue(
        SEMANTIC_SWITCH,
        _AGAIN,
        dedupe=True,
        requested_by=requested_by,
        at=at,
        priority=priority,
    )


async def carry_on(
    queue: JobQueue, service: SemanticService, *, requested_by: str | None, at: str | None = None
) -> list[str]:
    if not await _at_rest(queue, service):
        return []
    job_id = await ask_for_walk(queue, service, requested_by=requested_by, at=at)
    log.info("semantic.switch.carried_on", job_id=job_id)
    return [job_id]


async def _at_rest(queue: JobQueue, service: SemanticService) -> bool:
    if not await service.enabled() or (await service.library_set()).beside is None:
        return False
    return not await queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH)


async def resume(queue: JobQueue, service: SemanticService) -> bool:
    if not await _at_rest(queue, service):
        return False
    if await on_hold(queue, service):
        await queue.enqueue_when_settled(SEMANTIC_SWITCH_CHECK, priority=BACKGROUND_PRIORITY)
        return False
    if not await queue.newest_of(SEMANTIC_SWITCH, limit=1):
        return False
    job_id = await ask_for_walk(queue, service, requested_by=None, priority=BACKGROUND_PRIORITY)
    log.info("semantic.switch.resumed", job_id=job_id)
    return True


async def switch_walk(context: JobContext, *, service: SemanticService) -> None:
    if not (await service.readiness()).ready:
        await context.set_note(SWITCH_CANNOT_RUN)
        return
    again = bool(context.payload.get("again"))
    after = ""
    handed = 0
    while True:
        await context.raise_if_canceled()
        page, after, done = await service.beside_page(after=after, limit=SWITCH_PAGE, again=again)
        if page:
            await context.enqueue_children(
                SEMANTIC_DESCRIBE_BESIDE,
                [{"asset_id": asset_id} for asset_id in page],
                priority=context.hands_out_at,
            )
            handed += len(page)
        if done:
            break
    await context.set_progress(1.0)
    log.info("semantic.switch.walked", files=handed, again=again)
    if not handed:
        await _conclude(context, service=service, asking=1)
        return
    await context.set_note(f"{handed:,} files queued for the new models.")
    await context.queue.enqueue_when_settled(SEMANTIC_SWITCH_CHECK)


async def describe_beside(context: JobContext, *, service: SemanticService) -> None:
    asset_id = str(context.payload["asset_id"])
    try:
        frames = await service.describe_beside(asset_id)
    except (JobHeld, JobCanceled, JobPaused):
        raise
    except Exception:
        await service.not_described_beside(asset_id)
        await context.queue.settle_into([SEMANTIC_SWITCH_CHECK])
        raise
    await context.queue.settle_into([SEMANTIC_SWITCH_CHECK])
    await context.set_progress(1.0)
    log.info("semantic.described_beside", asset_id=asset_id, frames=frames)


async def check_after_a_cancel(queue: JobQueue, service: SemanticService) -> None:
    if (await service.library_set()).beside is not None:
        await queue.enqueue_when_settled(SEMANTIC_SWITCH_CHECK, delay=0)


async def switch_check(context: JobContext, *, service: SemanticService) -> None:
    await context.set_progress(1.0)
    if await context.queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH):
        return
    await _conclude(context, service=service)


async def _conclude(context: JobContext, *, service: SemanticService, asking: int = 0) -> None:
    if (await service.library_set()).beside is None:
        return
    if await on_hold(context.queue, service, asking=asking):
        await context.keep({_HELD: True})
        await context.set_note(SWITCH_ON_HOLD)
        log.info("semantic.switch.held")
        return
    if not await context.queue.newest_of(SEMANTIC_SWITCH, limit=1):
        return
    untried, tried = await service.beside_waiting()
    if not untried and not tried:
        await _switch(context, service=service)
    elif not (await service.readiness()).ready:
        await context.set_note(SWITCH_CANNOT_RUN)
    elif untried:
        await context.queue.enqueue(SEMANTIC_SWITCH, {}, dedupe=True)
    else:
        note = _tried_said(tried)
        which = ("asset", tried if len(tried) > 1 else ())
        await context.keep(kept(note=note, which=which, total=len(tried)))
        await context.set_note(plain(note))


async def _switch(context: JobContext, *, service: SemanticService) -> None:
    held = await service.held_by_reach()
    await service.switch_now()
    await context.queue.enqueue_when_settled(SEMANTIC_CLEAR, delay=0)
    left = _not_waited_for(len(held.get(Reach.GONE, ())), len(held.get(Reach.REFUSED, ())))
    if left:
        said = f"Sift changed to the new models, without waiting for {left}."
    else:
        said = SWITCHED if await service.described_count() else SWITCHED_WITH_NOTHING
    await context.set_note(said)


def _not_waited_for(gone: int, refused: int) -> str:
    said = []
    if gone:
        are = "file that is" if gone == 1 else "files that are"
        said.append(f"{gone:,} {are} no longer in your library folders")
    if refused:
        said.append(f"{refused:,} {'file' if refused == 1 else 'files'} that it can't read")
    return " or ".join(said)


def _tried_said(tried: Sequence[str]) -> list[Run]:
    files: Run = Kept("asset", tried[0], "1 file") if len(tried) == 1 else f"{len(tried):,} files"
    they = "It" if len(tried) == 1 else "They"
    return [
        files,
        f" couldn't be processed with the new models. {they} may be on a drive that"
        " isn't connected. Sift tries again the next time it starts, or when you "
        "click Process again in Settings > Smart Search.",
    ]


async def clear(context: JobContext, *, service: SemanticService) -> None:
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
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_DESCRIBE, reason="switched off")
        return

    asset_id = str(context.payload["asset_id"])
    held = await on_hold(context.queue, service)
    frames = await service.describe_asset(asset_id, on_hold=held)
    if frames:
        await context.queue.settle_into(settles_into)
    if (await service.library_set()).beside is not None:
        await context.queue.settle_into([SEMANTIC_SWITCH_CHECK])
    await context.set_progress(1.0)
    log.info("semantic.described", asset_id=asset_id, frames=frames)


async def tile_pass(context: JobContext, *, service: SemanticService, tiles: WholePicture) -> None:
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_WHOLE_PICTURE, reason="switched off")
        return
    after = ""
    queued = 0
    while True:
        page, after = await tiles.read_from_a_tile(after=after)
        for asset_id in page:
            await tiles.take_back(asset_id)
            await context.enqueue_child(SEMANTIC_DESCRIBE, {"asset_id": asset_id}, dedupe=True)
        queued += len(page)
        if not after:
            break
    await context.set_progress(1.0)
    photos = "photo" if queued == 1 else "photos"
    await context.set_note(
        f"{queued:,} {photos} queued to process again using the whole picture."
        if queued
        else "Sift already processed every photo at full size."
    )
    log.info("semantic.tile_pass.queued", files=queued)


async def fetch_models(context: JobContext, *, service: SemanticService) -> None:
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_FETCH_MODELS, reason="switched off")
        return

    latest = [0, 0]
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
                within = min(written / total, 1.0) if total else 0.0
                await context.set_progress(min((index + within) / of, 1.0))
                await context.set_note(f"{role}, {index + 1} of {of}")
            elif total > 0:
                await context.set_progress(min(written / total, 1.0))
            try:
                await context.raise_if_canceled()
            except BaseException:
                stop = True
                raise

    ticker = asyncio.create_task(report())
    try:
        again = bool(context.payload.get("again"))
        installed = await service.install_models(progress=note, force=again, on_file=starting)
    finally:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker

    await context.set_progress(1.0)
    log.info("semantic.models.job_finished", installed=len(installed))
    if installed:
        await try_parked_again(context.queue)


def register_handlers(
    *,
    service: SemanticService,
    tiles: WholePicture,
    queue: JobQueue | None = None,
    settles_into: Sequence[str] = (),
) -> None:
    if queue is not None:
        canceled = partial(check_after_a_cancel, queue, service)
        for kind in (SEMANTIC_SWITCH, SEMANTIC_DESCRIBE_BESIDE):
            queue.listen_for_canceled(kind, canceled)
    register_handler(
        SEMANTIC_DESCRIBE,
        lambda context: describe(context, service=service, settles_into=settles_into),
        name="Processing a file for Smart Search",
        family=Family.SEMANTIC,
        counts="files processed for Smart Search",
        by_itself=True,
    )
    register_handler(
        SEMANTIC_WHOLE_PICTURE,
        lambda context: tile_pass(context, service=service, tiles=tiles),
        name="Processing photos again at full size",
        family=Family.SEMANTIC,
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
        name="Checking which files to process with the new Smart Search models",
        family=Family.SEMANTIC,
        alone=True,
    )
    register_handler(
        SEMANTIC_DESCRIBE_BESIDE,
        lambda context: describe_beside(context, service=service),
        name="Processing files with the new Smart Search models",
        family=Family.SEMANTIC,
        counts="files processed with the new Smart Search models",
    )
    register_handler(
        SEMANTIC_SWITCH_CHECK,
        lambda context: switch_check(context, service=service),
        name="Checking whether Smart Search can change to the new models",
        alone=True,
    )
    register_handler(
        SEMANTIC_CLEAR,
        lambda context: clear(context, service=service),
        name="Deleting old Smart Search data",
        alone=True,
    )


async def forget(context: JobContext, *, service: SemanticService) -> None:
    await service.clear_index(Actor.user(context.pressed_by) if context.pressed_by else None)
    await context.set_progress(1.0)
