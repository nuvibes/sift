# SPDX-License-Identifier: AGPL-3.0-or-later
"""The waiting tasks of files and folders that left the library, let go with them."""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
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
    JobPaused,
    NoLongerApplies,
    _fetch,
)
from sift.kernel.jobs.registry import folder_job_types, held_for, outliving_job_types
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.content import ContentStore

log = get_logger("sift.kernel.jobs.queue")

#: What a task about a file that has left the library says.
NOT_IN_THE_LIBRARY = "The file is no longer in your library, so this task had nothing to work on."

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


async def _still_there(content: ContentStore, asset_id: str) -> bool:
    """Whether the file is in the library, and on the disk where a delete is taking it off."""
    if await content.get(asset_id) is None:
        return False
    copies = await content.locations(asset_id)
    if not copies or asset_id not in _BEING_DELETED:
        return bool(copies)
    paths = [await content.container_path_of(one) for one in copies]
    return any(await asyncio.to_thread(lambda: [path.exists() for path in paths]))


async def ended_with_its_file(
    content: ContentStore, job: Job, error: BaseException
) -> Ended | None:
    """How a task about one file ends where it was about to fail and that file has left the library
    meanwhile, whatever the failure said (a decode cut short, a row that is not there): there is
    nothing left to fail about, or to try again. None for any other."""
    asset_id = job.payload.get("asset_id")
    if (
        not isinstance(asset_id, str)
        or job.type in outliving_job_types()
        or isinstance(error, (JobBlocked, JobPaused, JobCanceled, NoLongerApplies))
        or held_for(error) is not None
    ):
        return None
    if await _still_there(content, asset_id):
        return None
    log.info("job.ended_with_its_file", job_id=job.id, job_type=job.type, error=str(error))
    return Ended(Ending.NO_LONGER_APPLIES, NOT_IN_THE_LIBRARY)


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
