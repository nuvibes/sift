# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tidy's endpoints, admin-only; reading is separate from running, since all of it is permanent."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from sift.kernel import wiring
from sift.kernel.access import MAX_PAGE_SIZE, Repository, Viewer
from sift.kernel.access.sentences_ledger import A_THING
from sift.kernel.db import Connection, Database
from sift.kernel.jobs import JobQueue
from sift.kernel.log import get_logger
from sift.kernel.tidy import (
    Leftovers,
    Listed,
    Resources,
    Tidying,
    build_all,
    current,
    is_stale,
    job_of,
    names_of,
    remember_survey,
    survey_all,
)
from sift.kernel.wire import HistoryLink
from sift.kernel.wiring import DATABASE, SETTINGS, SETTINGS_HUB, part_of
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.tidy.jobs import TIDY_SURVEY
from sift.slices.tidy.models import (
    LeftoverFiles,
    LeftoverPlaceView,
    LeftoversView,
    OptimizeResult,
    SurveyStarted,
    TidyResult,
    TidyView,
)

log = get_logger(__name__)

router = APIRouter(tags=["tidy"])


def _resources(request: Request) -> Resources:
    database = part_of(request, DATABASE)
    settings = part_of(request, SETTINGS)
    return Resources(
        database=database, settings=settings, preferences=part_of(request, SETTINGS_HUB)
    )


async def _views(resources: Resources, queue: JobQueue) -> list[LeftoversView]:
    found = []
    listed = {one.name for one in build_all(resources) if isinstance(one, Listed)}
    for one in await survey_all(resources):
        job = job_of(one.name)
        running = job is not None and await queue.is_live(job, {})
        found.append(_view(one, running=running, listed=one.name in listed))
    return found


def _view(leftovers: Leftovers, *, running: bool, listed: bool) -> LeftoversView:
    return LeftoversView(
        name=leftovers.name,
        title=leftovers.title,
        detail=leftovers.detail,
        lost=leftovers.lost,
        noun=leftovers.noun,
        nouns=leftovers.nouns,
        count=leftovers.count,
        frees_bytes=leftovers.frees_bytes,
        surveyed_at=leftovers.surveyed_at,
        stale=is_stale(leftovers),
        places=[
            LeftoverPlaceView(name=one.name, count=one.count, folder_id=one.folder_id)
            for one in leftovers.places
        ],
        running=running,
        job=job_of(leftovers.name),
        listed=listed,
    )


async def _surveying(queue: JobQueue) -> bool:
    return await queue.is_live(TIDY_SURVEY, {})


@router.get("/tidy", response_model=TidyView)
async def survey(
    request: Request,
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> TidyView:
    """What has built up, the disk counts from the last survey. Removes nothing, and must not."""
    return TidyView(
        leftovers=await _views(_resources(request), queue), surveying=await _surveying(queue)
    )


#: The most ids one request looks through for files it may name: past them it answers with what it
#: has and where to go on from.
MOST_LOOKED_AT = 5_000


@router.get("/tidy/{name}/files")
async def leftover_files(
    name: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    admin: Annotated[Viewer, Depends(require_admin)],
    after: str = "",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> LeftoverFiles:
    """The files one tidying would delete, a page at a time, by name. Removes nothing."""
    resources = _resources(request)
    chosen = _named(resources, name)
    if not isinstance(chosen, Listed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There's nothing by that name to list.")
    if not chosen.hidden_known and not admin.show_hidden:
        return LeftoverFiles(files=[], needs_unlock=True)
    shown: list[str] = []
    looked = 0
    going = True
    while going and len(shown) < limit and looked < MOST_LOOKED_AT:
        page = await chosen.files(after, limit - len(shown))
        standing = await access.standing_of(admin, page)
        shown += [one for one in page if admin.show_hidden or standing.get(one) is False]
        looked += len(page)
        going = bool(page)
        after = page[-1] if page else after
    names = await names_of(resources, shown)
    return LeftoverFiles(
        files=[
            HistoryLink(
                kind="asset",
                id=one,
                name=names.get(one) or A_THING["asset"],
                gone=not chosen.opens,
            )
            for one in shown
        ],
        next=after if going else None,
        unlisted=looked - len(shown),
    )


def _named(resources: Resources, name: str) -> Tidying:
    chosen = next((tidying for tidying in build_all(resources) if tidying.name == name), None)
    if chosen is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There's nothing by that name to clean up.")
    return chosen


@router.post("/tidy/survey", response_model=SurveyStarted, dependencies=[Depends(csrf_protect)])
async def start_survey(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    admin: Annotated[Viewer, Depends(require_admin)],
) -> SurveyStarted:
    """Count what the costly tidyings would remove, in the background, one survey at a time."""
    if await _surveying(queue):
        return SurveyStarted(queued=False)
    await queue.enqueue(TIDY_SURVEY, {}, dedupe=True, requested_by=admin.id)
    return SurveyStarted(queued=True)


@router.post("/tidy/{name}", response_model=TidyResult)
async def run(
    name: str,
    request: Request,
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    admin: Annotated[Viewer, Depends(require_admin)],
    _csrf: Annotated[None, Depends(csrf_protect)],
) -> TidyResult:
    """Run one tidying by name: each is permanent, so one press is never several decisions."""
    resources = _resources(request)
    chosen = _named(resources, name)
    if is_stale(await current(resources, chosen)):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That count is too old to delete from. Press Count now, then try again.",
        )
    job = job_of(name)
    removed = 0
    if job is not None:
        await queue.enqueue(job, {}, dedupe=True, requested_by=admin.id)
    else:
        removed = await chosen.run()
        if chosen.costly:
            await remember_survey(resources, chosen)
    return TidyResult(
        removed=removed,
        queued=job is not None,
        leftovers=await _views(resources, queue),
        surveying=await _surveying(queue),
    )


# --- settling the database down ------------------------------------------------------------

#: The waits before each offer of the fold: a read under way refuses it, and every connection's
#: first read after the refresh is a long one, since it parses the schema again.
FOLD_OFFERED_AFTER = (0.0, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6)


@router.post("/tidy/database/optimize", response_model=OptimizeResult)
async def optimize_database(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
    _csrf: Annotated[None, Depends(csrf_protect)],
) -> OptimizeResult:
    """Refresh statistics, merge the search segments, then fold the log back in; never VACUUM."""
    database = part_of(request, DATABASE)
    was = await asyncio.to_thread(_file_size, database)
    # Not VACUUM: it locks the file for its whole run, so Sift would appear frozen.
    # Never nested: `write()` is not reentrant, and the checkpoint is refused in a transaction.
    # The log goes LAST, since the rebuilt index lands in it as a whole copy.
    await database.refresh_statistics(reason="tidy", every_table=True, force=True)
    async with database.write() as connection:
        await _optimize_search(connection)
    await _fold_the_log(database)
    now = await asyncio.to_thread(_file_size, database)
    log.info("tidy.optimized", was_bytes=was, now_bytes=now)
    return OptimizeResult(was_bytes=was, now_bytes=now, freed_bytes=max(0, was - now))


async def _fold_the_log(database: Database) -> None:
    """Fold the log back once no read refuses it; past the last offer it is left to the timer."""
    for pause in FOLD_OFFERED_AFTER:
        await asyncio.sleep(pause)
        folded, _pages = await database.fold_the_log_back()
        if folded:
            return


async def _optimize_search(connection: Connection) -> None:
    """Fold the full-text index into fewer segments; an install can boot before it exists."""
    try:
        await connection.execute("INSERT INTO assets_fts(assets_fts) VALUES ('optimize')")
    except Exception as exc:  # any refusal means there is no index to fold
        log.info("tidy.search_index_not_optimized", reason=str(exc))


def _file_size(database: Database) -> int:
    """How much disk the database takes, the write-ahead log included, since it is what grows."""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            total += database.path.with_name(database.path.name + suffix).stat().st_size
        except OSError:
            continue
    return total
