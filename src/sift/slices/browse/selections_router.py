# SPDX-License-Identifier: AGPL-3.0-or-later
"""Selecting everything a wall matches: made here from the wall's own query, and kept by Sift."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.history_feed import press_of
from sift.kernel.access.job_lines import lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.db import Database
from sift.kernel.http import IN_WORDS
from sift.kernel.jobs import TERMINAL_STATES, Job, WorkerPool
from sift.kernel.seams import FilterEngine
from sift.kernel.selections import SELECTIONS, UNDO, Kept, Selections
from sift.kernel.selections.store import LIST_FILES, Lister
from sift.kernel.wire import MayQuoteAPath, UndoPoint, Wire
from sift.kernel.wiring import FILTER_ENGINE, part_of, part_or_none
from sift.slices.auth import csrf_protect, current_viewer
from sift.slices.browse.service import SERVICE, BrowseService
from sift.slices.browse.wall_question import WallQuestion, searches_by_meaning

router = APIRouter(tags=["browse"])

NOTHING_HERE = "There are no files here to select."

#: The longest name of a wall: a page's address and what is open on it.
WALL_LENGTH = 200


class SelectionTask(Wire):
    """A task that acts on a selection, or has."""

    job_id: str
    title: str
    state: str
    progress: float
    #: How far it is while it runs, and what it did once it has ended.
    note: MayQuoteAPath | None = None
    #: How what it did is taken back, once it has ended: History's own Undo of it, where it has one.
    undo: UndoPoint | None = None


class SelectionView(Wire):
    """A selection Sift keeps: how many files are in it, and what is happening to them."""

    id: str
    files: int
    #: How many of them were in this User's Hidden as it was made, for the way back a menu offers
    #: beside Hide. None while Hidden is locked, and on a later read.
    hidden: int | None = None
    #: `listing` while its files are still being written down: an action may be pressed and waits
    #: for them. `failed` where they could not be listed: the files are selected again.
    state: Literal["listing", "ready", "failed"]
    task: SelectionTask | None = None


def lister(service: BrowseService, engine: FilterEngine) -> Lister:
    """What reads a kept question's files: the wall's own query, asked again for its viewer."""

    async def listed(viewer: Viewer, question: Mapping[str, Any]) -> Sequence[str]:
        asked = WallQuestion.kept(question)
        asset_filter = await asked.filter_for(engine, viewer)
        return await service.every_file(viewer, asset_filter, hidden_only=asked.hidden)

    return listed


def _selections(request: Request) -> Selections:
    return part_of(request, SELECTIONS)


def _service(request: Request) -> BrowseService:
    return part_of(request, SERVICE)


def _filters(request: Request) -> FilterEngine:
    return part_of(request, FILTER_ENGINE)


async def _undo_of(job: Job, database: Database, viewer: Viewer) -> UndoPoint | None:
    """History's own Undo of what a task did, or None. A move's is its line's, offered only where
    that line is this task's files and no others: a line folds what one person moved to one folder
    within a minute, and parts where a file took longer."""
    kept = job.payload.get(UNDO)
    if job.state not in TERMINAL_STATES or not isinstance(kept, dict):
        return None
    if kept["kind"] == "press" and kept["of"] != len(await press_of(database, viewer, kept["id"])):
        return None
    return UndoPoint(kind=kept["kind"], id=kept["id"])


def _pool(request: Request) -> WorkerPool | None:
    return part_or_none(request, wiring.POOL)


async def _view(
    kept: Kept,
    selections: Selections,
    access: Repository,
    database: Database,
    viewer: Viewer,
    *,
    asked: str | None = None,
    pool: WorkerPool | None = None,
) -> SelectionView:
    job = await selections.task_of(kept, asked)
    task = None
    if job is not None and job.type != LIST_FILES:
        lines = (await lines_for(database, access, viewer, {job.id: job.payload})).get(job.id)
        note = job.note
        if lines is not None and lines.note and job.state in TERMINAL_STATES:
            note = text_of(lines.note)
        task = SelectionTask(
            job_id=job.id,
            title=await selections.title_for(viewer, kept, job),
            state=str(job.state if pool is None else await pool.holding.state_of(job)),
            progress=job.progress,
            note=note or None,
            undo=await _undo_of(job, database, viewer),
        )
    state: Literal["listing", "ready", "failed"] = "ready" if kept.listed else "listing"
    if await selections.couldnt_list(kept):
        state = "failed"
    return SelectionView(id=kept.id, files=kept.files, state=state, task=task)


@router.post(
    "/selections", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)]
)
async def select_everything(
    request: Request,
    selections: Annotated[Selections, Depends(_selections)],
    service: Annotated[BrowseService, Depends(_service)],
    engine: Annotated[FilterEngine, Depends(_filters)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    #: Which wall this is and in which tab, in the client's own words: one selection is kept a wall.
    wall: Annotated[str, Query(max_length=WALL_LENGTH)] = "",
    hidden: Annotated[bool, Query()] = False,
    username: Annotated[str | None, Query()] = None,
    sort: Annotated[str | None, Query()] = None,
    meaning: Annotated[bool | None, Query()] = None,
) -> SelectionView:
    """Select every file the wall with this query shows, whichever page each is on. The query is
    the one `GET /assets` takes; the page and the order in it change nothing."""
    asked = WallQuestion(
        query=request.url.query,
        hidden=hidden,
        username=username,
        by_meaning=searches_by_meaning(meaning, sort),
    )
    page = await service.page(
        viewer,
        limit=1,
        offset=0,
        hidden_only=hidden,
        asset_filter=await asked.filter_for(engine, viewer),
    )
    if page.total == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, NOTHING_HERE, headers=IN_WORDS)
    in_hidden = None
    if hidden:
        in_hidden = page.total
    elif viewer.show_hidden:
        only = await service.page(
            viewer,
            limit=1,
            offset=0,
            hidden_only=True,
            asset_filter=await asked.filter_for(engine, viewer),
        )
        in_hidden = only.total
    kept = await selections.make(viewer, asked.as_kept(), wall=wall, files=page.total)
    view = await _view(kept, selections, access, database, viewer)
    return view.model_copy(update={"hidden": in_hidden})


@router.get("/selections/{selection_id}")
async def read_selection(
    selection_id: str,
    selections: Annotated[Selections, Depends(_selections)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    pool: Annotated[WorkerPool | None, Depends(_pool)],
    #: One task that was given it, by id; left out, the last one that was.
    task: Annotated[str | None, Query(max_length=64)] = None,
) -> SelectionView:
    """A selection of this User's own, and how far the task acting on it is."""
    kept = await selections.of(viewer, selection_id)
    return await _view(kept, selections, access, database, viewer, asked=task, pool=pool)


@router.delete(
    "/selections/{selection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def clear_selection(
    selection_id: str,
    selections: Annotated[Selections, Depends(_selections)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """Clear a selection of this User's own. A task already at it carries on to its end."""
    await selections.drop(viewer, selection_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
