# SPDX-License-Identifier: AGPL-3.0-or-later
"""The waiting tasks of files that left the library, let go with them."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Database, Row, in_clause
from sift.kernel.forgetting import register_forgetting
from sift.kernel.jobs.queue_enqueue import _WEIGHT_LEFT, PRESS, _lighter
from sift.kernel.jobs.queue_rows import _fetch
from sift.kernel.jobs.registry import outliving_job_types
from sift.kernel.log import get_logger

log = get_logger("sift.kernel.jobs.queue")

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
        waiting = [str(row["id"]) for row in rows]
        gone = 0
        for start in range(0, len(waiting), LET_GO_TOGETHER):
            sql, params = in_clause(_LET_GO, waiting[start : start + LET_GO_TOGETHER])
            async with telling(self._database, EVERY_ADMIN, About.JOBS) as connection:
                taken = await _fetch(connection, sql, params)
                await _lighten(connection, taken)
            gone += len(taken)
        if gone:
            log.info("job.let_go_with_files", job_count=gone, files=len(asset_ids))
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
