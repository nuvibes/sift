# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.db import Row
from sift.kernel.jobs.queue_core import QueueCore
from sift.kernel.jobs.queue_rows import _FOLDED, Ending, JobState, TaskRun

_TASK_RUNS = (
    """
SELECT id, type, started_at, created_at, state, error, ending, place, runs,
       (SELECT MAX(step.updated_at) FROM jobs AS step WHERE step.root_id = run.id) AS ended_at,
       (SELECT page.note FROM jobs AS page
         WHERE page.root_id = run.id AND page.type = run.type
         ORDER BY page.id DESC LIMIT 1) AS said
  FROM (
  SELECT id, type, started_at, created_at, state, error, ending,
         ROW_NUMBER() OVER (
           -- ordered by the clock: a run is placed by when it began, a moment only the clock
           PARTITION BY type ORDER BY COALESCE(started_at, created_at) DESC, id DESC
         ) AS place,
         COUNT(*) OVER (PARTITION BY type) AS runs
    FROM (
      SELECT jobs.id, jobs.type, jobs.started_at, jobs.created_at, jobs.ending,
             CASE WHEN jobs.state = 'failed' THEN jobs.error END AS error,
             CASE WHEN EXISTS (SELECT 1 FROM jobs AS step
                                WHERE step.root_id = jobs.id
                                  AND step.state IN ('queued', 'running', 'blocked', 'paused'))
                  THEN 'running'
                  ELSE ("""  # noqa: S608
    + _FOLDED
    + """) END AS state
        FROM json_each(:types) AS asked
       CROSS JOIN jobs ON jobs.type = asked.value
       WHERE jobs.state IN ('running', 'done', 'failed', 'canceled')
         AND jobs.root_id = jobs.id
         AND (jobs.state != 'canceled' OR jobs.started_at IS NOT NULL)
         AND (:started_by = 'anyone'
              OR (:started_by = 'schedule') = (jobs.requested_by IS NULL AND jobs.timing IS NULL))
    )
   WHERE state IN (SELECT value FROM json_each(:states))
) AS run
 WHERE place <= :most
 ORDER BY type, place
"""
)


def _task_runs() -> str:
    return _TASK_RUNS


_A_RUN_IS: tuple[str, ...] = ("running", "done", "failed", "canceled")
_A_RUN_ENDED: tuple[str, ...] = ("done", "failed", "canceled")

ANYONE = "anyone"
STARTED_BY_SCHEDULE = "schedule"
STARTED_BY_PRESS = "press"
_STARTED_BY: tuple[str, ...] = (ANYONE, STARTED_BY_SCHEDULE, STARTED_BY_PRESS)


def _task_runs_from(rows: Sequence[Row]) -> dict[str, list[TaskRun]]:
    runs: dict[str, list[TaskRun]] = {}
    for row in rows:
        began = row["started_at"]
        going = row["state"] == "running"
        runs.setdefault(str(row["type"]), []).append(
            TaskRun(
                id=str(row["id"]),
                started_at=None if began is None else int(began),
                finished_at=None if going else int(row["ended_at"]),
                state=JobState(row["state"]),
                note=None if going else (row["said"] or None),
                runs_total=int(row["runs"]),
                error=(row["error"] or None) if row["state"] == "failed" else None,
                ending=Ending(row["ending"]) if row["ending"] and row["state"] == "done" else None,
            )
        )
    return runs


class TaskRuns(QueueCore):
    async def task_runs(
        self, job_types: Sequence[str], *, most: int = 5
    ) -> dict[str, list[TaskRun]]:
        if not job_types:
            return {}
        rows = await self._db.fetch_all(
            _task_runs(),
            {
                "types": json.dumps(list(job_types)),
                "states": json.dumps(list(_A_RUN_IS)),
                "most": most,
                "started_by": ANYONE,
            },
        )
        return _task_runs_from(rows)

    async def last_finished_runs(
        self,
        job_types: Sequence[str],
        *,
        ended_in: Sequence[JobState] = (),
        started_by: str = ANYONE,
    ) -> dict[str, TaskRun]:
        if not job_types:
            return {}
        if started_by not in _STARTED_BY:
            raise ValueError(f"started_by must be one of {', '.join(_STARTED_BY)}")
        ended = tuple(one.value for one in ended_in) or _A_RUN_ENDED
        if not set(ended) <= set(_A_RUN_ENDED):
            raise ValueError("a run ends done, failed or canceled")
        rows = await self._db.fetch_all(
            _task_runs(),
            {
                "types": json.dumps(list(job_types)),
                "states": json.dumps(list(ended)),
                "most": 1,
                "started_by": started_by,
            },
        )
        return {job_type: runs[0] for job_type, runs in _task_runs_from(rows).items()}
