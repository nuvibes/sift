# SPDX-License-Identifier: AGPL-3.0-or-later
"""Describing the library, as background jobs: one file, the tile pass, and the model download."""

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
    registered_product_carriers,
)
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

#: On a walk a person or a start asked for: the files tried before and not described are handed
#: out too. A walk the check asks for leaves them, so a file that fails every time is tried once
#: a press, a start or a scan that saw it again, and never by a walk after a walk.
_AGAIN = {"again": True}

#: On the check that found the switch-over on hold: the hold outlives the canceled tasks' rows.
_HELD = "held"

#: Said on the check once somebody canceled the switch-over's tasks: it waits for a press.
SWITCH_ON_HOLD = (
    "Describing with the new models is on hold because its tasks were canceled. To continue, "
    "press Describe again in Settings > Smart Search, or press Stop and delete there to keep "
    "the models Smart Search uses now."
)

SWITCH_CANNOT_RUN = "Describing with the new models waits until Smart Search can run."

#: Once a second rather than once a chunk, so the write lock is not held for the download.
_PROGRESS_TICK = 1.0


async def on_hold(queue: JobQueue, service: SemanticService, *, asking: int = 0) -> bool:
    """Whether a cancel holds the switch-over: one is under way, nothing of it is outstanding but
    the `asking` walk, and since its newest walk was asked for a task of it was canceled or a check
    found it so (canceled rows are pruned, a type's newest finished one is not)."""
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
    """Whether the switch-over hands out by itself the files nothing is queued for: somebody
    asked for its walk, and no cancel holds it (`switch_check`)."""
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
    """Queue a walk of the switch-over over every file it lacks, and the new models' download
    where any is missing."""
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
    """Queue the walk of a switch-over none of whose tasks is queued or running, on hold or not,
    which Smart Search's Run now adds; else nothing."""
    if not await _at_rest(queue, service):
        return []
    job_id = await ask_for_walk(queue, service, requested_by=requested_by, at=at)
    log.info("semantic.switch.carried_on", job_id=job_id)
    return [job_id]


async def _at_rest(queue: JobQueue, service: SemanticService) -> bool:
    """Whether a switch-over is under way with no walk and no file's job queued or running."""
    if not await service.enabled() or (await service.library_set()).beside is None:
        return False
    return not await queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH)


async def resume(queue: JobQueue, service: SemanticService) -> bool:
    """At a start, queue the walk of a switch-over left part way: the rest of a pass a person
    began, so none for one never walked, and none while a cancel holds it (the check then keeps the
    hold on record). Whether it did."""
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
    """Hand out one job per file the set written beside has still to describe, a page a write."""
    if not (await service.readiness()).ready:
        # Each file's job would describe nothing, and the check after them walk again.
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
        # Nothing to hand out: decided here, as no file's job will ask.
        await _conclude(context, service=service, asking=1)
        return
    await context.set_note(f"{handed:,} files queued to describe with the new models.")
    # Asked once the files stop landing; each file's job asks again as it finishes.
    await context.queue.enqueue_when_settled(SEMANTIC_SWITCH_CHECK)


async def describe_beside(context: JobContext, *, service: SemanticService) -> None:
    """Describe one file with the set a switch-over writes; then ask whether it is done. A failure
    is written on the file and asks too, so the last file to end is never one nothing follows."""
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
    """A cancel of a switch-over's walk or files: the check says it is on hold, and where to carry
    on. A canceled row runs nothing, so nothing of it would ask."""
    if (await service.library_set()).beside is not None:
        await queue.enqueue_when_settled(SEMANTIC_SWITCH_CHECK, delay=0)


async def switch_check(context: JobContext, *, service: SemanticService) -> None:
    """Once the switch-over's files, or an import's, stop landing: switch when no file is left that
    can be described, walk again for the files not tried yet, and wait for the ones that were. A
    cancel of its tasks holds it: no walk follows until somebody asks for one."""
    await context.set_progress(1.0)
    if await context.queue.outstanding(SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH):
        # A job still to finish, or paused, asks again as it finishes.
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
        # Both sets on record and no walk ever asked for: the whole library is a person's to start.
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
    """Read the new set from now on, and say which files that did not wait for."""
    held = await service.held_by_reach()
    await service.switch_now()
    await context.queue.enqueue_when_settled(SEMANTIC_CLEAR, delay=0)
    left = _not_waited_for(len(held.get(Reach.GONE, ())), len(held.get(Reach.REFUSED, ())))
    await context.set_note(
        f"Sift switched to the new models. It didn't wait for {left}."
        if left
        else "Every file was described with the new models, so Sift switched."
    )


def _not_waited_for(gone: int, refused: int) -> str:
    """The files a switch leaves behind, by why; empty for none."""
    said = []
    if gone:
        are = "file that is" if gone == 1 else "files that are"
        said.append(f"{gone:,} {are} no longer in your library folders")
    if refused:
        said.append(f"{refused:,} {'file' if refused == 1 else 'files'} that it can't read")
    return " or ".join(said)


def _tried_said(tried: Sequence[str]) -> list[Run]:
    """What the switch-over waits for: the one file by its name, or how many."""
    files: Run = Kept("asset", tried[0], "1 file") if len(tried) == 1 else f"{len(tried):,} files"
    them = "it" if len(tried) == 1 else "them"
    return [
        files,
        " couldn't be described with the new models, and may be on a drive that isn't connected. "
        f"Sift tries {them} again the next time it starts. To try sooner, press Describe again in "
        "Settings > Smart Search.",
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
    """Describe one file, then ask for the passes that read descriptions (`settles_into`), and
    during a switch-over for the check, which hands the new set out beside it: a batch of imports
    asks once, and none is read twice here."""
    if not await service.enabled():
        log.info("semantic.job.skipped", job=SEMANTIC_DESCRIBE, reason="switched off")
        return

    asset_id = str(context.payload["asset_id"])
    frames = await service.describe_asset(asset_id)
    if frames:
        await context.queue.settle_into(settles_into)
        if (await service.library_set()).beside is not None:
            await context.queue.settle_into([SEMANTIC_SWITCH_CHECK])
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


async def _try_parked_again(context: JobContext, installed: Sequence[str]) -> None:
    """A file's task of several products, parked on another's models, was tried without the ones
    just `installed`: it runs again for them, and parks again on what it still lacks."""
    for job_type in sorted(registered_product_carriers()) if installed else ():
        await context.queue.unblock(job_type=job_type)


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
    await _try_parked_again(context, installed)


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
