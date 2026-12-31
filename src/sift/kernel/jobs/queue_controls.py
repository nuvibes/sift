# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operator's controls: cancel, stop everything, retry, clear, and the settled prune."""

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
#: How many rows one write of a bulk control takes. A stop of a whole import is hundreds of thousands
#: of rows, seconds of the writer in one statement, so they go a chunk at a time.
_STOP_CHUNK = 500

#: Why a task is stopped while its file is being deleted.
CALLED_OFF = "Its file is being deleted."

# The tasks running on some files, by the live rows' index by file, whose states are said word for word.
_READING = """
SELECT id, json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs INDEXED BY ix_jobs_live_asset
 WHERE json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))
   AND state IN ('queued', 'running', 'blocked', 'paused')
   AND state = 'running'
   AND type NOT IN (SELECT value FROM json_each(?))
"""

# Cancelling a parent cancels everything under it, however deep. A scan that spawns a probe per
# file leaves the user one thing to cancel, and they expect it to mean all of it. Read, then
# cancelled by `_CANCEL_ROWS`.
_CANCEL_TREE = """
WITH RECURSIVE tree(id) AS (
    SELECT id FROM jobs WHERE id = ?
   -- UNION, not UNION ALL: it dedups the visited ids, so a parent_id cycle in a restored or
   -- hand-edited database terminates the walk instead of recursing forever. A real job tree is
   -- acyclic, so the dedup changes nothing for it.
    UNION
    SELECT job.id FROM jobs job JOIN tree ON job.parent_id = tree.id
)
SELECT id, state, priority FROM jobs
 WHERE id IN (SELECT id FROM tree)
   AND state IN ('queued', 'running', 'blocked', 'paused')
"""

# A stop's rows by id, one chunk. The state is asked again, so a row that settled since the read
# stays settled; `why` lands on the named row only. The note goes: it is of the moment the row was
# canceled in, and what a job had done by then is written after (`say_on_canceled`).
_CANCEL_ROWS = """
UPDATE jobs
   SET state = 'canceled',
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = NULL,
       note = NULL,
       error = CASE WHEN id = ? AND ? IS NOT NULL THEN ? ELSE error END,
       updated_at = ?
 WHERE id IN (?*)
   AND state IN ('queued', 'running', 'blocked', 'paused')
RETURNING id, parent_id, root_id, type, started_at, note, requested_by,
          json_extract(payload, '$.products') AS products
"""

# A head that had finished when its family was stopped is called off with it, so a pass stopped
# halfway does not read as finished: only the job the stop named, and only when live work went.
_CALL_OFF_THE_HEAD = "UPDATE jobs SET state = 'canceled', updated_at = ? WHERE id = ? AND state = 'done' RETURNING id"

#: Settled jobs old enough to forget, taken from the leaves inward.
#:
#: `NOT EXISTS ... child` is what makes it safe: `parent_id` cascades, so taking only childless
#: rows means the cascade never reaches a row still running. Parked rows go at a window of their
#: own (`PARKED_RETENTION_SECONDS`). Age counts from the settling (`updated_at`). Each type's
#: newest run, and its newest run nobody pressed, is never taken: the scheduler and Tasks read the
#: last run off these rows. The ids are a subquery because `DELETE ... LIMIT` is a build option.
#: One arm per state, each from an index: done rows, nearly all of them, through the index that
#: holds them by when they settled, as the planner otherwise walks every done row of the week.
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

# The work of a job run again, without the lines its last run ended with (`access.job_lines` keeps
# them under `said`): the row would say them as this run's while it goes. The title stays.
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

# A row allowed no attempt (`record_settled`) ran inside a request and is never put back.
# What a retry of every failure takes. `failed` only, deliberately: a cancelled job was stopped by
# somebody on purpose, and sweeping those back into the queue would undo a decision rather than
# recover from a fault.
_RETRY_ALL_FAILED = "SELECT id FROM jobs WHERE state = 'failed' AND max_attempts > 0"

# The same for work somebody STOPPED: a separate statement, so retrying failures can never sweep a
# deliberate cancel back in.
_RETRY_ALL_CANCELED = "SELECT id FROM jobs WHERE state = 'canceled'"

# Either retry's rows by id, one chunk, only while still in the state the retry was asked for.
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

# Throwing away failures that will never succeed. Childless rows only, for `_PRUNE_SETTLED`'s
# reason: the cascade can then never take a running row. Nothing but `failed`. Read once, so a
# parent whose failures go in an earlier chunk is not taken by a later one.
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

# Throwing away stopped work, childless rows only (the cascade rule) and batched (one writer).
#: How many batches one clear may take: far past any library, so a press can never become a request
#: that never returns.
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

# Stopping the whole queue. Every cancellable state, `running` included: work is produced by work,
# so stopping only the waiting rows would leave the producer refilling them. A running job drops its
# work at its next heartbeat and its fenced writes cannot land; nothing is deleted, and a file
# never read is picked up by the next scan of its folder.
_CANCEL_EVERYTHING = """
SELECT id, state, priority FROM jobs
 WHERE state IN ('queued', 'running', 'blocked', 'paused')
"""

# A timed task's coming runs, which are no work under way: a pass's Cancel and Cancel all leave them
# at their moment. Placed again from now instead, a weekly backup canceled weekly would never run.
_PLACED_FOR_LATER = """
SELECT id FROM jobs INDEXED BY ix_jobs_queued_later
 WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ?
   AND timing IS NULL AND parent_id IS NULL AND requested_by IS NULL AND attempts = 0
   AND type IN (SELECT value FROM json_each(?))
"""

# A family's Cancel: its types, and apart from them every step making only its products. Two
# reads, so each starts from an index rather than one walking the table for the OR.
_CANCEL_TYPES = """
SELECT id, state, priority FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
"""

# The same of a pass whose products are known: a step of its types naming products and none of
# these is the work of the pass that makes them.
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

# The heads of the families that stop took work from, where the head itself had already finished:
# called off with their families, for the reason `_CALL_OFF_THE_HEAD` gives.
_CALL_OFF_THE_HEADS = (
    "UPDATE jobs SET state = 'canceled', updated_at = ? WHERE id IN (?*) AND state = 'done'"
)

#: How many heads one statement names: under SQLite's limit on bound values, with room to spare.
_HEADS_PER_ASK = 400

_HOLDS = "SELECT kind, name FROM job_holds"
_FORGET_HOLDS = "DELETE FROM job_holds"
_KEEP_HOLD = "INSERT INTO job_holds (kind, name) VALUES (?, ?)"


_ONE_ROW = "SELECT * FROM jobs WHERE id = ?"


def _stop_order(rows: Sequence[Row]) -> list[str]:
    """Running work first, since it queues more; then in the order a worker would claim it."""
    ordered = sorted(rows, key=lambda row: (row["state"] != "running", row["priority"], row["id"]))
    return list(dict.fromkeys(str(row["id"]) for row in ordered))


class Controls(HandOffs):
    """What a person does to the queue as a whole, and the housekeeping that forgets old rows."""

    async def holds(self) -> Pause:
        """What was paused when it was last written: the pool's pause at its start."""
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
        """Write the pause in place of the one kept, in one write."""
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
        """Cancel these rows `_STOP_CHUNK` at a time, the writer given back between chunks, each
        chunk's running jobs told as soon as it lands. `on_canceled` hears each chunk's kinds before
        its commit. The listeners are told after the last chunk, or the one before a failure;
        `kinds` is what the stop named (`called_off`)."""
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
        """Read the live rows a stop takes, off the writer, and cancel them in chunks, running
        work first so what produces more is stopped before the rest. Every cancel comes here; one
        that names no task (`named`) leaves the runs placed for later."""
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
        """What a press took, by the rows that are still there."""
        if len(ids) != 1:
            return Acted(len(ids))
        row = await self._db.fetch_one(_ONE_ROW, (ids[0],))
        return Acted(1, None if row is None else _to_job(row))

    async def _retry_rows(self, read: str, state: str) -> list[str]:
        """Queue again every row the read finds, a chunk at a time, while it is still `state`."""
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
        """Cancel a job and everything it spawned. Returns the ids actually cancelled.

        A running job's worker is told immediately (`listen_for_stops`), beats, finds the claim gone
        and drops it; nothing it writes meanwhile can land. `on_canceled` is told which kinds of job
        this stopped BEFORE the commit, so the work ledger cannot see a family drain untold. `why`
        is Sift's own reason, kept on the named row; a person's cancel gives none.
        """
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
        """Stop the tasks running on these files, so nothing of Sift's holds one open while it is
        deleted: the tasks stopped, by file, to be retried where the file stays after all."""
        # Looked up as it is asked: the registry loads this package.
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
        """Forget everything that was stopped. Returns what went.

        Loops because a tree comes apart leaf by leaf: only rows nothing hangs off are removed, so
        the cascade cannot take a running child, and a cancelled parent of FINISHED children stays.
        The writer is given back between batches.
        """
        removed = 0
        one: Row | None = None
        # A stop that guarantees an end (`_MOST_CLEAR_PASSES`).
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
        """Stop every job that has not finished. Returns what was stopped.

        Running and blocked work go too: work produces work, so stopping only what waits leaves the
        producer refilling the queue (`_CANCEL_EVERYTHING`). Nothing is deleted; what it costs is
        the machine time already spent. A timed task's coming run stays (`_PLACED_FOR_LATER`).
        """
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
        """`stop_types`, for a caller that wants only how many."""
        return (await self.stop_types(job_types, products)).rows

    async def stop_types(self, job_types: Collection[str], products: Collection[str] = ()) -> Acted:
        """Stop every unfinished job of these types, less the steps making only other `products`,
        and every step making only these: a family's or a sub-task's Cancel. What was stopped, and
        the task where it was one."""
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
        """Put a failed or cancelled job back in the queue, with a fresh set of attempts."""
        async with self._writing() as connection:
            rows = await _fetch(connection, _RETRY, (self._now(), job_id))
            if not rows:
                return False

        log.info("job.retried", job_id=job_id)
        self._work_arrived_unknown()
        return True

    async def retry_failed(self) -> Acted:
        """Put everything that failed back in the queue. Returns what went back.

        Failures arrive in batches (a reader fixed, a drive back, a codec installed), so one button.
        Cancelled work is left alone (see the statement).
        """
        retried = await self._retry_rows(_RETRY_ALL_FAILED, "failed")
        if retried:
            log.info("job.retried_all", job_count=len(retried))
            self._work_arrived_unknown()
        return await self._acted(retried)

    async def retry_canceled(self) -> Acted:
        """Put everything that was stopped back in the queue. Returns what went back.

        The other half of `cancel_everything`: what was stopped already has its row and payload, so
        it is offered again without re-reading the folders. Cancelled only: a decision taken back is
        not work that broke. `attempts` restart at nought, as with every retry here.
        """
        retried = await self._retry_rows(_RETRY_ALL_CANCELED, "canceled")
        if retried:
            log.info("job.retried_all_canceled", job_count=len(retried))
            self._work_arrived_unknown()
        return await self._acted(retried)

    async def clear_failed(self) -> Acted:
        """Forget everything that failed. Returns what went.

        For failures that cannot succeed (a card that was not there, a share gone): `failed` is the
        one terminal state nothing ages out. The rows go rather than being marked.
        """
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
        """Forget finished jobs older than the retention window, and parked ones older than their
        own longer window (`PARKED_RETENTION_SECONDS`). Returns how many rows went.

        Bounded (`PRUNE_BATCH`): the watchdog runs it again in thirty seconds. Counted by the
        queue's own clock, from when each row SETTLED (`_PRUNE_SETTLED`).
        """
        now = int(self._now())
        cutoff = now - retention_seconds
        async with self._writing() as connection:
            cursor = await connection.execute(
                _PRUNE_SETTLED,
                {"cutoff": cutoff, "parked_cutoff": now - parked_seconds, "batch": batch},
            )
            removed = cursor.rowcount
        return max(removed, 0)
