# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Jobs dashboard's endpoints: admin-only, enforced here, since the queue is a picture of
somebody's library. Live because the shared live connection says when the queue moved."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import partial
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import Field

from sift.kernel import attention, device_load, wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.granted import folder_of_root
from sift.kernel.access.job_lines import RowLines, lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.attention import stepping_back, turbo_mode
from sift.kernel.content import ContentStore
from sift.kernel.content.dashboard_names import names_for_assets, names_for_roots
from sift.kernel.content.library import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    Job,
    JobPage,
    JobQueue,
    JobState,
    LaterFor,
    WorkAhead,
    WorkerPool,
    by_itself_job_types,
    later_for,
    registered_job_names,
    unlisted_job_types,
    waits_for_password,
)
from sift.kernel.jobs.failure_words import (
    in_one_line,
    tools_words,
)
from sift.kernel.jobs.families import BACKGROUND, LONG_PASSES, Family, products_of
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.queue_enqueue import PRESS
from sift.kernel.jobs.switchboard import NOTHING_HELD, QuietHold, one_reading
from sift.kernel.jobs.task_state import (
    Refused,
    with_refused,
)
from sift.kernel.log import JobCost, costing, get_logger
from sift.kernel.sampling import PREVIEW_SHAPE_SETTING, preview_shape
from sift.kernel.seams import SettingsSeam
from sift.kernel.wire import Wire, details_on, pieces_of
from sift.kernel.wiring import ACCESS, DATABASE, LEDGER, LIBRARY, part_or_none
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.media_jobs import pooled
from sift.slices.media_jobs.activity_families import (
    LATER_WORDS,
    Away,
    later_of,
)
from sift.slices.media_jobs.activity_wire import Chore as Chore
from sift.slices.media_jobs.activity_wire import FailureLine as FailureLine
from sift.slices.media_jobs.activity_wire import Importing as Importing
from sift.slices.media_jobs.activity_wire import JobsPage as JobsPage
from sift.slices.media_jobs.activity_wire import JobView as JobView
from sift.slices.media_jobs.activity_wire import KindOfWork as KindOfWork
from sift.slices.media_jobs.activity_wire import Later as Later
from sift.slices.media_jobs.activity_wire import NamedFolder as NamedFolder
from sift.slices.media_jobs.activity_wire import NamedTask as NamedTask
from sift.slices.media_jobs.activity_wire import PartOfWork as PartOfWork
from sift.slices.media_jobs.activity_wire import PassView as PassView
from sift.slices.media_jobs.activity_wire import RowNames as RowNames
from sift.slices.media_jobs.activity_wire import RunsLeft as RunsLeft
from sift.slices.media_jobs.activity_wire import StepsOfJob as StepsOfJob
from sift.slices.media_jobs.activity_wire import StepSummary as StepSummary
from sift.slices.media_jobs.activity_wire import Stopped as Stopped
from sift.slices.media_jobs.folds import fold_tops
from sift.slices.media_jobs.jobs import REBUILD_PREVIEWS, REBUILD_THUMBNAILS, preview_recipe
from sift.slices.media_jobs.reading import _timed, files_importing, read_the_tasks
from sift.slices.media_jobs.router_controls import controls, held_views

log = get_logger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _database(request: Request) -> Database | None:
    """The database, or None in a test built without one: its rows then name no file."""
    return part_or_none(request, DATABASE)


def _access(request: Request) -> Repository | None:
    """Who may be shown what, or None in a test that builds routes without it. No file is then
    named at all: a name is only ever handed out once it is known the vault is not holding it."""
    return part_or_none(request, ACCESS)


class _Shown:
    """Which files the viewer may be shown by name: seen by them, and not held in their vault."""

    def __init__(self, access: Repository | None, viewer: Viewer) -> None:
        self._access = access
        self._viewer = viewer

    async def of(self, asset_ids: Sequence[str]) -> set[str]:
        if self._access is None or not asset_ids:
            return set()
        standing = await self._access.standing_of(self._viewer, asset_ids)
        return {asset_id for asset_id, concealed in standing.items() if not concealed}

    async def lines(self, database: Database | None, jobs: Sequence[Job]) -> dict[str, RowLines]:
        """What each of these rows names, for this viewer."""
        return await lines_for(
            database, self._access, self._viewer, {job.id: job.payload for job in jobs}
        )


def _library(request: Request) -> LibraryStore | None:
    """The library folders, or None in a test that builds routes without them: no share is named."""
    return part_or_none(request, LIBRARY)


def _ledger(request: Request) -> Ledger | None:
    """The ledger, or None in a test that builds routes without one: the families are still
    drawn, with no estimate beside them."""
    return part_or_none(request, LEDGER)


def _pool(request: Request) -> WorkerPool | None:
    """The worker pool, or None in a test without one: what a family can occupy, which the estimate
    divides by."""
    return part_or_none(request, wiring.POOL)


def _refused(request: Request) -> Refused | None:
    """The files each product gave up on, or None in a test built without the products."""
    return part_or_none(request, wiring.REFUSED)


#: What a row of a type this version has no handler for is called: work an older release did.
OLDER_TASK = "Task from an older version"


def _named(job_type: str) -> str:
    """What a row is called: its handler's declared name, or `OLDER_TASK` where none claims it."""
    return registered_job_names().get(job_type, OLDER_TASK)


def _name_of(job: Job) -> str:
    """What this row is called. A press over some files is named in the press's own words
    (`enqueue_many`'s title)."""
    return str(job.payload.get("title") or _named(job.type))


def _later(job: Job, quiet: QuietHold) -> Later | None:
    """When a queued row starts and what it waits for, where its moment is still ahead: its own, or
    the hour quiet hours begin where they hold it past that."""
    if job.state is not JobState.QUEUED:
        return None
    opens = quiet.until(job.type, job.timing)
    if opens is not None and opens >= max(time.time(), job.run_after or 0):
        why = LaterFor.QUIET_HOURS
        return Later(at=opens, why=why, said=LATER_WORDS[why])
    if job.run_after is None or job.run_after <= time.time():
        return None
    why = later_for(job.type, words=job.error, scheduled=job.payload.get("scheduled") is True)
    return later_of([Away(job.error or "", None, job.run_after, why)])


def _view(
    job: Job,
    subject: str | None,
    subject_id: str | None = None,
    position: int | None = None,
    steps: StepSummary | None = None,
    lines: RowLines | None = None,
    quiet: QuietHold = NOTHING_HELD,
) -> JobView:
    said = lines or RowLines()
    # A line kept with nothing in it for this reader is that, and not the row's own words.
    error = (text_of(said.error) if said.error else job.error) or None
    if steps is not None and steps.failure is not None and steps.count == 0:
        # The failure is this row's own, so it says no more than the row's own line does.
        own = steps.failure.model_copy(update={"reason": in_one_line(error)}) if error else None
        steps = steps.model_copy(update={"failure": own})
    return JobView(
        id=job.id,
        parent_id=job.parent_id,
        type=job.type,
        name=text_of(said.title) or _name_of(job),
        subject=subject,
        subject_id=subject_id,
        state=job.state,
        progress=job.progress,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        # Already scrubbed on the way in: the queue stores what the redactor let through.
        error=tools_words(error) if error else None,
        # Scrubbed on the way in, like the error beside it.
        note=(text_of(said.note) if said.note else job.note) or None,
        run_after=job.run_after,
        position=position,
        created_at=job.created_at,
        updated_at=job.updated_at,
        steps=steps,
        waits_for_password=job.state is JobState.BLOCKED and waits_for_password(job.error),
        reason=in_one_line(error) if job.state is JobState.FAILED and error else None,
        ending=job.ending,
        later=_later(job, quiet),
        names=None
        if lines is None
        else RowNames(
            title=pieces_of(lines.title),
            note=pieces_of(lines.note) if text_of(lines.note) else [],
            reason=pieces_of(lines.error) if text_of(lines.error) else [],
            which=details_on(lines.which),
        ),
    )


#: The payload keys naming what a job is about, in order; with none it is whole-library work.
_ASSET_KEY = "asset_id"
_ROOT_KEY = "root_id"


def _subject_assets(jobs: Sequence[Job]) -> dict[str, str]:
    """The file each job is about, keyed by job id. Only jobs about one file are in it."""
    return {
        job.id: (job.payload or {})[_ASSET_KEY]
        for job in jobs
        if isinstance((job.payload or {}).get(_ASSET_KEY), str) and job.type != PRESS
    }


async def _subjects(
    database: Database | None, jobs: Sequence[Job], shown: _Shown
) -> dict[str, str]:
    """The name of the thing each job is about, by job id, in two lookups for the page; a file gone
    since is left out."""
    if database is None:
        return {}

    assets: dict[str, list[str]] = {}
    roots: dict[str, list[str]] = {}
    for job in jobs:
        payload = job.payload or {}
        if isinstance(payload.get(_ASSET_KEY), str):
            assets.setdefault(payload[_ASSET_KEY], []).append(job.id)
        elif isinstance(payload.get(_ROOT_KEY), str):
            roots.setdefault(payload[_ROOT_KEY], []).append(job.id)

    visible = await shown.of(sorted(assets))
    assets = {asset_id: jobs_of for asset_id, jobs_of in assets.items() if asset_id in visible}
    named: dict[str, str] = {}
    for ids, lookup in ((assets, names_for_assets), (roots, names_for_roots)):
        if not ids:
            continue
        for identifier, name in (await lookup(database, list(ids))).items():
            for job_id in ids[identifier]:
                named[job_id] = name
    return named


async def _importing(
    database: Database | None, shown: _Shown, files: int, one: str | None
) -> Importing:
    """The files on their way in, the one there is by name where this user may be shown it."""
    if one is None or database is None or one not in await shown.of([one]):
        return Importing(files=files)
    name = (await names_for_assets(database, [one])).get(one)
    return Importing(files=files, asset_id=None if name is None else one, name=name)


async def _task_named(
    database: Database | None, job: Job | None, shown: _Shown
) -> NamedTask | None:
    """The one task a press or a count was about, naming its file only where the viewer sees it."""
    if job is None:
        return None
    subject = (await _subjects(database, [job], shown)).get(job.id)
    if subject is None:
        return NamedTask(name=_name_of(job))
    kind: Literal["asset", "folder"] = "asset"
    subject_id = _subject_assets([job]).get(job.id)
    if subject_id is None and database is not None:
        folder = await folder_of_root(database, str(job.payload[_ROOT_KEY]))
        kind, subject_id = "folder", None if folder is None else folder[0]
    return NamedTask(name=_name_of(job), subject=subject, subject_kind=kind, subject_id=subject_id)


async def _about_the_rows(
    queue: JobQueue,
    database: Database | None,
    jobs: Sequence[Job],
    shown: _Shown,
    *,
    fold: bool,
) -> tuple[dict[str, str], dict[str, str], dict[str, StepSummary]]:
    """What the page's rows are about: the names, the files to link to, and each family's fold."""
    subjects = await _subjects(database, jobs, shown)
    # Only for a subject that resolved: a link to a file since gone is worse than a plain name.
    assets = {
        job_id: asset_id for job_id, asset_id in _subject_assets(jobs).items() if job_id in subjects
    }
    folded = (
        await fold_tops(queue, database, jobs, subjects, assets, shown.of, _named) if fold else {}
    )
    return subjects, assets, folded


async def _row_counts(
    queue: JobQueue, listed: dict[str, dict[str, int]], quiet: list[str]
) -> dict[str, int]:
    """Each state's number of rows, as the list draws them."""
    counts: dict[str, int] = {}
    for states in listed.values():
        # Not `state`: the page's own filter, which these tallies must not depend on.
        for named, how_many in states.items():
            counts[named] = counts.get(named, 0) + how_many
    # Less the quiet rows the list leaves out, so each state's number counts the rows its list
    # draws. Only on the unnarrowed view: a chosen kind reads its own tally (`by_type`).
    for named, how_many in (await queue.quiet_by_state(quiet)).items():
        counts[named] = counts.get(named, 0) - how_many
    return counts


def _views(
    jobs: Sequence[Job],
    subjects: Mapping[str, str],
    assets: Mapping[str, str],
    places: Mapping[str, int],
    folded: Mapping[str, StepSummary],
    lines: Mapping[str, RowLines],
    quiet: QuietHold,
) -> list[JobView]:
    """The page's rows as the screen draws them."""
    return [
        _view(
            job,
            subjects.get(job.id),
            assets.get(job.id),
            places.get(job.id),
            folded.get(job.id),
            lines.get(job.id),
            quiet,
        )
        for job in jobs
    ]


#: The downloads' kind, written out: a slice never imports another.
_DOWNLOAD = "download"


async def _listed(queue: JobQueue, fold: bool, state: JobState | None, **narrowed: Any) -> JobPage:
    """The queue's rows in this state, or with `fold` the families whose row shows it."""
    if fold:
        return await queue.list(folded=state, tops_only=True, **narrowed)
    return await queue.list(state=state, **narrowed)


def _shows(job: Job, folded: Mapping[str, StepSummary]) -> JobState:
    """The state a listed row shows: its family's, where it is folded."""
    steps = folded.get(job.id)
    return job.state if steps is None else steps.state


async def _one_failed(
    listing: Callable[..., Awaitable[JobPage]],
    page: JobPage,
    folded: Mapping[str, StepSummary],
    tallies: Mapping[str, int],
) -> Job | None:
    """The one failed row where the list holds exactly one, read only where the page lacks it."""
    if tallies.get(JobState.FAILED.value) != 1:
        return None
    here = next((job for job in page.jobs if _shows(job, folded) is JobState.FAILED), None)
    if here is not None:
        return here
    elsewhere = await listing(JobState.FAILED, limit=1, counted=False)
    return next(iter(elsewhere.jobs), None)


#: The states a run is not over in.
_UNFINISHED = (JobState.RUNNING, JobState.PAUSED, JobState.BLOCKED, JobState.QUEUED)


async def _runs_left(
    queue: JobQueue, page: JobPage, pool: WorkerPool | None, *, fold: bool, narrowed: bool
) -> RunsLeft | None:
    """The runs still to finish and how many a pause holds, counted as the folded list counts them;
    none on a read that neither folds nor names a kind."""
    if not fold and not narrowed:
        return None
    upkeep = unlisted_job_types()
    families = page.by_state
    if not fold:
        # The list is narrowed to one kind; the presses over the page still reach every run.
        quiet = sorted((by_itself_job_types() | BACKGROUND) - upkeep)
        listed = await queue.list(tops_only=True, leaving_out=sorted(upkeep), quiet=quiet, limit=1)
        families = listed.by_state
    unfinished = sum(families.get(state.value, 0) for state in _UNFINISHED)
    if pool is None or unfinished == 0:
        return RunsLeft(unfinished=unfinished, paused=0)
    if pool.holding.held_all:
        return RunsLeft(unfinished=unfinished, paused=unfinished)
    held = await queue.held_runs(pool.holding.pause, sorted(upkeep))
    return RunsLeft(unfinished=unfinished, paused=min(held, unfinished))


def _stepping_back_now() -> dict[str, Any]:
    """Whether Sift is stepping back for other work right now, and for what."""
    return {
        "stepping_back": stepping_back(),
        "turbo_mode": turbo_mode(),
        "step_back_share": attention.ATTENTION.share,
        "step_back_for": attention.ATTENTION.cause,
        "step_back_over": device_load.READER.over if attention.ATTENTION.cause == "others" else [],
    }


async def _page(
    queue: JobQueue,
    work_ahead: WorkAhead,
    database: Database | None,
    *,
    ledger: Ledger | None = None,
    pool: WorkerPool | None = None,
    state: JobState | None,
    job_type: str | None,
    parent_id: str | None,
    limit: int,
    offset: int,
    fold: bool = False,
    older: bool = False,
    shown: _Shown,
    library: LibraryStore | None = None,
    refused: Mapping[str, int] | None = None,
) -> JobsPage:
    # Upkeep is never listed unless named; work Sift started by itself only where it failed.
    upkeep = unlisted_job_types()
    unnamed = job_type is None and parent_id is None
    quiet = sorted((by_itself_job_types() | BACKGROUND) - upkeep) if unnamed else []
    # The tasks first: "Runs from older versions" are kinds no handler claims (a press is no kind).
    tasks = await read_the_tasks(queue, work_ahead, ledger, pool, library)
    summary, work, listed = tasks.summary, tasks.work, tasks.listed
    claimed = registered_job_names()
    gone = sorted(kind for kind in summary.states if kind not in {*claimed, *upkeep, PRESS})
    # On a page of families a state is the one a family's row shows (`folded`), never a row's own.
    listing = partial(
        _listed,
        queue,
        fold,
        job_type=job_type,
        parent_id=parent_id,
        leaving_out=sorted(upkeep) if unnamed else (),
        quiet=quiet,
        among=gone if older else None,
    )
    page = await _timed("list", listing(state, limit=limit, offset=offset))
    about = _about_the_rows(queue, database, page.jobs, shown, fold=fold)
    subjects, assets, folded = await _timed("rows", about)
    counts = await _timed("counts", _row_counts(queue, listed, quiet))
    tallies = _tallies(
        families=page.by_state if fold else None,
        rows=counts,
        by_type=summary.states,
        job_type=job_type,
        older=gone if older else None,
        parent_id=parent_id,
    )
    failed = _task_named(database, await _one_failed(listing, page, folded, tallies), shown)
    lines = await _timed("lines", shown.lines(database, page.jobs))
    places = await _timed("places", queue.positions_of(_in_line(page.jobs)))
    quiet_hold = await queue.switchboard.quiet_hold()
    views = _views(page.jobs, subjects, assets, places, folded, lines, quiet_hold)
    return JobsPage(
        jobs=await held_views(views, page.jobs, pool),
        total=page.total,
        counts=counts,
        tallies=tallies,
        runs=await _runs_left(queue, page, pool, fold=fold, narrowed=job_type is not None or older),
        failed_task=await _timed("failed", failed),
        by_type=listed,
        names={kind: claimed[kind] for kind in listed if kind in claimed},
        older=[kind for kind in gone if kind in listed],
        work=work,
        families={
            key: one.view(with_refused(one.record, products_of(Family(key)), refused or {}))
            for key, one in tasks.families.items()
        },
        housekeeping=tasks.chores,
        importing=await _importing(database, shown, *tasks.importing),
        **_stepping_back_now(),
        working=await _timed("working", queue.working([_DOWNLOAD, *upkeep])),
        password_wanted=sum(tasks.sealed.values()),
        paused=pool is not None and pool.holding.held_all,
    )


def _in_line(jobs: Sequence[Job]) -> list[str]:
    """The ids of the rows waiting their turn, whose places in the line the page shows."""
    return [job.id for job in jobs if job.state is JobState.QUEUED]


def _tallies(
    *,
    families: dict[str, int] | None,
    rows: dict[str, int],
    by_type: dict[str, dict[str, int]],
    job_type: str | None,
    older: list[str] | None,
    parent_id: str | None,
) -> dict[str, int]:
    """The numbers above the list, in the universe the list draws (families or rows), `all` their sum,
    never narrowed by the state looked at."""
    if parent_id is not None:
        return {}
    if families is not None:
        tally = dict(families)
    elif job_type is not None:
        tally = dict(by_type.get(job_type, {}))
    elif older is not None:
        tally = {}
        for kind in older:
            for named, how_many in by_type.get(kind, {}).items():
                tally[named] = tally.get(named, 0) + how_many
    else:
        tally = dict(rows)
    shown = {named: how_many for named, how_many in tally.items() if how_many > 0}
    return {**shown, "all": sum(shown.values())}


#: While a run lives and no screen has asked, its rows are priced and said this often.
SAY_EVERY = 15.0
#: What one such saying cost, in its `jobs.said_unasked` line.
_SAID_COST = ("wall_ms", "reads", "read_ms", "writes", "writer_wait_ms", "writer_held_ms")


async def say_while_running(
    queue: JobQueue,
    work_ahead: WorkAhead,
    ledger: Ledger,
    pool: WorkerPool | None,
    library: LibraryStore | None,
    stop: asyncio.Event,
    every: float = SAY_EVERY,
) -> None:
    """The rows of every live run priced and said on their own clock: a run's `ledger.said` lines
    are what its row says, whether or not a screen is open to ask."""
    while True:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), every)
        if stop.is_set():
            return
        running = any(ledger.open_run(family) is not None for family in LONG_PASSES)
        if not running or pooled.said_within(every):
            continue
        cost = JobCost()
        try:
            with costing(cost):
                await _say_now(queue, work_ahead, ledger, pool, library)
            summary = cost.summary()
            log.info("jobs.said_unasked", **{key: summary[key] for key in _SAID_COST})
        except Exception as exc:
            # One failed read must not stop the clock: the next tick reads again.
            log.warning("jobs.said_unasked_failed", error=str(exc))


async def _say_now(
    queue: JobQueue,
    work_ahead: WorkAhead,
    ledger: Ledger,
    pool: WorkerPool | None,
    library: LibraryStore | None,
) -> None:
    """The tasks as the page reads them, for what their rows say; the answer goes nowhere."""
    async with one_reading():
        await read_the_tasks(queue, work_ahead, ledger, pool, library)


@router.get("")
async def list_jobs(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    database: Annotated[Database | None, Depends(_database)],
    work_ahead: Annotated[WorkAhead, Depends(wiring.work_ahead)],
    ledger: Annotated[Ledger | None, Depends(_ledger)],
    pool: Annotated[WorkerPool | None, Depends(_pool)],
    access: Annotated[Repository | None, Depends(_access)],
    library: Annotated[LibraryStore | None, Depends(_library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    refused: Annotated[Refused | None, Depends(_refused)],
    state: JobState | None = None,
    type: str | None = None,
    parent_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
    fold: Annotated[
        bool,
        Query(
            description="Page by FAMILY: only the rows that head one (a download, a scan, anything "
            "with no parent), each carrying `steps`, its family folded. `total` is then families. "
            "Beside `state`, the families whose folded row SHOWS that state (failed if anything in "
            "the family failed): each family is in exactly one, so the tabs add up to All. "
            "Refused beside `parent_id`, whose rows are one family's steps."
        ),
    ] = False,
    older: Annotated[
        bool,
        Query(
            description="Only the rows of the types this version of Sift has no handler for "
            '(`older` on the page): the Type choice\'s one entry for them, "Runs from older versions".'
        ),
    ] = False,
) -> JobsPage:
    """A page of the queue, newest first: of every row, or with `fold`, of every family.

    The bounds are declared, so the schema says them. A folded page filtered by state reads the
    state its family's row shows (`folded_state`), so every family is under one state (`_tallies`).
    """
    if fold and parent_id is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fold pages families and can't be filtered by parent_id",
        )
    async with one_reading():
        return await _page(
            queue,
            work_ahead,
            database,
            ledger=ledger,
            pool=pool,
            state=state,
            job_type=type,
            parent_id=parent_id,
            limit=limit,
            offset=offset,
            fold=fold,
            older=older,
            shown=_Shown(access, viewer),
            library=library,
            refused={} if refused is None else await refused(viewer),
        )


@router.get("/importing")
async def read_importing(
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    database: Annotated[Database | None, Depends(_database)],
    pool: Annotated[WorkerPool | None, Depends(_pool)],
    access: Annotated[Repository | None, Depends(_access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Importing:
    """How many files are being imported: `importing` of the page of tasks without the page, so
    the line over a wall can follow every change the live connection tells of."""
    async with one_reading():
        found = await files_importing(queue, pool)
        return await _importing(database, _Shown(access, viewer), *found)


@router.get("/{job_id}/steps")
async def list_steps(
    job_id: str,
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    database: Annotated[Database | None, Depends(_database)],
    access: Annotated[Repository | None, Depends(_access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StepsOfJob:
    """The steps folded under one top row, however deep, in the order they were handed out.

    404 for a job that is not there and for one that heads no family: neither has steps.
    """
    top = await queue.get(job_id)
    if top is None or top.parent_id is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such task heads a family")
    page = await queue.steps(job_id, limit=limit, offset=offset)
    shown = _Shown(access, viewer)
    subjects = await _subjects(database, page.jobs, shown)
    lines = await shown.lines(database, page.jobs)
    assets = {
        one: asset_id for one, asset_id in _subject_assets(page.jobs).items() if one in subjects
    }
    places = await queue.positions_of([job.id for job in page.jobs if job.state is JobState.QUEUED])
    quiet = await queue.switchboard.quiet_hold()
    return StepsOfJob(
        jobs=[
            _view(
                job,
                subjects.get(job.id),
                assets.get(job.id),
                places.get(job.id),
                lines=lines.get(job.id),
                quiet=quiet,
            )
            for job in page.jobs
        ],
        total=page.total,
        at_least=page.at_least,
    )


@router.post(
    "/{job_id}/retry", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)]
)
async def retry_job(
    job_id: str,
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Put a failed job back in the queue, its attempts reset; 404 for one that is not there or
    cannot be retried."""
    if not await queue.retry(job_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no task to retry")


class TurboModeAsked(Wire):
    """Whether to turn turbo mode on: every task runs although this device is in use."""

    on: bool = Field(
        description="True runs every task although somebody is at the keyboard; false goes back "
        "to eco mode while they are."
    )


class StepBack(Wire):
    """What background work is doing about somebody using the computer, after a press."""

    stepping_back: bool = Field(description="As on the jobs page.")
    turbo_mode: bool = Field(description="As on the jobs page.")
    pressed: bool = Field(
        description="Whether turbo mode is pressed for, whether or not anybody is at the "
        "keyboard now: held until Sift stops or the next press."
    )


@router.post("/turbo-mode", dependencies=[Depends(csrf_protect)])
async def press_turbo_mode(
    body: TurboModeAsked,
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> StepBack:
    """Turn turbo mode on although this device is in use, or go back to eco mode.

    Held in memory, not stored; the press wakes the pool, which takes it within a moment.
    """
    reading = attention.ATTENTION
    reading.press(full=body.on)
    return StepBack(
        stepping_back=reading.holding, turbo_mode=reading.turbo_mode, pressed=reading.pressed
    )


@router.post(
    "/in-use",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(current_viewer), Depends(csrf_protect)],
)
async def in_use() -> Response:
    """A person gave a page of Sift input lately, on any device: background work steps back.

    Sent at most every 20 seconds while there is input, never by an idle page. Only the moment is
    kept, in memory, and nothing is written or logged per beat.
    """
    attention.USED.now()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class Rebuilding(Wire):
    """How many files a rebuild is about, and how many it queued."""

    total: int = Field(description="Files a rebuild would touch, whether or not one was started.")
    queued: int = Field(description="Jobs put in the queue by this request. Zero for a survey.")


@router.get("/rebuild-thumbnails", response_model=Rebuilding)
async def count_rebuildable(
    content: Annotated[ContentStore, Depends(wiring.content)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Rebuilding:
    """How many files a rebuild would touch. Queues nothing, and must not.

    Separate from the run below for the same reason the tidy survey is separate from the tidying:
    this is minutes of the machine on a large library, and a control whose size is only visible
    after it has started is one nobody can use carefully.
    """
    return Rebuilding(total=await content.thumbnailable_count(), queued=0)


async def _current_recipe(hub: SettingsSeam) -> dict[str, int]:
    """What a hover clip built now would be built from: read per request, as it may change."""
    return preview_recipe(preview_shape(str(await hub.get_app(PREVIEW_SHAPE_SETTING))))


@router.get("/rebuild-previews", response_model=Rebuilding)
async def count_rebuildable_previews(
    content: Annotated[ContentStore, Depends(wiring.content)],
    hub: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Rebuilding:
    """How many hover clips are not the shape that is set. Queues nothing, and must not.

    Zero is the ordinary answer and is worth having: it is how the screen can say the library is
    already up to date rather than offering a button whose effect would be nothing.
    """
    total = await content.previews_of_another_recipe_count(await _current_recipe(hub))
    return Rebuilding(total=total, queued=0)


@router.post("/rebuild-previews", response_model=Rebuilding, dependencies=[Depends(csrf_protect)])
async def rebuild_previews(
    content: Annotated[ContentStore, Depends(wiring.content)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    hub: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Rebuilding:
    """Bring every hover clip in the library up to the shape that is set.

    One sweep job that queues an encode per file, asked for once an import stops arriving.
    """
    total = await content.previews_of_another_recipe_count(await _current_recipe(hub))
    if total == 0:
        return Rebuilding(total=0, queued=0)
    await queue.enqueue_when_settled(REBUILD_PREVIEWS, requested_by=viewer.id)
    log.info("previews.rebuild_requested", total=total)
    return Rebuilding(total=total, queued=1)


@router.post("/rebuild-thumbnails", response_model=Rebuilding, dependencies=[Depends(csrf_protect)])
async def rebuild_thumbnails(
    content: Annotated[ContentStore, Depends(wiring.content)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Rebuilding:
    """Make every picture again, for the whole library: a scan never revisits a made one.

    One sweep job that hands out the per-file rows, asked for once an import stops arriving.
    """
    total = await content.thumbnailable_count()
    if total == 0:
        return Rebuilding(total=0, queued=0)
    await queue.enqueue_when_settled(REBUILD_THUMBNAILS, requested_by=viewer.id)
    log.info("thumbnails.rebuild_requested", total=total)
    return Rebuilding(total=total, queued=1)


@router.post(
    "/{job_id}/cancel", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(csrf_protect)]
)
async def cancel_job(
    job_id: str,
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    ledger: Annotated[Ledger | None, Depends(_ledger)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Stop a job, and everything it started.

    Cancelling a parent cancels its children: one file's work is one thing on the screen, so it is
    one thing to call off. A job already running stops at its next checkpoint: the fence on its
    claim means nothing it writes afterwards can land regardless.
    """
    # Told by the queue before the stop commits, so the runs this ends read as stopped by hand.
    canceled = await queue.cancel(
        job_id, on_canceled=None if ledger is None else ledger.stopped_by_hand
    )
    if not canceled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no task to cancel")


# What runs on a clock is `/api/tasks` (`slices/tasks/router.py`), not here.


router.include_router(controls)
