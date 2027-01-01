# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from time import monotonic
from typing import Any

from sift.kernel.db import Connection, in_clause
from sift.kernel.ids import floor_at
from sift.kernel.jobs.families import PRODUCT_TYPES, Family, pass_of
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_claim import _EXCLUSIVE_HELD
from sift.kernel.jobs.queue_core import KEPT_FOR_COST
from sift.kernel.jobs.queue_rows import (
    MAX_PAGE_SIZE,
    UNLOCK_WAIT,
    FilesToRead,
    Job,
    JobState,
    LiveProducts,
    LiveWork,
    PressedWork,
    PutOff,
    WorkKind,
    WorkSummary,
    _check_payload,
    _fetch,
    _products_named,
    _to_job,
)
from sift.kernel.jobs.queue_switchboard import SwitchboardReads

RECENT_WORK_SECONDS = 120

_NEXT_SCHEDULED = (
    "SELECT MIN(run_after) AS due FROM jobs "
    "WHERE type = ? AND state = 'queued' AND run_after IS NOT NULL"
)

_NEXT_DUE = (
    "SELECT MIN(run_after) AS due FROM jobs"
    " WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ?"
)

_PUT_OFF = (
    "SELECT type, error, run_after, json_extract(payload, '$.root_id') AS root,"
    " COALESCE(json_extract(payload, '$.scheduled'), 0) AS scheduled"
    " FROM jobs INDEXED BY ix_jobs_queued_later"
    " WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ? LIMIT ?"
)

PUT_OFF_READ = 500

_NEXT_SCHEDULED_OF = (
    "SELECT type, MIN(run_after) AS due FROM jobs"
    " WHERE type IN (SELECT value FROM json_each(?)) AND state = 'queued' AND run_after IS NOT NULL"
    " GROUP BY type"
)

_HELD_RUNS = """
SELECT COUNT(DISTINCT family.root_id) AS runs FROM job_family_tallies AS family
 WHERE family.state = 'queued' AND family.n > 0
   AND family.type NOT IN (SELECT value FROM json_each(:leaving_out))
   AND (family.type IN (SELECT value FROM json_each(:whole))
        OR (family.type IN (SELECT value FROM json_each(:carriers))
            AND EXISTS (SELECT 1 FROM jobs AS step
                         WHERE step.root_id = family.root_id AND step.state = 'queued'
                           AND step.type = family.type
                           AND json_type(step.payload, '$.products') = 'array'
                           AND NOT EXISTS (SELECT 1 FROM json_each(step.payload, '$.products') AS made
                                            WHERE made.value NOT IN
                                                  (SELECT value FROM json_each(:products))))))
"""

_BURST_START = """
SELECT MIN(created_at) AS since
  FROM jobs
 WHERE unlikely(state IN ('running', 'blocked', 'queued'))
   AND (state != 'queued' OR run_after IS NULL OR run_after <= ?)
"""

_TALLIES = "SELECT type, state, n FROM job_tallies WHERE n > 0"

_LIVE_SUMMARY = """
SELECT type, state, SUM(created_at >= ?) AS in_run, SUM(units * (1 - progress)) AS left_units
  FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
 GROUP BY type, state
"""

_LATER_SUMMARY = """
SELECT type, COUNT(*) AS later, SUM(created_at >= ?) AS in_run
  FROM jobs INDEXED BY ix_jobs_queued_later
 WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ?
 GROUP BY +type
"""

_SETTLED_IN_RUN = """
SELECT type, state, COUNT(*) AS in_run FROM jobs INDEXED BY ix_jobs_settled_by_created
 WHERE state IN ('done', 'failed') AND created_at >= ?
 GROUP BY +type, +state
"""

_DONE_LATELY = """
SELECT type, COUNT(*) AS lately FROM jobs INDEXED BY ix_jobs_done_by_updated
 WHERE state = 'done' AND updated_at >= ? GROUP BY +type
"""

_LIVE_LIKE = (
    "SELECT id FROM jobs WHERE type = ? AND payload IN (SELECT value FROM json_each(?))"
    " AND state IN ('queued', 'running', 'blocked', 'paused') AND id IS NOT ? LIMIT 1"
)

_WAITING_AMONG = (
    "SELECT 1 FROM jobs WHERE state = 'queued' AND type IN (SELECT value FROM json_each(?)) LIMIT 1"
)

_LIVE_FOR = (
    "SELECT type, state, priority, timing, run_after, requested_by, payload,"
    " COALESCE(root_id = (SELECT root_id FROM jobs WHERE id = ?), 0) AS own FROM jobs"
    " WHERE type IN (SELECT value FROM json_each(?))"
    " AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))"
    " AND json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))"
)

_STOPPED_FOR = (
    "SELECT type, payload FROM jobs"
    " WHERE state IN ('failed', 'canceled') AND type IN (SELECT value FROM json_each(?))"
    " AND (state = 'failed' OR updated_at > ?)"
    " AND json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))"
)

_LIVE_PAYLOADS = (
    "SELECT payload FROM jobs WHERE type = ? "
    "AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))"
)

_LIVE_PRODUCTS = """
SELECT type, state, COALESCE(timing, '') = 'quiet' AS quiet,
       json_extract(payload, '$.products') AS products, COUNT(*) AS n
  FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
 GROUP BY 1, 2, 3, 4
"""

_LIVE_ASSET_IDS = """
SELECT json_extract(payload, '$.asset_id') AS asset_id FROM jobs
 WHERE type = ? AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
   AND json_type(payload, '$.asset_id') = 'text'
"""

_LIVE_FILES = """
SELECT DISTINCT json_extract(payload, '$.asset_id') AS asset_id FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused')) AND state <> 'blocked'
   AND json_type(payload, '$.asset_id') = 'text'
"""

_FILES_UNDER_WAY = """
SELECT type, json_extract(payload, '$.products') AS products,
       json_group_array(json_extract(payload, '$.asset_id')) AS files
  FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused')) AND state <> 'blocked'
   AND json_type(payload, '$.asset_id') = 'text'
 GROUP BY 1, 2
"""

_BEING_IMPORTED = """
SELECT (SELECT COALESCE(SUM(MAX(0, kind.value)), 0)
          FROM jobs AS walk CROSS JOIN json_each(walk.to_read) AS kind
         WHERE walk.type IN (SELECT value FROM json_each(:walks))
           AND unlikely(walk.state IN ('queued', 'running'))
           AND walk.to_read IS NOT NULL
           AND kind.key <> :bytes
           AND (walk.state = 'running'
                OR (:starting
                    AND (walk.run_after IS NULL OR walk.run_after <= :now)
                    AND (:open OR NOT (walk.timing IS 'quiet'
                         OR (walk.timing IS NULL
                             AND walk.type IN (SELECT value FROM json_each(:held)))))))) AS unread,
       COUNT(DISTINCT CASE WHEN j.id = j.root_id THEN j.id
                           ELSE json_extract(j.payload, '$.asset_id') END) AS files,
       MIN(CASE WHEN j.id <> j.root_id THEN json_extract(j.payload, '$.asset_id') END) AS one
  FROM jobs AS j INDEXED BY ix_jobs_by_type CROSS JOIN jobs AS top ON top.id = j.root_id
 WHERE j.type IN (SELECT value FROM json_each(:kinds))
   AND j.state IN ('queued', 'running')
   AND NOT (j.state = 'queued' AND j.run_after IS NOT NULL AND j.run_after > :now)
   AND CASE WHEN j.id = j.root_id
            THEN j.type IN (SELECT value FROM json_each(:bring))
                 AND NOT EXISTS (SELECT 1 FROM jobs AS step WHERE step.parent_id = j.id)
            ELSE top.type IN (SELECT value FROM json_each(:from)) END
"""

_LIVE_TOPS = """
SELECT payload FROM jobs
 WHERE id IN (
   SELECT DISTINCT root_id FROM jobs
    WHERE type IN (SELECT value FROM json_each(?))
      AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
 )
"""

# quirk: SQLite honours CROSS JOIN as an order to walk the left table first
_PRESSED_SINCE = """
SELECT j.type AS type, j.state AS state,
       json_extract(j.payload, '$.products') AS products,
       COALESCE(json_type(top.payload, '$.roots') = 'array', 0) AS folders,
       COUNT(*) AS n
  FROM jobs AS top
  CROSS JOIN jobs AS j ON j.root_id = top.id
 WHERE j.type IN (SELECT value FROM json_each(?))
   AND j.state IN ('queued', 'running', 'blocked', 'paused', 'done', 'failed')
   AND top.id >= ?
   AND top.root_id = top.id
   AND json_type(j.payload, '$.asset_id') = 'text'
   AND (json_type(top.payload, '$.roots') = 'array'
        OR (top.requested_by IS NOT NULL AND json_type(top.payload, '$.asset_id') = 'text'))
 GROUP BY 1, 2, 3, 4
"""

_NEWEST_OF_TYPE = "SELECT * FROM jobs WHERE type = ? ORDER BY id DESC LIMIT ?"

_QUEUED_PAYLOADS = "SELECT payload FROM jobs WHERE type = ? AND state = 'queued'"

_UNFINISHED_BY_TYPE = (
    "SELECT type, SUM(n) AS pending FROM job_tallies"
    " WHERE state IN ('queued', 'running', 'blocked') GROUP BY type HAVING SUM(n) > 0"
)

_DUE_BY_TYPE = """
SELECT type, SUM(n) AS pending FROM (
  SELECT type, state, n FROM job_tallies WHERE state IN ('queued', 'running', 'blocked')
  UNION ALL
  SELECT type, 'queued', -COUNT(*) FROM jobs INDEXED BY ix_jobs_queued_later
   WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > :now GROUP BY type
)
 WHERE :everything OR state = 'running' OR type IN (SELECT value FROM json_each(:alone))
 GROUP BY type
 HAVING SUM(n) > 0
"""

_RIGHT_NOW = """
SELECT type, state, SUM(n) AS n FROM (
  SELECT type, state, n FROM job_tallies WHERE n > 0
  UNION ALL
  SELECT type, 'queued', -COUNT(*) FROM jobs INDEXED BY ix_jobs_queued_later
   WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > :now GROUP BY type
  UNION ALL
  SELECT type, :by_itself, COUNT(*) FROM jobs INDEXED BY ix_jobs_unpressed_tops
   WHERE root_id = id AND requested_by IS NULL
     AND type IN (SELECT value FROM json_each(:quiet)) AND state = 'running' GROUP BY type
)
 GROUP BY type, state
"""

BY_ITSELF = "by_itself"

_LIVE_BY_TYPE = (
    "SELECT type, state, n FROM job_tallies"
    " WHERE state IN ('queued', 'running', 'blocked', 'paused') AND n > 0"
)

_PARKED_UNTIL_UNLOCKED = (
    "SELECT type, COUNT(*) AS n FROM jobs "
    "WHERE state = 'blocked' AND substr(error, 1, ?) = ? GROUP BY type"
)

_TO_READ = """
SELECT CASE WHEN state = 'running' THEN units * (1 - progress) END AS left, to_read,
       to_read IS NULL AND json_type(payload, '$.paths') IS NULL AND error IS NULL
       AND NOT (state = 'queued' AND NOT ? AND (timing IS 'quiet'
                OR (timing IS NULL AND type IN (SELECT value FROM json_each(?))))) AS uncounted,
       json_extract(payload, '$.root_id') AS root,
       json_type(payload, '$.folder_id') IS NULL AS whole
  FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND unlikely(state IN ('queued', 'running'))
   AND NOT (state = 'queued' AND run_after IS NOT NULL AND run_after > ?)
   AND json_type(payload, '$.root_id') = 'text'
   AND json_type(payload, '$.asset_id') IS NULL
"""

TO_READ_BYTES = "bytes"

_SET_TO_READ = (
    "UPDATE jobs SET to_read = ? WHERE id = ?"
    " AND (state = 'queued' OR (state = 'running' AND claimed_by = ?)) RETURNING id"
)

_UNFINISHED_AMONG = (
    "SELECT id FROM jobs WHERE id IN (?*) AND state IN ('queued', 'running', 'blocked', 'paused')"
)

_ASKED_ABOUT_PER_READ = 500

_OUTSTANDING = """
SELECT COALESCE(SUM(n), 0) AS n FROM job_tallies
 WHERE type IN (SELECT value FROM json_each(?))
   AND state IN ('queued', 'running', 'blocked', 'paused')
"""

_CANCELED_SINCE_NEWEST = """
SELECT EXISTS(
    SELECT 1 FROM jobs
     WHERE type IN (SELECT value FROM json_each(?))
       AND state = 'canceled'
       AND updated_at >= (SELECT created_at FROM jobs WHERE type = ? ORDER BY id DESC LIMIT 1)
) AS found
"""


async def made_by(job_type: str, named: Sequence[str]) -> tuple[str, ...]:
    from sift.kernel.jobs import registry

    return await registry.made_by(str(job_type), named)


def family_of(job_type: str) -> Family:
    from sift.kernel.jobs import registry

    return registry.family_of(job_type)


class Reads(SwitchboardReads):
    async def any_waiting(self, job_types: Iterable[str]) -> bool:
        wanted = sorted(job_types)
        if not wanted:
            return False
        return await self._db.fetch_one(_WAITING_AMONG, (json.dumps(wanted),)) is not None

    async def is_live(
        self,
        job_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        besides: str | None = None,
    ) -> bool:
        return await self.any_live(job_type, [payload], besides=besides)

    async def any_live(
        self,
        job_type: str,
        payloads: Sequence[Mapping[str, Any] | None],
        *,
        besides: str | None = None,
    ) -> bool:
        bodies = [dict(payload or {}) for payload in payloads]
        for body in bodies:
            _check_payload(body)
        texts = json.dumps([json.dumps(body) for body in bodies])
        return await self._db.fetch_one(_LIVE_LIKE, (job_type, texts, besides)) is not None

    async def live_payloads(self, job_type: str) -> list[dict[str, Any]]:
        rows = await self._db.fetch_all(_LIVE_PAYLOADS, (job_type,))
        return [json.loads(row["payload"]) for row in rows]

    async def live_for(
        self, job_types: Sequence[str], asset_ids: Sequence[str], *, of_job: str | None = None
    ) -> list[dict[str, Any]]:
        if not job_types or not asset_ids:
            return []
        rows = await self._db.fetch_all(
            _LIVE_FOR,
            (of_job, json.dumps(sorted(set(job_types))), json.dumps(sorted(set(asset_ids)))),
        )
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    async def stopped_for(
        self, job_types: Sequence[str], asset_ids: Sequence[str], *, canceled_after: int
    ) -> list[dict[str, Any]]:
        if not job_types or not asset_ids:
            return []
        rows = await self._db.fetch_all(
            _STOPPED_FOR,
            (
                json.dumps(sorted(set(job_types))),
                canceled_after,
                json.dumps(sorted(set(asset_ids))),
            ),
        )
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    async def live_products(self, job_types: Sequence[str]) -> list[LiveProducts]:
        if not job_types:
            return []
        asked = (json.dumps(sorted(set(job_types))),)
        rows = await self._kept_read(
            ("live_products", *asked), lambda: self._db.fetch_all(_LIVE_PRODUCTS, asked)
        )
        return [
            LiveProducts(
                type=str(row["type"]),
                state=JobState(row["state"]),
                quiet=bool(row["quiet"]),
                products=await made_by(row["type"], named := _products_named(row["products"])),
                count=int(row["n"]),
                named=bool(named),
            )
            for row in rows
        ]

    async def live_by_press(self, job_types: Sequence[str]) -> list[LiveWork]:
        if not job_types:
            return []
        from sift.kernel.content.live_kinds import LIVE_BY_PRESS

        asked = (json.dumps(sorted(set(job_types))),)
        rows = await self._kept_read(
            ("live_by_press", *asked), lambda: self._db.fetch_all(LIVE_BY_PRESS, asked)
        )
        found: dict[tuple[object, ...], LiveWork] = {}
        for row in rows:
            kind, _, seconds = str(row["kind"]).partition(":")
            named = _products_named(row["products"])
            one = LiveWork(
                type=str(row["type"]),
                pressed=bool(row["pressed"]),
                products=await made_by(row["type"], named),
                named=bool(named),
                count=int(row["n"]),
                since=int(row["since"]),
                folders=bool(row["folders"]),
                running=int(row["running"]),
                kind=kind,
                parked=int(row["parked"]),
                lengths={int(seconds): int(row["n"])} if seconds else {},
            )
            key = (one.type, one.pressed, one.products, one.named, one.folders, one.kind)
            found[key] = one if key not in found else found[key].and_the(one)
        return list(found.values())

    async def pressed_since(self, job_types: Sequence[str], since: int) -> list[PressedWork]:
        if not job_types:
            return []
        floor = floor_at(since * 1000)
        rows = await self._db.fetch_all(
            _PRESSED_SINCE,
            (json.dumps(sorted(set(job_types))), floor),
        )
        return [
            PressedWork(
                type=str(row["type"]),
                state=JobState(row["state"]),
                products=await made_by(row["type"], _products_named(row["products"])),
                count=int(row["n"]),
                folders=bool(row["folders"]),
            )
            for row in rows
        ]

    async def live_tops(self, job_types: Sequence[str]) -> list[dict[str, Any]]:
        if not job_types:
            return []
        asked = (json.dumps(sorted(set(job_types))),)
        rows = await self._kept_read(
            ("live_tops", *asked), lambda: self._db.fetch_all(_LIVE_TOPS, asked)
        )
        return [json.loads(row["payload"]) for row in rows]

    async def live_asset_ids(self, job_type: str) -> list[str]:
        rows = await self._kept_read(
            ("live_asset_ids", job_type), lambda: self._db.fetch_all(_LIVE_ASSET_IDS, (job_type,))
        )
        return [str(row["asset_id"]) for row in rows]

    async def live_files(self) -> list[str]:
        rows = await self._kept_read(("live_files",), lambda: self._db.fetch_all(_LIVE_FILES, ()))
        return [str(row["asset_id"]) for row in rows]

    async def files_under_way(self, connection: Connection) -> dict[str, set[str]]:
        from sift.kernel.content.identity_owed import BEING_READ

        found: dict[str, set[str]] = {}
        for row in await connection.execute_fetchall(_FILES_UNDER_WAY, ()):
            job_type = str(row["type"])
            made = await made_by(job_type, _products_named(row["products"]))
            kinds = {job_type, *(PRODUCT_TYPES[one] for one in made if one in PRODUCT_TYPES)}
            if family_of(job_type) is Family.SCAN:
                kinds.add(BEING_READ)
            files = json.loads(row["files"])
            for kind in kinds:
                found.setdefault(kind, set()).update(files)
        return found

    async def being_imported(
        self,
        steps: Sequence[str],
        *,
        bring: Sequence[str],
        walks: Sequence[str],
        starting: bool = True,
    ) -> tuple[int, str | None]:
        quiet = await self._held()
        asked = {
            "walks": json.dumps(sorted(walks)),
            "bytes": TO_READ_BYTES,
            "starting": starting,
            "open": quiet.open,
            "held": json.dumps(sorted(quiet.types)),
            "kinds": json.dumps(sorted({*steps, *bring})),
            "bring": json.dumps(sorted(bring)),
            "from": json.dumps(sorted({*bring, *walks})),
            "now": int(self._now()),
        }
        (row,) = await self._kept_read(
            ("being_imported", starting), lambda: self._db.fetch_all(_BEING_IMPORTED, asked)
        )
        files = int(row["unread"]) + int(row["files"])
        return files, row["one"] if files == 1 else None

    async def newest_of(self, job_type: str, *, limit: int) -> list[Job]:
        rows = await self._db.fetch_all(_NEWEST_OF_TYPE, (job_type, min(limit, MAX_PAGE_SIZE)))
        return [_to_job(row) for row in rows]

    async def queued_payloads(self, job_type: str) -> list[dict[str, Any]]:
        rows = await self._db.fetch_all(_QUEUED_PAYLOADS, (job_type,))
        return [json.loads(row["payload"]) for row in rows]

    async def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in await self._db.fetch_all(_TALLIES):
            counts[str(row["state"])] = counts.get(str(row["state"]), 0) + int(row["n"])
        return counts

    async def waiting_for_password(self) -> dict[str, int]:
        rows = await self._kept_read(
            ("waiting_for_password",),
            lambda: self._db.fetch_all(_PARKED_UNTIL_UNLOCKED, (len(UNLOCK_WAIT), UNLOCK_WAIT)),
        )
        return {str(row["type"]): int(row["n"]) for row in rows}

    async def work_summary(self, *, window_seconds: int = RECENT_WORK_SECONDS) -> WorkSummary:
        moment, now, began = self._clock(), int(self._now()), monotonic()
        held = self._work_summary
        if held is not None and moment - held[0] < held[2]:
            return held[1]
        (start,) = await self._kept_read(
            ("burst_start",), lambda: self._db.fetch_all(_BURST_START, (now,))
        )
        since = start["since"]
        run_from = since if since is not None else now + 1
        states: dict[str, dict[str, int]] = {}
        run: dict[str, WorkKind] = {}
        for row in await self._db.fetch_all(_TALLIES):
            kind = str(row["type"])
            states.setdefault(kind, {})[str(row["state"])] = int(row["n"])
            run.setdefault(kind, WorkKind())
        live = await self._kept_read(
            ("live_summary", run_from), lambda: self._db.fetch_all(_LIVE_SUMMARY, (run_from,))
        )
        for row in live:
            here = run.setdefault(str(row["type"]), WorkKind())
            here.outstanding += int(row["in_run"] or 0)
            here.left_units += float(row["left_units"] or 0)
        for row in await self._db.fetch_all(_LATER_SUMMARY, (run_from, now)):
            here = run.setdefault(str(row["type"]), WorkKind())
            here.later = int(row["later"])
            here.outstanding = max(0, here.outstanding - int(row["in_run"]))
        for row in await self._db.fetch_all(_SETTLED_IN_RUN, (run_from,)):
            here = run.setdefault(str(row["type"]), WorkKind())
            if row["state"] == JobState.DONE.value:
                here.done += int(row["in_run"])
            else:
                here.failed += int(row["in_run"])
        lately = {
            str(row["type"]): int(row["lately"])
            for row in await self._db.fetch_all(_DONE_LATELY, (now - window_seconds,))
        }
        for kind, by_state in states.items():
            if JobState.DONE.value in by_state:
                run[kind].per_minute = round(lately.get(kind, 0) * 60 / window_seconds, 2)
        answer = WorkSummary(states=states, run=run, since=since)
        hold = min(float(self._summary_fresh_for), (monotonic() - began) * KEPT_FOR_COST)
        self._work_summary = (moment, answer, hold)
        return answer

    async def counts_by_type(self) -> dict[str, dict[str, int]]:
        rows = await self._db.fetch_all(_TALLIES)
        tally: dict[str, dict[str, int]] = {}
        for row in rows:
            tally.setdefault(str(row["type"]), {})[str(row["state"])] = int(row["n"])
        return tally

    async def unfinished_by_type(self) -> dict[str, int]:
        rows = await self._db.fetch_all(_UNFINISHED_BY_TYPE)
        return {row["type"]: row["pending"] for row in rows}

    async def right_now(self, quiet: Sequence[str]) -> dict[str, dict[str, int]]:
        found: dict[str, dict[str, int]] = {}
        asked = {
            "now": int(self._now()),
            "by_itself": BY_ITSELF,
            "quiet": json.dumps(sorted(set(quiet))),
        }
        for row in await self._db.fetch_all(_RIGHT_NOW, asked):
            found.setdefault(str(row["type"]), {})[str(row["state"])] = int(row["n"])
        return found

    async def held_runs(self, pause: Pause, leaving_out: Sequence[str]) -> int:
        if not pause.types and not pause.products:
            return 0
        carriers = pause.by_products()
        asked = {
            "whole": json.dumps(sorted(pause.types - carriers)),
            "carriers": json.dumps(sorted(carriers)),
            "products": json.dumps(sorted(pause.products)),
            "leaving_out": json.dumps(sorted(set(leaving_out))),
        }
        rows = await self._kept_read(
            ("held_runs", *asked.values()), lambda: self._db.fetch_all(_HELD_RUNS, asked)
        )
        return int(rows[0]["runs"])

    async def placed_for_later(self, leaving_out: Collection[str]) -> int:
        from sift.kernel.jobs.queue_controls import _PLACED_FOR_LATER
        from sift.kernel.jobs.schedules import registered_schedules

        timed = {one.job_type for one in registered_schedules().values() if one.every}
        named = json.dumps(sorted(kind for kind in timed - set(leaving_out) if kind))
        return len(await self._db.fetch_all(_PLACED_FOR_LATER, (self._now(), named)))

    async def due_by_type(self) -> dict[str, int]:
        from sift.kernel.jobs.worker_pool import exclusive_job_types

        alone = await self.held_by_exclusive()
        rows = await self._db.fetch_all(
            _DUE_BY_TYPE,
            {
                "now": int(self._now()),
                "everything": not alone,
                "alone": json.dumps(sorted(exclusive_job_types())),
            },
        )
        return {row["type"]: row["pending"] for row in rows}

    async def passes_due(self, due: Mapping[str, int]) -> dict[str, set[Family]]:
        from sift.kernel.jobs import registry

        carriers = registry.registered_product_carriers()
        found: dict[str, set[Family]] = {}
        if any(due.get(one, 0) > 0 for one in carriers):
            for line in await self.live_products(sorted(carriers)):
                if line.state is not JobState.PAUSED:
                    of = pass_of(family_of(line.type), line.products)
                    found.setdefault(line.type, set()).add(of)
        return found

    @property
    def database_being_checked(self) -> bool:
        return self._db.being_checked

    async def held_by_exclusive(self) -> bool:
        from sift.kernel.jobs.worker_pool import exclusive_job_types

        exclusive = sorted(exclusive_job_types())
        if not exclusive:
            return False
        sql, params = in_clause(_EXCLUSIVE_HELD, exclusive)
        return bool(await self._db.fetch_all(sql, (*params, int(self._now()))))

    async def live_by_type(self) -> dict[str, dict[str, int]]:
        rows = await self._db.fetch_all(_LIVE_BY_TYPE)
        tally: dict[str, dict[str, int]] = {}
        for row in rows:
            tally.setdefault(str(row["type"]), {})[str(row["state"])] = int(row["n"])
        return tally

    async def outstanding(self, *job_types: str) -> int:
        if not job_types:
            return 0
        (row,) = await self._db.fetch_all(_OUTSTANDING, (json.dumps(list(job_types)),))
        return int(row["n"])

    async def canceled_since_newest(self, newest_of: str, job_types: Sequence[str]) -> bool:
        (row,) = await self._db.fetch_all(
            _CANCELED_SINCE_NEWEST, (json.dumps(list(job_types)), newest_of)
        )
        return bool(row["found"])

    async def files_to_read(self, job_types: Sequence[str]) -> FilesToRead:
        quiet = await self._held()
        hold = (quiet.open, json.dumps(sorted(quiet.types)))
        rows = await self._db.fetch_all(
            _TO_READ, (*hold, json.dumps(sorted(set(job_types))), int(self._now()))
        )
        answer = FilesToRead()
        walks: dict[tuple[str, bool], FilesToRead] = {}
        for row in rows:
            answer.uncounted += int(row["uncounted"])
            if row["uncounted"]:
                answer.uncounted_in.append(str(row["root"]))
            walk = walks.setdefault((str(row["root"]), bool(row["whole"])), FilesToRead())
            kinds = json.loads(row["to_read"]) if row["to_read"] else {}
            nbytes = kinds.pop(TO_READ_BYTES, None)
            whole = sum(kinds.values())
            left = whole if row["left"] is None else min(whole, float(row["left"]))
            for kind, files in kinds.items():
                if files > 0:
                    share = left * files / whole
                    walk.by_kind[kind] = walk.by_kind.get(kind, 0.0) + share
            if nbytes is not None and whole > 0:
                walk.bytes += nbytes * min(1.0, max(0.0, left / whole))
                walk.sized += max(0.0, min(left, whole))
        for root in {root for root, _whole in walks}:
            found = [walks[one] for one in ((root, True), (root, False)) if one in walks]
            most = max(found, key=lambda one: sum(one.by_kind.values()))
            for kind, files in most.by_kind.items():
                answer.by_kind[kind] = answer.by_kind.get(kind, 0.0) + files
            answer.bytes += most.bytes
            answer.sized += most.sized
        return answer

    async def set_to_read(
        self,
        job_id: str,
        kinds: Mapping[str, int],
        *,
        worker_id: str | None = None,
        nbytes: int | None = None,
    ) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(
                connection, *self.to_read_write(job_id, kinds, worker_id=worker_id, nbytes=nbytes)
            )
        return bool(rows)

    @staticmethod
    def to_read_write(
        job_id: str, kinds: Mapping[str, int], *, worker_id: str | None, nbytes: int | None
    ) -> tuple[str, tuple[Any, ...]]:
        kept: dict[str, int] = dict(kinds)
        if nbytes is not None:
            kept[TO_READ_BYTES] = max(0, nbytes)
        return _SET_TO_READ, (json.dumps(kept), job_id, worker_id)

    async def unfinished_among(self, job_ids: Sequence[str]) -> set[str]:
        living: set[str] = set()
        ids = list(job_ids)
        for start in range(0, len(ids), _ASKED_ABOUT_PER_READ):
            chunk = ids[start : start + _ASKED_ABOUT_PER_READ]
            sql, params = in_clause(_UNFINISHED_AMONG, chunk)
            living.update(str(row["id"]) for row in await self._db.fetch_all(sql, params))
        return living

    async def next_scheduled(self, job_type: str) -> int | None:
        (row,) = await self._db.fetch_all(_NEXT_SCHEDULED, (job_type,))
        due = row["due"]
        return None if due is None else int(due)

    async def seconds_until_due(self) -> float | None:
        now = self._clock()
        (row,) = await self._db.fetch_all(_NEXT_DUE, (int(now),))
        hold = self._hold_seen()
        opens_at = None if hold is None or hold.open else hold.opens_at
        moments = [int(one) for one in (row["due"], opens_at) if one is not None]
        return max(0.0, min(moments) - now) if moments else None

    async def put_off(self, *, most: int = PUT_OFF_READ) -> dict[str, list[PutOff]]:
        rows = await self._db.fetch_all(_PUT_OFF, (int(self._clock()), most))
        found: dict[str, list[PutOff]] = {}
        for row in rows:
            root = row["root"] if isinstance(row["root"], str) else None
            found.setdefault(str(row["type"]), []).append(
                PutOff(str(row["error"] or ""), root, int(row["run_after"]), bool(row["scheduled"]))
            )
        return found

    async def next_scheduled_of(self, job_types: Sequence[str]) -> dict[str, int]:
        if not job_types:
            return {}
        rows = await self._db.fetch_all(_NEXT_SCHEDULED_OF, (json.dumps(sorted(set(job_types))),))
        return {str(row["type"]): int(row["due"]) for row in rows if row["due"] is not None}
