# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a task finds where its file left the library or moved while it waited or ran."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections import Counter, deque
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Database, Row, in_clause
from sift.kernel.forgetting import register_folder_forgetting, register_forgetting
from sift.kernel.jobs.queue_enqueue import _WEIGHT_LEFT, PRESS, _lighter
from sift.kernel.jobs.queue_rows import (
    Ended,
    Ending,
    Job,
    JobBlocked,
    JobCanceled,
    JobHeld,
    JobPaused,
    NoLongerApplies,
    _fetch,
)
from sift.kernel.jobs.registry import folder_job_types, held_for, outliving_job_types
from sift.kernel.lanes import GaveWay, StoppedAnswering
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path

if TYPE_CHECKING:
    from sift.kernel.content import ContentStore, Location

log = get_logger("sift.kernel.jobs.queue")

#: What a task about a file that has left the library says.
NOT_IN_THE_LIBRARY = "The file is no longer in your library, so this task had nothing to work on."

#: What one says whose file is not on its disk any more, though Sift still lists it.
NOT_ON_ITS_DISK = (
    "The file is no longer where Sift last saw it, so this task had nothing to work on."
)

#: How many tasks one write lets go of.
LET_GO_TOGETHER = 500

# The live states word for word, so the live rows' index by file (`ix_jobs_live_asset`) serves it.
# `_LET_GO` leaves the running ones, which end by themselves, finding no file.
_WAITING_FOR = """
SELECT id FROM jobs INDEXED BY ix_jobs_live_asset
 WHERE json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))
   AND state IN ('queued', 'running', 'blocked', 'paused')
   AND type NOT IN (SELECT value FROM json_each(?))
"""

# The waiting tasks about a file, and which.
_WAITING_FOR_FILES = """
SELECT id, json_extract(payload, '$.asset_id') AS asset_id FROM jobs INDEXED BY ix_jobs_live_asset
 WHERE json_extract(payload, '$.asset_id') IS NOT NULL
   AND state IN ('queued', 'running', 'blocked', 'paused')
   AND state <> 'running'
   AND type NOT IN (SELECT value FROM json_each(?))
"""

# The walks waiting for a library folder, and the folder inside it each names. One that began has a
# plan and files it took in: it is left to end by itself, finding no folder.
_WAITING_WALKS = """
SELECT id, json_extract(payload, '$.root_id') AS root, json_extract(payload, '$.folder_id') AS folder
  FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND state IN ('queued', 'blocked', 'paused')
   AND NOT EXISTS (SELECT 1 FROM job_plan p WHERE p.job_id = jobs.id)
"""

# Removed rather than canceled: a canceled row says a person stopped it, and Retry brings it back.
# Never one with steps of its own, which the cascade would take while they run.
_LET_GO = """
DELETE FROM jobs
 WHERE id IN (?*)
   AND state IN ('queued', 'blocked', 'paused')
   AND NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = jobs.id)
RETURNING root_id, payload
"""

_TOPS = "SELECT id, payload FROM jobs WHERE id IN (?*)"

_FORGET_EMPTY_PRESSES = """
DELETE FROM jobs
 WHERE id IN (?*) AND type = ?
   AND NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = jobs.id)
"""


#: The files whose copies a delete is taking off the disk in this process now, by id: gone from the
#: disk a moment before Sift forgets them.
_BEING_DELETED: Counter[str] = Counter()


@contextmanager
def being_deleted(asset_ids: Iterable[str]) -> Iterator[None]:
    """While a delete takes these files off the disk and forgets them: a task about one of them
    that finds no file has nothing left to work on, and didn't fail."""
    these = list(asset_ids)
    _BEING_DELETED.update(these)
    try:
        yield
    finally:
        _BEING_DELETED.subtract(these)
        for one in these:
            if _BEING_DELETED[one] <= 0:
                del _BEING_DELETED[one]


#: The files and folders this process is moving on their disk now, by library folder and path: at
#: their new place a moment before the library says so.
_BEING_MOVED: Counter[tuple[str, str]] = Counter()


@contextmanager
def being_moved(root_id: str, rel_path: str) -> Iterator[Callable[[], None]]:
    """While a file or folder leaves this path and the library is told where it went: no task opens
    a file under it, and calling what this yields stops the tasks that have one open. Each starts
    again once the move is over (`held_if_moved`)."""
    _BEING_MOVED[root_id, rel_path] += 1
    try:
        yield partial(_let_go_of_path, root_id, rel_path)
    finally:
        _BEING_MOVED[root_id, rel_path] -= 1
        if _BEING_MOVED[root_id, rel_path] <= 0:
            del _BEING_MOVED[root_id, rel_path]


def on_its_way(root_id: str, rel_path: str) -> bool:
    """Whether this path, or a folder above it, is being moved on its disk now."""
    return any(root_id == root and _under(rel_path, moving) for root, moving in _BEING_MOVED)


def _under(rel_path: str, path: str) -> bool:
    return f"{rel_path}/".startswith(f"{path}/")


#: What a task says that starts again because its file moved, and when it does.
MOVED_MEANWHILE = "The file moved while the task was running, so the task starts again."
_MOVED_WAIT = 1.0


@dataclass(eq=False, slots=True)
class _Reading:
    """One task's run: the file it is about, and where it was told its latest files are."""

    asset_id: object
    runner: asyncio.Task[object] | None
    places: deque[Location] = field(default_factory=lambda: deque(maxlen=64))
    #: A move stopped it.
    stopped: bool = False


_FOUND_AT: ContextVar[_Reading | None] = ContextVar("found_at", default=None)

#: The runs going on in this process now.
_READINGS: set[_Reading] = set()


def found_at(location: Location) -> None:
    """The running task is about to read the file here. One about a file that is on its way to
    another path is held instead."""
    reading = _FOUND_AT.get()
    if reading is None:
        return
    if location.asset_id == reading.asset_id and _moving(location):
        raise JobHeld(MOVED_MEANWHILE, retry_in=_MOVED_WAIT)
    reading.places.append(location)


def _let_go_of_path(root_id: str, rel_path: str) -> None:
    """Stop the tasks that read their file under this path, but for the one asking."""
    asking = asyncio.current_task()
    for one in _READINGS:
        if one.stopped or one.runner is None or one.runner is asking:
            continue
        if any(
            place.asset_id == one.asset_id
            and place.root_id == root_id
            and _under(_on_disk(place), rel_path)
            for place in one.places
        ):
            one.stopped = True
            one.runner.cancel()


@asynccontextmanager
async def held_if_moved(content: ContentStore | None, job: Job) -> AsyncIterator[None]:
    """A task's run. One about a file that is at another path by now than where the task read it, or
    on its way to one, or that a move stopped, does not fail: it is held a moment and runs again
    from there."""
    asset_id = job.payload.get("asset_id")
    reading = _Reading(asset_id, asyncio.current_task())
    token = _FOUND_AT.set(reading)
    _READINGS.add(reading)
    try:
        yield
    except asyncio.CancelledError as stopped:
        # Stopped by a move alone, not by a person or the pool as well.
        if not reading.stopped or reading.runner is None or reading.runner.uncancel() > 0:
            raise
        log.info("job.stopped_for_a_move", job_id=job.id)
        raise JobHeld(MOVED_MEANWHILE, retry_in=_MOVED_WAIT) from stopped
    except Exception as error:
        if content is not None and not _ends_otherwise(error):
            here = [one for one in reading.places if one.asset_id == asset_id]
            if await _moved_from(content, here):
                log.info("job.file_moved_meanwhile", job_id=job.id, error=str(error))
                raise JobHeld(MOVED_MEANWHILE, retry_in=_MOVED_WAIT) from error
        raise
    finally:
        _READINGS.discard(reading)
        _FOUND_AT.reset(token)


async def _moved_from(content: ContentStore, places: Sequence[Location]) -> bool:
    """Whether a copy read at one of these places is no longer there, as far as the library says."""
    try:
        for before in places:
            now = await content.location(before.id)
            there = (before.root_id, before.rel_path)
            if now is not None and ((now.root_id, now.rel_path) != there or _moving(now)):
                return True
    except Exception:
        # The failure stands where the library cannot be asked.
        log.exception("job.file_unasked")
    return False


def _moving(location: Location) -> bool:
    return on_its_way(location.root_id, _on_disk(location))


def _on_disk(location: Location) -> str:
    """The file that holds this copy: the archive, for a picture in one."""
    return location.archive_rel_path or location.rel_path


def _ends_otherwise(error: BaseException) -> bool:
    """Whether a task ended by this waits, was stopped or had nothing to do, rather than failed."""
    return (
        isinstance(
            error,
            (JobBlocked, JobPaused, JobCanceled, NoLongerApplies, GaveWay, StoppedAnswering),
        )
        or held_for(error) is not None
    )


async def _went(content: ContentStore, asset_id: str) -> str | None:
    """What a task says of a file that has left the library, that a delete is taking off the disk,
    or whose every copy is marked missing; None for one that is there."""
    # Here, not at the top: the content store loads this package.
    from sift.kernel.content import LocationStatus

    if await content.get(asset_id) is None:
        return NOT_IN_THE_LIBRARY
    copies = await content.locations(asset_id)
    if not copies:
        return NOT_IN_THE_LIBRARY
    if all(one.status is LocationStatus.MISSING for one in copies):
        return NOT_ON_ITS_DISK
    if asset_id not in _BEING_DELETED:
        return None
    paths = [await content.container_path_of(one) for one in copies]
    there = await asyncio.to_thread(lambda: [os.path.exists(system_path(path)) for path in paths])
    return None if any(there) else NOT_IN_THE_LIBRARY


async def ended_with_its_file(
    content: ContentStore, job: Job, error: BaseException
) -> Ended | None:
    """How a task about one file ends where it was about to fail and that file has left the library
    or its disk, whatever the failure said (a decode cut short, a row that is not there): there is
    nothing left to fail about, or to try again. None for any other."""
    asset_id = job.payload.get("asset_id")
    if not isinstance(asset_id, str) or job.type in outliving_job_types() or _ends_otherwise(error):
        return None
    said = await _went(content, asset_id)
    if said is None:
        return None
    log.info("job.ended_with_its_file", job_id=job.id, job_type=job.type, error=str(error))
    return Ended(Ending.NO_LONGER_APPLIES, said)


class ForgetWaitingTasks:
    """Letting go of the tasks that wait for a file, once the file has left the library."""

    name = "waiting-tasks"

    tables = ("jobs",)

    def __init__(self, database: Database) -> None:
        self._database = database

    async def forget(self, asset_ids: Sequence[str]) -> int:
        rows = await self._database.fetch_all(
            _WAITING_FOR, (json.dumps(list(asset_ids)), json.dumps(sorted(outliving_job_types())))
        )
        gone = await _let_go(self._database, [str(row["id"]) for row in rows])
        if gone:
            log.info("job.let_go_with_files", job_count=gone, files=len(asset_ids))
        return gone


async def let_walks_go(database: Database) -> int:
    """Let go of the walks waiting for a folder that has left the library; how many."""
    # Here, not at the top: the content store loads this package.
    from sift.kernel.content.library import folders_still_here

    types = json.dumps(sorted(folder_job_types()))
    walks = {
        str(row["id"]): {str(one) for one in (row["root"], row["folder"]) if one is not None}
        for row in await database.fetch_all(_WAITING_WALKS, (types,))
    }
    here = await folders_still_here(database, set().union(*walks.values()))
    gone = await _let_go(database, [walk for walk, names in walks.items() if names - here])
    if gone:
        log.info("job.let_go_with_folders", job_count=gone)
    return gone


async def let_placeless_go(database: Database) -> int:
    """Let go of the tasks waiting for files that no library folder holds any more; how many. One
    that is queued ends by itself as it starts; one blocked for what isn't here, or paused, has no
    start to find out at."""
    # Here, not at the top: the content store loads this package.
    from sift.kernel.content.library import files_still_placed

    outliving = (json.dumps(sorted(outliving_job_types())),)
    waiting = {
        str(row["id"]): str(row["asset_id"])
        for row in await database.fetch_all(_WAITING_FOR_FILES, outliving)
    }
    placed = await files_still_placed(database, waiting.values())
    gone = await _let_go(database, [job for job, file in waiting.items() if file not in placed])
    if gone:
        log.info("job.let_go_with_folder_files", job_count=gone)
    return gone


async def _let_go(database: Database, waiting: Sequence[str]) -> int:
    """Take these waiting tasks out of the queue, a few to a write; how many still waited."""
    gone = 0
    for start in range(0, len(waiting), LET_GO_TOGETHER):
        sql, params = in_clause(_LET_GO, waiting[start : start + LET_GO_TOGETHER])
        async with telling(database, EVERY_ADMIN, About.JOBS) as connection:
            taken = await _fetch(connection, sql, params)
            await _lighten(connection, taken)
        gone += len(taken)
    return gone


async def _lighten(connection: Connection, taken: Sequence[Row]) -> None:
    """The runs these tasks were steps of, less what they weighed, so each still reaches its end;
    a press left with no file goes."""
    if not taken:
        return
    sql, params = in_clause(_TOPS, sorted({str(row["root_id"]) for row in taken}))
    tops = {str(top["id"]): str(top["payload"]) for top in await _fetch(connection, sql, params)}
    lighter: dict[str, str] = {}
    for row in taken:
        top = str(row["root_id"])
        if top in tops and (less := _lighter(lighter.get(top, tops[top]), row["payload"])):
            lighter[top] = less
    now = int(time.time())
    for top, payload in lighter.items():
        await connection.execute(_WEIGHT_LEFT, (payload, now, top))
    if tops:
        sql, params = in_clause(_FORGET_EMPTY_PRESSES, sorted(tops))
        await connection.execute(sql, (*params, PRESS))


register_forgetting(ForgetWaitingTasks.name, ForgetWaitingTasks.tables, ForgetWaitingTasks)
register_folder_forgetting("waiting-walks", let_walks_go)
register_folder_forgetting("waiting-files", let_placeless_go)
