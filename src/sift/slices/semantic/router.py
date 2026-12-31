# SPDX-License-Identifier: AGPL-3.0-or-later
"""The endpoints this feature has; the ones that spend anything are admin-only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from sift.kernel import wiring
from sift.kernel.access import (
    SIMILARITY,
    AssetFilter,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.jobs import JobQueue, WorkAhead, family_of, time_left
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.frames_read import DESCRIBED, frames_each
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.switchboard import one_reading
from sift.kernel.log import get_logger
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.wiring import part_of
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.semantic import weights
from sift.slices.semantic.jobs import (
    SEMANTIC_CLEAR,
    SEMANTIC_DESCRIBE,
    SEMANTIC_DESCRIBE_BESIDE,
    SEMANTIC_FETCH_MODELS,
    SEMANTIC_FORGET,
    SEMANTIC_SWITCH,
    SEMANTIC_SWITCH_CHECK,
    SWITCH_PAGE,
    ask_for_walk,
    on_hold,
)
from sift.slices.semantic.models import (
    HeldBackFile,
    HeldBackFiles,
    IndexRemoved,
    ModelsFetchStarted,
    SemanticAvailable,
    SemanticCoverage,
    SemanticStatus,
    SemanticSwitch,
    SimilarItem,
    SimilarPage,
    SwitchStarted,
)
from sift.slices.semantic.service import SERVICE, HeldBack, SemanticService, SwitchState
from sift.slices.semantic.similar import Tier

log = get_logger(__name__)

router = APIRouter(tags=["semantic"])

#: The most files one page of what holds the switch back names.
HELD_BACK_PAGE = 100


def _service(request: Request) -> SemanticService:
    return part_of(request, SERVICE)


def _off() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Smart Search is off. Turn it on in Settings > Smart Search.",
    )


async def _building(queue: JobQueue) -> int:
    """How many of a Build's tasks are outstanding, by family rather than by job name."""
    unfinished = await queue.unfinished_by_type()
    return sum(
        count for job_type, count in unfinished.items() if family_of(job_type) is Family.IDENTIFY
    )


@router.get("/semantic/status")
async def read_status(
    service: Annotated[SemanticService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    ledger: Annotated[Ledger, Depends(wiring.ledger)],
    request: Request,
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SemanticStatus:
    """What this install can do, and why not when it cannot; answers on every install."""
    async with one_reading():
        readiness = await service.readiness()
        store = weights.store(service.settings)
        waiting = await service.waiting_count(viewer) if readiness.supported else 0
        return SemanticStatus(
            supported=readiness.supported,
            enabled=readiness.enabled,
            ready=readiness.ready,
            family=readiness.family,
            device=readiness.device,
            indexed_frames=await service.indexed_frames(),
            described_files=await service.described_count(viewer),
            counted=waiting is not None,
            waiting_files=waiting or 0,
            unread_files=await service.unread_count() if readiness.ready else 0,
            # Asked of the queue: a stopped run leaves as many files undone as a running one.
            running_jobs=await queue.outstanding(SEMANTIC_DESCRIBE) + await _building(queue),
            problem=readiness.problem,
            why=readiness.why,
            device_checking=readiness.checking,
            described_by_another_model=(
                await service.described_by_others() if readiness.by_another_model else 0
            ),
            installed=sorted(
                weight_id
                for weight_id, weight in weights.CATALOG.items()
                if store.installed(weight)
            ),
            switch=await _switch(service, queue, ledger, request, viewer)
            if readiness.supported
            else None,
        )


async def _switch(
    service: SemanticService,
    queue: JobQueue,
    ledger: Ledger,
    request: Request,
    viewer: Viewer,
) -> SemanticSwitch | None:
    """The switch-over's figures. Its time only before the press, from this device's own pace with
    the new models: one under way is timed by its task's record (`media_jobs.activity_families`)."""
    state = await service.switch_state(viewer)
    if state is None:
        return None
    described, waiting = await _switch_files(state, request)
    low = high = None
    lack = await service.switch_lack()
    left = await service.content.count_lacking_by_kind([lack], kept_only=True)
    prices = ledger.prices()
    # A kind that keeps fewer workers busy takes more of the pass than its worker seconds say.
    found = ledger.fitted(
        Family.SEMANTIC, prices, time_left.PACE_AT_LEAST, SEMANTIC_DESCRIBE_BESIDE
    )
    work = time_left.work(
        {
            (SEMANTIC_DESCRIBE_BESIDE, kind): one.files
            * (frames_each(SEMANTIC_DESCRIBE_BESIDE, (DESCRIBED,), one.lengths) or 1.0)
            for kind, one in left.items()
        },
        prices if found is None else found.prices,
    )
    if work is not None and waiting and not state.under_way:
        pool = wiring.part_or_none(request, wiring.POOL)
        workers = 1 if pool is None else pool.limits.get(SEMANTIC_DESCRIBE, 1)
        rate = ledger.realized(Family.SEMANTIC, prices, time_left.PACE_AT_LEAST)
        low, high = time_left.measured(work, rate, workers)
    # The check too: one queued walks or switches within minutes, so nothing waits for a press.
    running = await queue.outstanding(
        SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH, SEMANTIC_SWITCH_CHECK
    )
    held_off = await on_hold(queue, service)
    stuck = state.under_way and not running and not held_off
    held = await service.held_back_for(viewer) if stuck else HeldBack()
    only = (await _held_back(service, viewer, limit=1)).files if held.tried == 1 else []
    return SemanticSwitch(
        reading=state.reading,
        target=state.target,
        under_way=state.under_way,
        found_first_now=weights.FOUND_FIRST[weights.COMPACT],
        found_first_after=weights.FOUND_FIRST[weights.STANDARD],
        described=described,
        waiting=waiting,
        download_bytes=state.download_bytes,
        disk_bytes=state.disk_bytes,
        seconds_low=low,
        seconds_high=high,
        running_jobs=running,
        clearing=state.clearing,
        held_back=held.tried,
        untried=held.untried,
        gone=held.gone,
        unreadable=held.refused,
        held_back_file=only[0] if only else None,
        held_back_unseen=held.unseen,
        on_hold=held_off,
    )


async def _switch_files(state: SwitchState, request: Request) -> tuple[int, int | None]:
    """The files a switch-over has described and has left: its row's own count on Tasks and
    Activity, of the whole library, so the two screens say the same two numbers."""
    ahead = wiring.part_or_none(request, wiring.WORK_AHEAD) if state.under_way else None
    if ahead is not None:
        counted = await ahead.counted(wait=False)
        left = counted.waiting.get(SEMANTIC_DESCRIBE_BESIDE)
        done = counted.done.get(SEMANTIC_DESCRIBE_BESIDE)
        if counted.known and left is not None and done is not None:
            return done, left
    return state.described, state.waiting


async def _held_back(
    service: SemanticService, viewer: Viewer, *, limit: int, offset: int = 0
) -> HeldBackFiles:
    total, files = await service.held_back_files(viewer, limit=limit, offset=offset)
    return HeldBackFiles(
        total=total, files=[HeldBackFile(id=one, name=name) for one, name in files]
    )


@router.get("/semantic/switch/held-back")
async def read_held_back(
    service: Annotated[SemanticService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = HELD_BACK_PAGE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HeldBackFiles:
    """The files tried with the new models and not described, a page at a time."""
    return await _held_back(service, viewer, limit=limit, offset=offset)


def _no_switch() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This library already uses the new models.",
    )


@router.post("/semantic/switch", dependencies=[Depends(csrf_protect)])
async def start_switch(
    service: Annotated[SemanticService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    ahead: Annotated[WorkAhead, Depends(wiring.work_ahead)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwitchStarted:
    """Begin describing the library with the new models beside the ones it reads; never by itself."""
    if not await service.enabled():
        raise _off()
    chosen = await service.library_set()
    if chosen.beside is None and not await service.begin_switch():
        raise _no_switch()
    ahead.moved_by_hand(SEMANTIC_DESCRIBE_BESIDE)
    job_id = await ask_for_walk(queue, service, requested_by=viewer.id)
    log.info("semantic.switch.requested", job_id=job_id)
    return SwitchStarted(job_id=job_id)


@router.post("/semantic/switch/now", dependencies=[Depends(csrf_protect)])
async def switch_now(
    service: Annotated[SemanticService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    ahead: Annotated[WorkAhead, Depends(wiring.work_ahead)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwitchStarted:
    """Read the new models from now on; files they have not described yet wait for describing."""
    if not await service.switch_now():
        raise _no_switch()
    await queue.cancel_types([SEMANTIC_SWITCH, SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH_CHECK])
    ahead.moved_by_hand(SEMANTIC_DESCRIBE_BESIDE)
    job_id = await queue.enqueue(SEMANTIC_CLEAR, {}, dedupe=True, requested_by=viewer.id)
    return SwitchStarted(job_id=job_id)


@router.delete("/semantic/switch", dependencies=[Depends(csrf_protect)])
async def stop_switch(
    service: Annotated[SemanticService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    ahead: Annotated[WorkAhead, Depends(wiring.work_ahead)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwitchStarted:
    """Stop describing with the new models and remove what they made; the library reads on. The
    files only they described are described with the models read."""
    alone = await service.described_beside_alone()
    if not await service.stop_switch():
        raise _no_switch()
    await queue.cancel_types([SEMANTIC_SWITCH, SEMANTIC_DESCRIBE_BESIDE, SEMANTIC_SWITCH_CHECK])
    ahead.moved_by_hand(SEMANTIC_DESCRIBE_BESIDE)
    for at in range(0, len(alone), SWITCH_PAGE):
        page = [{"asset_id": one} for one in alone[at : at + SWITCH_PAGE]]
        await queue.enqueue_many(SEMANTIC_DESCRIBE, page, dedupe=True, requested_by=viewer.id)
    job_id = await queue.enqueue(SEMANTIC_CLEAR, {}, dedupe=True, requested_by=viewer.id)
    return SwitchStarted(job_id=job_id)


@router.get("/semantic/available")
async def read_available(
    service: Annotated[SemanticService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> SemanticAvailable:
    """If Smart Search can be used, and why not as one word of a closed set.

    The word alone, never `problem`: that sentence names this machine's hardware, an admin's."""
    readiness = await service.readiness()
    return SemanticAvailable(available=readiness.ready, why=readiness.why)


@router.post(
    "/semantic/prepare",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def prepare(
    service: Annotated[SemanticService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> None:
    """Begin loading what a search by look reads with, ahead of the first one; never waits."""
    service.prepare_words()


@router.get("/semantic/coverage")
async def read_coverage(
    service: Annotated[SemanticService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> SemanticCoverage:
    """How much of what this user can see has been described, scoped to this viewer."""
    readiness = await service.readiness()
    if not readiness.ready:
        return SemanticCoverage()
    counted = await service.coverage(viewer)
    return SemanticCoverage(described=counted.described, library=counted.library)


@router.post("/semantic/models/fetch", dependencies=[Depends(csrf_protect)])
async def fetch_models(
    service: Annotated[SemanticService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    again: bool = False,
) -> ModelsFetchStarted:
    """Fetch the models this install is set to use, as a job; `again` fetches present files too."""
    if not await service.enabled():
        raise _off()
    newest = [job.id for job in await queue.newest_of(SEMANTIC_FETCH_MODELS, limit=1)]
    live = await queue.unfinished_among(newest)
    job_id = (
        live.pop()
        if live
        else await queue.enqueue(
            SEMANTIC_FETCH_MODELS, {"again": again}, dedupe=True, requested_by=viewer.id
        )
    )
    log.info("semantic.models.requested", job_id=job_id)
    return ModelsFetchStarted(job_id=job_id)


@router.delete("/semantic/index", dependencies=[Depends(csrf_protect)])
async def remove_index(
    service: Annotated[SemanticService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> IndexRemoved:
    """Throw the whole index away, as a job: how many moments go, and the job."""
    removed = await service.indexed_frames()
    job_id = await queue.enqueue(SEMANTIC_FORGET, {}, dedupe=True, requested_by=viewer.id)
    return IndexRemoved(removed_frames=removed, job_id=job_id)


SIMILAR_PAGE = 24


def _nothing_found() -> SimilarPage:
    """One empty answer for an unknown id and an unseen file, so the two cannot be told apart."""
    return SimilarPage(tier=Tier.MATCHES.value)


@router.get("/assets/{asset_id}/similar")
async def find_similar(
    asset_id: str,
    service: Annotated[SemanticService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> SimilarPage:
    """What else looks like this file, ranked among this user's files once `can_view` says yes."""
    if not await access.can_view(viewer, asset_id):
        return _nothing_found()

    found = await service.similar_to(asset_id, asker=viewer)
    if not found.neighbours:
        return SimilarPage(tier=found.tier.value)

    ids = [candidate for candidate, _ in found.neighbours]
    page = await access.visible_assets(
        viewer,
        limit=SIMILAR_PAGE,
        offset=0,
        asset_filter=AssetFilter(where=Where("assets", tuple(ids)), neighbours=found.neighbours),
        sort=SIMILARITY,
    )
    return SimilarPage(
        tier=found.tier.value,
        items=[
            SimilarItem(
                id=view.asset.id,
                media_type=view.asset.media_type,
                width=view.asset.width,
                height=view.asset.height,
                duration_ms=view.asset.duration_ms,
                art=view.art_version,
                unreachable=view.unreachable,
            )
            for view in page.items
            # A concealed file is not offered as a lookalike while this user's Hidden is shut.
            if not (view.concealed and not viewer.show_hidden)
        ],
    )
