# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from sift.kernel.db import in_clause
from sift.kernel.jobs.queue_claim import _WALK_NEXT, reading_types, walk_giving_types
from sift.kernel.jobs.queue_core import QueueCore
from sift.kernel.jobs.queue_rows import (
    _FOLDED,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    FamilyFailure,
    Job,
    JobPage,
    JobState,
    StepCounts,
    StepsPage,
    _to_job,
)
from sift.kernel.jobs.tuning import JUST_CHANGED_PRIORITY

STEP_COUNT_CAP = 1000

_WHERE = "\n WHERE "
_AND = "\n   AND "

_FILTERS: tuple[tuple[str, str], ...] = (
    ("state", "state = :state"),
    ("job_type", "type = :job_type"),
    ("parent_id", "parent_id = :parent_id"),
    ("tops_only", "root_id = id"),
    ("leaving_out", "type NOT IN (SELECT value FROM json_each(:leaving_out))"),
    ("among", "type IN (SELECT value FROM json_each(:among))"),
    (
        "quiet",
        "NOT (root_id = id AND requested_by IS NULL AND state IN ('queued', 'running', 'done')"
        " AND type IN (SELECT value FROM json_each(:quiet))"
        " AND NOT EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id"
        " AND step.state = 'failed'))",
    ),
    ("folded", "(" + _FOLDED + ") = :folded"),
)


def _where(params: Mapping[str, Any], filters: Sequence[tuple[str, str]] = _FILTERS) -> str:
    given = [condition for name, condition in filters if params.get(name) is not None]
    return _WHERE + _AND.join(given) if given else ""


_POSITIONS = """
WITH line AS NOT MATERIALIZED (
  SELECT priority, id FROM jobs WHERE state = 'queued' AND (run_after IS NULL OR run_after <= ?)
), ordered AS (
  SELECT id, priority, LAG(priority) OVER w AS was_priority, LAG(id) OVER w AS was_id FROM jobs
   WHERE id IN (?*) AND +state = 'queued' AND (run_after IS NULL OR run_after <= ?)
  WINDOW w AS (ORDER BY priority, id)
), stretch AS (
  SELECT o.id, o.priority,
    (SELECT COUNT(*) FROM line WHERE priority = o.priority AND id <= o.id
        AND id > CASE WHEN o.was_priority = o.priority THEN o.was_id ELSE '' END)
    + CASE WHEN o.was_priority IS NULL THEN (SELECT COUNT(*) FROM line WHERE priority < o.priority)
      WHEN o.was_priority < o.priority THEN
        (SELECT COUNT(*) FROM line WHERE priority = o.was_priority AND id > o.was_id)
        + (SELECT COUNT(*) FROM line WHERE priority > o.was_priority AND priority < o.priority)
      ELSE 0 END AS ahead
  FROM ordered o
)
SELECT id, SUM(ahead) OVER (ORDER BY priority, id) AS place FROM stretch
"""

_MORE_URGENT = """
SELECT COUNT(*) AS n FROM jobs
 WHERE state = 'queued' AND priority < ? AND (run_after IS NULL OR run_after <= ?)
"""

_LIST_HEAD = "SELECT * FROM jobs"
_TALLIED_TOTAL = """
SELECT COALESCE(SUM(n), 0) AS total FROM job_tallies
 WHERE (:state IS NULL OR state = :state) AND (:job_type IS NULL OR type = :job_type)
   AND (:only_types IS NULL OR type IN (SELECT value FROM json_each(:only_types)))
"""
_COUNT_HEAD = "SELECT COUNT(*) AS total FROM jobs"
_UPKEEP_COUNT_HEAD = (
    "SELECT COUNT(*) AS total FROM (SELECT jobs.* FROM json_each(:only_types) AS upkeep"
    " CROSS JOIN jobs ON jobs.type = upkeep.value)"
)
_QUIET_COUNT_HEAD = (
    "SELECT COUNT(*) AS total FROM (SELECT jobs.* FROM json_each(:quiet_types) AS hushed"
    " CROSS JOIN jobs ON jobs.type = hushed.value"
    " WHERE jobs.root_id = jobs.id AND jobs.requested_by IS NULL"
    " AND jobs.state IN ('queued', 'running', 'done')"
    " AND NOT EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id"
    " AND step.state = 'failed'))"
)
_QUIET_BY_STATE = (
    "SELECT jobs.state AS state, COUNT(*) AS total FROM json_each(:quiet_types) AS hushed"
    " CROSS JOIN jobs ON jobs.type = hushed.value"
    " WHERE jobs.root_id = jobs.id AND jobs.requested_by IS NULL"
    " AND jobs.state IN ('queued', 'running', 'done')"
    " AND NOT EXISTS (SELECT 1 FROM jobs AS step WHERE step.root_id = jobs.id"
    " AND step.state = 'failed')"
    " GROUP BY jobs.state"
)
_LIST_ORDER = "\n ORDER BY id DESC"


def _list_page(params: Mapping[str, Any]) -> str:
    if params.get("job_type") is not None and params.get("state") is None:
        return _one_type_page(params)
    return _LIST_HEAD + _where(params) + _LIST_ORDER + _PAGE


def _one_type_page(params: Mapping[str, Any]) -> str:
    where = _where(params)
    branches = (
        f"SELECT * FROM ({_LIST_HEAD}{where}{_AND}state = '{state.value}'{_LIST_ORDER}"  # noqa: S608
        "\n LIMIT :limit + :offset)"
        for state in JobState
    )
    joined = "\n UNION ALL ".join(branches)
    return "SELECT * FROM (" + joined + ")" + _LIST_ORDER + _PAGE  # noqa: S608


def _list_total(params: Mapping[str, Any]) -> str:
    return _COUNT_HEAD + _where(params)


def _upkeep_total(params: Mapping[str, Any]) -> str:
    return _UPKEEP_COUNT_HEAD + _where(params)


def _quiet_total(params: Mapping[str, Any]) -> str:
    return _QUIET_COUNT_HEAD + _where(params)


_FAMILY_TALLY_HEAD = "SELECT (" + _FOLDED + ") AS folded, COUNT(*) AS total FROM jobs"  # noqa: S608
_FAMILY_TALLY_TAIL = "\n GROUP BY 1"


def _family_tally(params: Mapping[str, Any]) -> str:
    return _FAMILY_TALLY_HEAD + _where(params) + _FAMILY_TALLY_TAIL


_PAGE = "\n LIMIT :limit OFFSET :offset"


_TOP_OF = (
    "SELECT top.type AS type, top.requested_by AS requested_by"
    " FROM jobs AS me JOIN jobs AS top ON top.id = me.root_id WHERE me.id = ?"
)

_STEP_COUNTS = """
WITH tops(root) AS (SELECT value FROM json_each(:roots)),
     states(state) AS (SELECT value FROM json_each(:states))
SELECT tops.root AS root, states.state AS state,
       (SELECT COUNT(*) FROM (
          SELECT 1 FROM jobs step
           WHERE step.root_id = tops.root AND step.state = states.state AND step.id != tops.root
           LIMIT :cap)) AS steps
  FROM tops CROSS JOIN states
"""

_FAMILY_FILE = """
SELECT tops.value AS root,
       (SELECT json_group_array(asset) FROM (
          SELECT DISTINCT json_extract(step.payload, '$.asset_id') AS asset
            FROM (SELECT payload FROM jobs
                   WHERE root_id = tops.value AND id != tops.value
                   LIMIT :cap) AS step
           WHERE json_extract(step.payload, '$.asset_id') IS NOT NULL
           LIMIT 2)) AS assets
  FROM json_each(:roots) AS tops
"""

_FAMILY_FAILURES = """
SELECT tops.value AS root, step.type AS type, step.error AS error, step.attempts AS attempts,
       json_extract(step.payload, '$.asset_id') AS asset
  FROM json_each(:roots) AS tops
  JOIN jobs AS step ON step.id = (
       SELECT id FROM jobs WHERE root_id = tops.value AND state = 'failed'
        ORDER BY updated_at DESC, id DESC LIMIT 1)
"""

_STEPS_PAGE = """
SELECT * FROM jobs
 WHERE root_id = :root AND id != :root
 ORDER BY id
 LIMIT :limit OFFSET :offset
"""
_STEPS_TOTAL = """
SELECT COUNT(*) AS total FROM (
  SELECT 1 FROM jobs WHERE root_id = :root AND id != :root LIMIT :cap
)
"""


class Pages(QueueCore):
    async def waiting_unpressed(self, job_type: str) -> list[Job]:
        page = await self.list(job_type=job_type, state=JobState.QUEUED, limit=MAX_PAGE_SIZE)
        return [one for one in page.jobs if one.timing is None and one.parent_id is None]

    async def get(self, job_id: str) -> Job | None:
        row = await self._db.fetch_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return None if row is None else _to_job(row)

    async def top_of(self, job_id: str) -> tuple[str, str | None] | None:
        row = await self._db.fetch_one(_TOP_OF, (job_id,))
        if row is None:
            return None
        return str(row["type"]), None if row["requested_by"] is None else str(row["requested_by"])

    async def step_counts(self, root_ids: Sequence[str]) -> dict[str, StepCounts]:
        wanted = list(dict.fromkeys(one for one in root_ids if one))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(
            _STEP_COUNTS,
            {
                "roots": json.dumps(wanted),
                "states": json.dumps([state.value for state in JobState]),
                "cap": STEP_COUNT_CAP,
            },
        )
        counted: dict[str, dict[str, int]] = {root: {} for root in wanted}
        for row in rows:
            steps = int(row["steps"])
            if steps:
                counted[str(row["root"])][str(row["state"])] = steps
        return {
            root: StepCounts(
                by_state=by_state,
                at_least=any(steps >= STEP_COUNT_CAP for steps in by_state.values()),
            )
            for root, by_state in counted.items()
        }

    async def family_files(self, root_ids: Sequence[str]) -> dict[str, str]:
        wanted = list(dict.fromkeys(one for one in root_ids if one))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(
            _FAMILY_FILE, {"roots": json.dumps(wanted), "cap": STEP_COUNT_CAP}
        )
        found: dict[str, str] = {}
        for row in rows:
            assets = json.loads(row["assets"] or "[]")
            if len(assets) == 1 and isinstance(assets[0], str):
                found[str(row["root"])] = assets[0]
        return found

    async def family_failures(self, root_ids: Sequence[str]) -> dict[str, FamilyFailure]:
        wanted = list(dict.fromkeys(one for one in root_ids if one))
        if not wanted:
            return {}
        rows = await self._db.fetch_all(_FAMILY_FAILURES, {"roots": json.dumps(wanted)})
        return {
            str(row["root"]): FamilyFailure(
                type=str(row["type"]),
                error=row["error"],
                attempts=int(row["attempts"]),
                asset_id=row["asset"] if isinstance(row["asset"], str) else None,
            )
            for row in rows
        }

    async def steps(
        self, root_id: str, *, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0
    ) -> StepsPage:
        if limit < 1:
            raise ValueError("a page needs at least one row")
        if offset < 0:
            raise ValueError("a page cannot start before the first row")
        params = {
            "root": root_id,
            "limit": min(limit, MAX_PAGE_SIZE),
            "offset": offset,
            "cap": STEP_COUNT_CAP,
        }
        rows = await self._db.fetch_all(_STEPS_PAGE, params)
        (counted,) = await self._db.fetch_all(_STEPS_TOTAL, params)
        total = int(counted["total"])
        return StepsPage(
            jobs=[_to_job(row) for row in rows], total=total, at_least=total >= STEP_COUNT_CAP
        )

    async def positions_of(self, job_ids: Sequence[str]) -> dict[str, int]:
        wanted = [one for one in dict.fromkeys(job_ids) if one]
        if not wanted:
            return {}
        now = int(self._now())
        walk = await self._db.fetch_one(
            _WALK_NEXT, {"reading": json.dumps(reading_types()), "every": walk_giving_types()}
        )
        asked = wanted if walk is None else [*dict.fromkeys((*wanted, str(walk["id"])))]
        sql, params = in_clause(_POSITIONS, asked)
        rows = await self._db.fetch_all(sql, (now, *params, now))
        places = {str(row["id"]): int(row["place"]) for row in rows}
        if walk is None or walk["id"] not in places:
            return places
        front = await self._db.fetch_one(
            _MORE_URGENT, (min(int(walk["priority"]), JUST_CHANGED_PRIORITY), now)
        )
        first, was = 1 + (0 if front is None else int(front["n"])), places[walk["id"]]
        moved = {one: at + (first <= at < was) for one, at in places.items()} | {walk["id"]: first}
        return {one: moved[one] for one in wanted if one in moved}

    async def children(self, parent_id: str) -> list[Job]:
        rows = await self._db.fetch_all(
            "SELECT * FROM jobs WHERE parent_id = ? ORDER BY id", (parent_id,)
        )
        return [_to_job(row) for row in rows]

    async def list(
        self,
        *,
        state: JobState | None = None,
        job_type: str | None = None,
        parent_id: str | None = None,
        tops_only: bool = False,
        leaving_out: Sequence[str] = (),
        quiet: Sequence[str] = (),
        among: Sequence[str] | None = None,
        folded: JobState | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        counted: bool = True,
    ) -> JobPage:
        if limit < 1:
            raise ValueError("a page needs at least one row")
        if offset < 0:
            raise ValueError("a page cannot start before the first row")
        if folded is not None and (not tops_only or state is not None):
            raise ValueError("a folded state narrows a page of families, and not by a row's state")
        limit = min(limit, MAX_PAGE_SIZE)

        params: dict[str, Any] = {
            "state": state.value if state else None,
            "job_type": job_type,
            "parent_id": parent_id,
            "tops_only": True if tops_only else None,
            "among": json.dumps(sorted(set(among))) if among is not None else None,
            "limit": limit,
            "offset": offset,
        }
        left_out = json.dumps(sorted(set(leaving_out))) if leaving_out else None
        kept_quiet = json.dumps(sorted(set(quiet))) if quiet else None
        paged = {
            **params,
            "leaving_out": left_out,
            "quiet": kept_quiet,
            "folded": folded.value if folded else None,
        }
        rows = await self._db.fetch_all(_list_page(paged), paged)
        if not counted:
            return JobPage(jobs=[_to_job(row) for row in rows], total=len(rows))
        if tops_only and state is None:
            tallied = {**paged, "folded": None}
            by_state = {
                str(row["folded"]): int(row["total"])
                for row in await self._db.fetch_all(_family_tally(tallied), tallied)
            }
            total = sum(by_state.values()) if folded is None else by_state.get(folded.value, 0)
            return JobPage(jobs=[_to_job(row) for row in rows], total=total, by_state=by_state)
        total = await self._total(params, among, leaving_out, left_out, kept_quiet)
        return JobPage(jobs=[_to_job(row) for row in rows], total=total)

    async def _total(
        self,
        params: Mapping[str, Any],
        among: Sequence[str] | None,
        leaving_out: Sequence[str],
        left_out: str | None,
        kept_quiet: str | None,
    ) -> int:
        if params["parent_id"] is None and params["tops_only"] is None and params["among"] is None:
            total = await self._tallied({**params, "only_types": None})
            if left_out is not None:
                total -= await self._tallied({**params, "only_types": left_out})
        elif params["parent_id"] is None and params["tops_only"] is None and among is not None:
            named = json.dumps(sorted(set(among) - set(leaving_out)))
            total = await self._tallied({**params, "only_types": named})
        else:
            total = await self._counted(params, left_out)
        if kept_quiet is not None:
            asked = {**params, "quiet_types": kept_quiet}
            (hushed,) = await self._db.fetch_all(_quiet_total(asked), asked)
            total -= int(hushed["total"])
        return total

    async def _tallied(self, params: Mapping[str, Any]) -> int:
        (row,) = await self._db.fetch_all(_TALLIED_TOTAL, params)
        return int(row["total"])

    async def _counted(self, params: Mapping[str, Any], left_out: str | None) -> int:
        (counted,) = await self._db.fetch_all(_list_total(params), params)
        total = int(counted["total"])
        if left_out is not None:
            only = {**params, "only_types": left_out}
            (upkeep,) = await self._db.fetch_all(_upkeep_total(only), only)
            total -= int(upkeep["total"])
        return total

    async def quiet_by_state(self, quiet: Sequence[str]) -> dict[str, int]:
        if not quiet:
            return {}
        rows = await self._db.fetch_all(
            _QUIET_BY_STATE, {"quiet_types": json.dumps(sorted(set(quiet)))}
        )
        return {str(row["state"]): int(row["total"]) for row in rows}
