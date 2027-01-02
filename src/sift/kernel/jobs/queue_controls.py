# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Sequence

from sift.kernel.db import Row, in_clause
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_handoffs import HandOffs, calling_off
from sift.kernel.jobs.queue_rows import Acted, _fetch, _for_the_record, _to_job
from sift.kernel.jobs.schedules import registered_schedules
from sift.kernel.jobs.tuning import (
    PARKED_RETENTION_SECONDS,
    PRUNE_BATCH,
    SETTLED_RETENTION_SECONDS,
)
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger("sift.kernel.jobs.queue")
_STOP_CHUNK = 500

CALLED_OFF = "Its file is being deleted."

_READING = """
SELECT id, json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs INDEXED BY ix_jobs_live_asset
 WHERE json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))
   AND state IN ('queued', 'running', 'blocked', 'paused')
   AND state = 'running'
   AND type NOT IN (SELECT value FROM json_each(?))
"""

_CANCEL_TREE = """
WITH RECURSIVE tree(id) AS (
    SELECT id FROM jobs WHERE id = ?
    UNION
    SELECT job.id FROM jobs job JOIN tree ON job.parent_id = tree.id
)
SELECT id, state, priority FROM jobs
 WHERE id IN (SELECT id FROM tree)
   AND state IN ('queued', 'running', 'blocked', 'paused')
"""

_CANCEL_ROWS = """
UPDATE jobs
   SET state = 'canceled',
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = NULL,
       waits_for = NULL,
       note = NULL,
       error = CASE WHEN id = ? AND ? IS NOT NULL THEN ? ELSE error END,
       updated_at = ?
 WHERE id IN (?*)
   AND state IN ('queued', 'running', 'blocked', 'paused')
RETURNING id, parent_id, root_id, type, started_at, note, requested_by,
          json_extract(payload, '$.products') AS products
"""

_CALL_OFF_THE_HEAD = "UPDATE jobs SET state = 'canceled', updated_at = ? WHERE id = ? AND state = 'done' RETURNING id"

_PRUNE_SETTLED = """
DELETE FROM jobs WHERE id IN (
  SELECT id FROM (
    SELECT id, type, state, updated_at, started_at, requested_by, timing
      FROM jobs INDEXED BY ix_jobs_done_by_updated
     WHERE state = 'done' AND updated_at < :cutoff
    UNION ALL
    SELECT id, type, state, updated_at, started_at, requested_by, timing FROM jobs
     WHERE state = 'canceled' AND updated_at < :cutoff
    UNION ALL
    SELECT id, type, state, updated_at, started_at, requested_by, timing FROM jobs
     WHERE state = 'blocked' AND updated_at < :parked_cutoff
  ) AS old
   WHERE NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = old.id)
     AND (old.state = 'blocked'
          OR old.started_at IS NULL
          OR EXISTS (SELECT 1 FROM jobs newer
                      WHERE newer.type = old.type
                        AND newer.state IN ('done', 'canceled') AND newer.started_at IS NOT NULL
                        AND newer.updated_at >= old.updated_at
                        AND (newer.updated_at > old.updated_at OR newer.id > old.id)
                        AND (old.requested_by IS NOT NULL OR old.timing IS NOT NULL
                             OR (newer.requested_by IS NULL AND newer.timing IS NULL))))
   LIMIT :batch
)
"""

_WITHOUT_WHAT_IT_SAID = """CASE WHEN json_type(payload, '$.said') = 'object'
            THEN json_remove(payload, '$.said.note', '$.said.error', '$.said.which')
            ELSE payload END"""

_RETRY = splice(
    """
UPDATE jobs
   SET state = 'queued',
       attempts = 0,
       progress = 0,
       error = NULL,
       note = NULL,
       payload = {{AS_NEW}},
       claimed_by = NULL,
       heartbeat_at = NULL,
       updated_at = ?
 WHERE id = ? AND state IN ('failed', 'canceled') AND max_attempts > 0
RETURNING id, parent_id
""",
    AS_NEW=_WITHOUT_WHAT_IT_SAID,
)

_RETRY_ALL_FAILED = "SELECT id FROM jobs WHERE state = 'failed' AND max_attempts > 0"

_RETRY_ALL_CANCELED = "SELECT id FROM jobs WHERE state = 'canceled'"

_RETRY_ROWS = splice(
    """
UPDATE jobs
   SET state = 'queued',
       attempts = 0,
       progress = 0,
       error = NULL,
       note = NULL,
       payload = {{AS_NEW}},
       claimed_by = NULL,
       heartbeat_at = NULL,
       updated_at = ?
 WHERE id IN (?*)
   AND state = ?
RETURNING id
""",
    AS_NEW=_WITHOUT_WHAT_IT_SAID,
)

_CLEAR_ALL_FAILED = """
SELECT id FROM jobs
 WHERE state = 'failed'
   AND NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = jobs.id)
"""

_CLEAR_FAILED_ROWS = """
DELETE FROM jobs
 WHERE id IN (?*)
   AND state = 'failed'
   AND NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = jobs.id)
RETURNING *
"""

_MOST_CLEAR_PASSES = 50_000

_CLEAR_ALL_CANCELED = """
DELETE FROM jobs WHERE id IN (
  SELECT id FROM jobs
   WHERE state = 'canceled'
     AND NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = jobs.id)
   LIMIT ?
)
RETURNING *
"""

_CANCEL_EVERYTHING = """
SELECT id, state, priority FROM jobs
 WHERE state IN ('queued', 'running', 'blocked', 'paused')
"""

_PLACED_FOR_LATER = """
SELECT id FROM jobs INDEXED BY ix_jobs_queued_later
 WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ?
   AND timing IS NULL AND parent_id IS NULL AND requested_by IS NULL AND attempts = 0
   AND type IN (SELECT value FROM json_each(?))
"""

# quirk: SQLite walks the whole table for an OR that two separate reads would each seek by an index
_CANCEL_TYPES = """
SELECT id, state, priority FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
"""

_CANCEL_FAMILY = """
SELECT id, state, priority FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
   AND (NOT EXISTS (SELECT 1 FROM json_each(jobs.payload, '$.products'))
        OR EXISTS (SELECT 1 FROM json_each(jobs.payload, '$.products') AS made
                    WHERE made.value IN (SELECT value FROM json_each(?))))
"""

_CANCEL_PRODUCTS = """
SELECT id, state, priority FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
   AND EXISTS (SELECT 1 FROM json_each(jobs.payload, '$.products'))
   AND NOT EXISTS (SELECT 1 FROM json_each(jobs.payload, '$.products') AS made
                    WHERE made.value NOT IN (SELECT value FROM json_each(?)))
"""

_CALL_OFF_THE_HEADS = (
    "UPDATE jobs SET state = 'canceled', updated_at = ? WHERE id IN (?*) AND state = 'done'"
)

_HEADS_PER_ASK = 400

_HOLDS = "SELECT kind, name FROM job_holds"
_FORGET_HOLDS = "DELETE FROM job_holds"
_KEEP_HOLD = "INSERT INTO job_holds (kind, name) VALUES (?, ?)"


_ONE_ROW = "SELECT * FROM jobs WHERE id = ?"


def _stop_order(rows: Sequence[Row]) -> list[str]:
    ordered = sorted(rows, key=lambda row: (row["state"] != "running", row["priority"], row["id"]))
    return list(dict.fromkeys(str(row["id"]) for row in ordered))


class Controls(HandOffs):
    async def holds(self) -> Pause:
        rows = await self._db.fetch_all(_HOLDS)
        named = {
            kind: frozenset(str(row["name"]) for row in rows if row["kind"] == kind)
            for kind in ("type", "product")
        }
        return Pause(
            everything=any(row["kind"] == "all" for row in rows),
            types=named["type"],
            products=named["product"],
        )

    async def keep_holds(self, pause: Pause) -> None:
        rows = [("all", "")] if pause.everything else []
        rows += [("type", one) for one in sorted(pause.types)]
        rows += [("product", one) for one in sorted(pause.products)]
        async with self._writing() as connection:
            await connection.execute(_FORGET_HOLDS)
            await connection.executemany(_KEEP_HOLD, rows)

    async def _cancel_rows(
        self,
        ids: Sequence[str],
        *,
        named: str | None = None,
        said: str | None = None,
        on_canceled: Callable[[set[str]], None] | None = None,
        kinds: Collection[str] | None = (),
    ) -> list[Row]:
        canceled: list[Row] = []
        try:
            for start in range(0, len(ids), _STOP_CHUNK):
                sql, params = in_clause(_CANCEL_ROWS, ids[start : start + _STOP_CHUNK])
                async with self._writing() as connection:
                    rows = await _fetch(connection, sql, (named, said, said, self._now(), *params))
                    if rows and on_canceled is not None:
                        on_canceled({str(row["type"]) for row in rows})
                    await self._record_runs(connection, rows, "canceled")
                if rows:
                    canceled.extend(rows)
                    self._stop_asked([str(row["id"]) for row in rows])
        finally:
            if canceled:
                self._say_a_run_ended()
                with calling_off(kinds):
                    await self._tell_settled(canceled)
                    await self._tell_canceled(canceled)
        return canceled

    async def _stop(
        self,
        reads: Sequence[tuple[str, tuple[object, ...]]],
        *,
        named: str | None = None,
        said: str | None = None,
        on_canceled: Callable[[set[str]], None] | None = None,
        kinds: Collection[str] | None = (),
    ) -> list[Row]:
        found: list[Row] = []
        for sql, params in reads:
            found.extend(await self._db.fetch_all(sql, params))
        if named is None and found:
            timed = {one.job_type for one in registered_schedules().values() if one.every}
            asked = (self._now(), json.dumps(sorted(kind for kind in timed if kind)))
            later = {row["id"] for row in await self._db.fetch_all(_PLACED_FOR_LATER, asked)}
            found = [row for row in found if row["id"] not in later]
        return await self._cancel_rows(
            _stop_order(found), named=named, said=said, on_canceled=on_canceled, kinds=kinds
        )

    async def _acted(self, ids: Sequence[str]) -> Acted:
        if len(ids) != 1:
            return Acted(len(ids))
        row = await self._db.fetch_one(_ONE_ROW, (ids[0],))
        return Acted(1, None if row is None else _to_job(row))

    async def _retry_rows(self, read: str, state: str) -> list[str]:
        ids = [str(row["id"]) for row in await self._db.fetch_all(read)]
        retried: list[str] = []
        for start in range(0, len(ids), _STOP_CHUNK):
            sql, params = in_clause(_RETRY_ROWS, ids[start : start + _STOP_CHUNK])
            async with self._writing() as connection:
                rows = await _fetch(connection, sql, (self._now(), *params, state))
            retried.extend(str(row["id"]) for row in rows)
        return retried

    async def cancel(
        self,
        job_id: str,
        *,
        on_canceled: Callable[[set[str]], None] | None = None,
        why: str | None = None,
    ) -> list[str]:
        said = None if why is None else _for_the_record(why)
        rows = await self._stop(
            [(_CANCEL_TREE, (job_id,))],
            named=job_id,
            said=said,
            on_canceled=on_canceled,
        )
        if not rows:
            return []
        if all(str(row["id"]) != job_id for row in rows):
            async with self._writing() as connection:
                await _fetch(connection, _CALL_OFF_THE_HEAD, (self._now(), job_id))
        head = await self._db.fetch_one(_ONE_ROW, (job_id,))
        if why is None and head is not None and "asset_id" not in json.loads(head["payload"]):
            await self._tell_called_off(rows)
        canceled = [row["id"] for row in rows]
        log.info("job.canceled", job_id=job_id, job_count=len(canceled))
        return canceled

    async def call_off_readers(self, asset_ids: Sequence[str]) -> dict[str, list[str]]:
        from sift.kernel.jobs.registry import outliving_job_types

        asked = (json.dumps(list(asset_ids)), json.dumps(sorted(outliving_job_types())))
        stopped: dict[str, list[str]] = {}
        for row in await self._db.fetch_all(_READING, asked):
            jobs = await self.cancel(str(row["id"]), why=CALLED_OFF)
            stopped.setdefault(str(row["asset_id"]), []).extend(jobs)
        if stopped:
            log.info("job.called_off_for_a_delete", files=len(stopped))
        return stopped

    async def clear_canceled(self, *, batch: int = _STOP_CHUNK) -> Acted:
        removed = 0
        one: Row | None = None
        for _ in range(_MOST_CLEAR_PASSES):
            async with self._writing() as connection:
                rows = await _fetch(connection, _CLEAR_ALL_CANCELED, (batch,))
                if not rows:
                    break
            removed += len(rows)
            one = rows[0]

        log.info("job.cleared_all_canceled", job_count=removed)
        return Acted(removed, _to_job(one) if one is not None and removed == 1 else None)

    async def cancel_everything(self) -> Acted:
        rows = await self._stop([(_CANCEL_EVERYTHING, ())], kinds=None)
        if not rows:
            return Acted(0)
        heads = sorted({str(row["root_id"]) for row in rows if row["root_id"] is not None})
        for start in range(0, len(heads), _HEADS_PER_ASK):
            sql, params = in_clause(_CALL_OFF_THE_HEADS, heads[start : start + _HEADS_PER_ASK])
            async with self._writing() as connection:
                await connection.execute(sql, (self._now(), *params))

        await self._tell_called_off(rows)
        log.info("job.canceled_everything", job_count=len(rows))
        return await self._acted([str(row["id"]) for row in rows])

    async def cancel_types(self, job_types: Collection[str], products: Collection[str] = ()) -> int:
        return (await self.stop_types(job_types, products)).rows

    async def stop_types(self, job_types: Collection[str], products: Collection[str] = ()) -> Acted:
        reads: list[tuple[str, tuple[object, ...]]] = []
        types, making = json.dumps(sorted(job_types)), json.dumps(sorted(products))
        if job_types:
            reads.append(
                (_CANCEL_FAMILY, (types, making)) if products else (_CANCEL_TYPES, (types,))
            )
        if products:
            reads.append((_CANCEL_PRODUCTS, (making,)))
        if not reads:
            return Acted(0)
        rows = await self._stop(reads, kinds=frozenset(job_types))
        await self._tell_called_off(rows, products)
        log.info("job.canceled_types", job_types=sorted(job_types), job_count=len(rows))
        return await self._acted([str(row["id"]) for row in rows])

    async def retry(self, job_id: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _RETRY, (self._now(), job_id))
            if not rows:
                return False

        log.info("job.retried", job_id=job_id)
        self._work_arrived_unknown()
        return True

    async def retry_failed(self) -> Acted:
        retried = await self._retry_rows(_RETRY_ALL_FAILED, "failed")
        if retried:
            log.info("job.retried_all", job_count=len(retried))
            self._work_arrived_unknown()
        return await self._acted(retried)

    async def retry_canceled(self) -> Acted:
        retried = await self._retry_rows(_RETRY_ALL_CANCELED, "canceled")
        if retried:
            log.info("job.retried_all_canceled", job_count=len(retried))
            self._work_arrived_unknown()
        return await self._acted(retried)

    async def clear_failed(self) -> Acted:
        ids = [str(row["id"]) for row in await self._db.fetch_all(_CLEAR_ALL_FAILED)]
        cleared: list[Row] = []
        for start in range(0, len(ids), _STOP_CHUNK):
            sql, params = in_clause(_CLEAR_FAILED_ROWS, ids[start : start + _STOP_CHUNK])
            async with self._writing() as connection:
                cleared.extend(await _fetch(connection, sql, params))
        if cleared:
            log.info("job.cleared_all_failed", job_count=len(cleared))
        return Acted(len(cleared), _to_job(cleared[0]) if len(cleared) == 1 else None)

    async def prune_settled(
        self,
        *,
        retention_seconds: int = SETTLED_RETENTION_SECONDS,
        parked_seconds: int = PARKED_RETENTION_SECONDS,
        batch: int = PRUNE_BATCH,
    ) -> int:
        now = int(self._now())
        cutoff = now - retention_seconds
        async with self._writing() as connection:
            cursor = await connection.execute(
                _PRUNE_SETTLED,
                {"cutoff": cutoff, "parked_cutoff": now - parked_seconds, "batch": batch},
            )
            removed = cursor.rowcount
        return max(removed, 0)
