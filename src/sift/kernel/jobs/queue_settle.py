# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sift.kernel.ids import new_id
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_handoffs import HandOffs
from sift.kernel.jobs.queue_rows import (
    PAUSE_WITHDRAWN,
    STOP_TO_PAUSE,
    Beat,
    Ending,
    JobState,
    WaitsFor,
    _check_payload,
    _fetch,
    _for_the_record,
    _products_named,
)
from sift.kernel.jobs.quiet_hours import AT_NOW
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY, DEFAULT_PRIORITY
from sift.kernel.log import get_logger
from sift.kernel.presses import Pressed, record_pressed

log = get_logger("sift.kernel.jobs.queue")
_COMPLETE = """
UPDATE jobs
   SET state = 'done',
       stop_wanted = NULL,
       progress = 1.0,
       claimed_by = NULL,
       heartbeat_at = NULL,
       error = NULL,
       note = COALESCE(?, note),
       ending = ?,
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING id, parent_id, type, started_at, note, requested_by
"""

_RECORD_SETTLED = """
INSERT INTO jobs (id, parent_id, type, state, priority, payload, progress, attempts, max_attempts,
                  error, note, created_at, updated_at, units, started_at, requested_by, timing,
                  root_id, ending)
VALUES (?, NULL, ?, ?, ?, ?, 1.0, 1, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
RETURNING id, parent_id, type, started_at, note, requested_by, error
"""

BACKGROUND_TURN = 8

PAUSED_FOR_BENCHMARK = "benchmark"

PAUSED_WITH_ITS_KIND = "held"

PAUSE_CHUNK = 2_000

_FAIL = """
UPDATE jobs
   SET state = CASE
           WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused'
           WHEN attempts >= max_attempts THEN 'failed'
           ELSE 'queued'
       END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       attempts = CASE
           WHEN stop_wanted IN ('pause', 'benchmark') THEN MAX(attempts - 1, 0) ELSE attempts
       END,
       error = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN NULL ELSE ? END,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       updated_at = ?,
       run_after = CASE
           WHEN stop_wanted IN ('pause', 'benchmark') OR attempts >= max_attempts THEN run_after
           ELSE COALESCE(?, run_after)
       END
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING state, id, parent_id, type, started_at, note, requested_by, error
"""

_FAIL_PERMANENTLY = """
UPDATE jobs
   SET state = 'failed',
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = NULL,
       error = ?,
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING id, parent_id, type, started_at, note, requested_by, error
"""

_BLOCK = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted = 'pause' THEN 'paused' ELSE 'blocked' END,
       waits_for = CASE WHEN stop_wanted = 'pause' THEN NULL ELSE ? END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = NULL,
       error = ?,
       attempts = MAX(attempts - 1, 0),
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING state
"""

_HOLD = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused' ELSE 'queued' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       error = ?,
       attempts = MAX(attempts - 1, 0),
       run_after = ?,
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING id
"""

_LEAVE_TO_THE_ONE_WAITING = """
DELETE FROM jobs
 WHERE id = ? AND state = 'running' AND claimed_by = ?
   AND parent_id IS NULL AND requested_by IS NULL
   AND NOT EXISTS (SELECT 1 FROM jobs child WHERE child.parent_id = jobs.id)
   AND NOT EXISTS (SELECT 1 FROM job_plan p WHERE p.job_id = jobs.id)
   AND EXISTS (SELECT 1 FROM jobs other
                WHERE other.type = jobs.type AND other.payload = jobs.payload
                  AND other.state IN ('queued', 'running', 'blocked', 'paused')
                  AND other.state = 'queued')
RETURNING id
"""

_GIVE_WAY = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused' ELSE 'queued' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       attempts = MAX(attempts - 1, 0),
       run_after = NULL,
       storage = ?,
       error = COALESCE(?, error),
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING type, priority
"""

_WAITING_STORAGES = """
SELECT id, storage, json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs INDEXED BY ix_jobs_state_by_id
 WHERE state = 'queued' AND id > ?
 ORDER BY id
 LIMIT ?
"""

_WRITE_STORAGE = """
UPDATE jobs SET storage = ?
 WHERE id IN (SELECT value FROM json_each(?)) AND state = 'queued'
"""

_PAUSE_WAITING = """
UPDATE jobs SET state = 'paused', stop_wanted = ?, updated_at = ?
 WHERE id = ?
   AND (state = 'queued' OR (state = 'paused' AND stop_wanted = 'benchmark' AND ? IS NULL))
RETURNING id
"""

_ASK_TO_PAUSE = (
    "UPDATE jobs SET stop_wanted = ?, updated_at = ? "
    "WHERE id = ? AND state = 'running' AND (? = 'pause' OR COALESCE(stop_wanted, '') <> 'pause')"
    " RETURNING id"
)

_PAUSE_RUNNING = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('resume', 'held') THEN 'queued' ELSE 'paused' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       attempts = MAX(attempts - 1, 0),
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING id
"""

_RUNNING_NOW = """
SELECT id, type, json_extract(payload, '$.products') AS products, stop_wanted
  FROM jobs WHERE state = 'running'
"""

_ASK_WITH_ITS_KIND = """
UPDATE jobs SET stop_wanted = 'held', updated_at = ?
 WHERE id IN (SELECT value FROM json_each(?)) AND state = 'running'
   AND (stop_wanted IS NULL OR stop_wanted = 'resume')
RETURNING id
"""

_UNASK_WITH_ITS_KIND = """
UPDATE jobs SET stop_wanted = 'resume', updated_at = ?
 WHERE id IN (SELECT value FROM json_each(?)) AND state = 'running' AND stop_wanted = 'held'
RETURNING id
"""

_PUT_BACK = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused' ELSE 'queued' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       attempts = MAX(attempts - 1, 0),
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING id
"""

_RESUME = (
    "UPDATE jobs SET state = 'queued', error = NULL, stop_wanted = NULL, run_after = NULL, "
    "updated_at = ? WHERE id = ? AND state = 'paused' RETURNING id, parent_id"
)

_RESUME_AFTER_BENCHMARK = (
    "UPDATE jobs SET state = 'queued', error = NULL, stop_wanted = NULL, run_after = NULL, "
    "updated_at = ? WHERE id IN (SELECT id FROM jobs WHERE state = 'paused' "
    "AND stop_wanted = 'benchmark' LIMIT ?) RETURNING id, parent_id"
)

_UNASK_AFTER_BENCHMARK = (
    "UPDATE jobs SET stop_wanted = 'resume', updated_at = ? "
    "WHERE state = 'running' AND stop_wanted = 'benchmark' RETURNING id"
)

_UNASK_PAUSE = (
    "UPDATE jobs SET stop_wanted = 'resume', updated_at = ? "
    "WHERE id = ? AND state = 'running' AND stop_wanted IN ('pause', 'benchmark') RETURNING id"
)

_UNBLOCK = (
    "UPDATE jobs SET state = 'queued', error = NULL, waits_for = NULL, updated_at = ? "
    "WHERE state = 'blocked' AND (? IS NULL OR type = ?)"
    " AND (? IS NULL OR waits_for = ?) RETURNING id"
)

_HEARTBEAT = (
    "UPDATE jobs SET heartbeat_at = ?, updated_at = ? "
    "WHERE id = ? AND state = 'running' AND claimed_by = ? RETURNING stop_wanted"
)

_SET_PROGRESS = (
    "UPDATE jobs SET progress = ?, note = COALESCE(?, note), updated_at = ? "
    "WHERE id = ? AND state = 'running' AND claimed_by = ? RETURNING id"
)

_SET_UNITS = (
    "UPDATE jobs SET units = ?, updated_at = ? "
    "WHERE id = ? AND state = 'running' AND claimed_by = ? RETURNING id"
)

_SET_NOTE = (
    "UPDATE jobs SET note = ?, updated_at = ? "
    "WHERE id = ? AND state = 'running' AND claimed_by = ? RETURNING id"
)
_ADD_TO_WEIGHT = """
UPDATE jobs
   SET payload = json_set(payload, '$.each."' || ? || '"',
                          COALESCE(json_extract(payload, '$.each."' || ? || '"'), 0) + ?),
       updated_at = ?
 WHERE id = (SELECT root_id FROM jobs WHERE id = ? AND state = 'running' AND claimed_by = ?)
   AND json_type(payload, '$.each') = 'object'
RETURNING id
"""
_SET_WEIGHT = """
UPDATE jobs
   SET payload = json_remove(
         CASE WHEN json_type(payload, '$.each') = 'object'
              THEN json_set(payload, '$.each."' || ? || '"', ? + (
                     SELECT COUNT(*) FROM jobs AS j, json_each(j.payload, '$.products') AS p
                      WHERE j.root_id = jobs.id AND j.state = 'done'
                        AND json_type(j.payload, '$.asset_id') = 'text' AND p.value = ?))
              ELSE payload END,
         '$.weighed_as_walked'),
       updated_at = ?
 WHERE id = (SELECT root_id FROM jobs WHERE id = ? AND state = 'running' AND claimed_by = ?)
RETURNING id
"""
_WEIGHED_WHOLE = """
UPDATE jobs
   SET payload = json_remove(payload, '$.weighed_as_walked'), updated_at = ?
 WHERE id = (SELECT root_id FROM jobs WHERE id = ? AND state = 'running' AND claimed_by = ?)
RETURNING id
"""
_CARRY_FORWARD = (
    "UPDATE jobs SET payload = ?, updated_at = ? "
    "WHERE id = ? AND state = 'running' AND claimed_by = ? RETURNING id"
)

_SAY_ON_CANCELED = (
    "UPDATE jobs SET payload = ?, note = ?, updated_at = ? "
    "WHERE id = ? AND state = 'canceled' RETURNING id"
)

_RECLAIM_EXHAUSTED = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused' ELSE 'failed' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       error = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN error ELSE ? END,
       updated_at = ?
 WHERE state = 'running'
   AND (? IS NULL OR heartbeat_at IS NULL OR heartbeat_at < ?)
   AND attempts >= max_attempts
   AND id NOT IN (SELECT value FROM json_each(?))
RETURNING id, parent_id, type, state
"""

_HANDED_BACK = (
    "Sift restarted during this task, so it added the task to the queue again. This"
    " doesn't count as a retry."
)
_STOPPING = (
    "Sift closed during this task. If it didn't finish, Sift adds it to the queue"
    " again without counting a retry."
)
_STOPPING_BEGINS = (_STOPPING, "Sift was stopping while this ran")
_MARK_STOPPING = "UPDATE jobs SET note = ? WHERE state = 'running' RETURNING id"
_REFUND_STOPPED = "UPDATE jobs SET attempts = MAX(attempts - 1, 0) WHERE state = 'running' AND note LIKE ? RETURNING id"

_REFUND_IN_HAND = """
UPDATE jobs SET attempts = MAX(attempts - 1, 0)
 WHERE state = 'running' AND id IN (SELECT value FROM json_each(?))
RETURNING id
"""

_RELEASE_RUNNING = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused' ELSE 'queued' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       attempts = MAX(attempts - 1, 0),
       note = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN note ELSE ? END,
       updated_at = ?
 WHERE state = 'running'
RETURNING id
"""

_RECLAIM_REQUEUE = """
UPDATE jobs
   SET state = CASE WHEN stop_wanted IN ('pause', 'benchmark') THEN 'paused' ELSE 'queued' END,
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = CASE WHEN stop_wanted = 'benchmark' THEN stop_wanted END,
       updated_at = ?
 WHERE state = 'running'
   AND (? IS NULL OR heartbeat_at IS NULL OR heartbeat_at < ?)
   AND attempts < max_attempts
   AND id NOT IN (SELECT value FROM json_each(?))
RETURNING id
"""


class Settling(HandOffs):
    async def complete(
        self,
        job_id: str,
        worker_id: str,
        *,
        pressed: Pressed | None = None,
        ending: Ending | None = None,
        said: str | None = None,
    ) -> bool:
        async with self._writing() as connection:
            now = self._now()
            note = None if said is None else _for_the_record(said)
            rows = await _fetch(connection, _COMPLETE, (note, ending, now, job_id, worker_id))
            if not rows:
                return False
            await self._record_runs(connection, rows, "done")
            if pressed is not None:
                await record_pressed(connection, pressed, finished_at=int(now))

        log.info("job.done", job_id=job_id, worker_id=worker_id, ending=ending)
        await self._tell_ended(job_id)
        await self._tell_settled(rows)
        return True

    def now(self) -> int:
        return self._now()

    async def record_settled(
        self,
        job_type: str,
        payload: Mapping[str, Any],
        *,
        units: int,
        started_at: int,
        requested_by: str | None = None,
        note: str | None = None,
        error: str | None = None,
        ending: Ending | None = None,
    ) -> str:
        body = dict(payload)
        _check_payload(body)
        job_id = new_id()
        state = JobState.FAILED if error is not None else JobState.DONE
        async with self._writing() as connection:
            now = self._now()
            rows = await _fetch(
                connection,
                _RECORD_SETTLED,
                (
                    job_id,
                    job_type,
                    str(state),
                    DEFAULT_PRIORITY,
                    json.dumps(body),
                    None if error is None else _for_the_record(error),
                    None if note is None else _for_the_record(note),
                    started_at,
                    max(int(now), started_at),
                    max(0, units),
                    started_at,
                    requested_by,
                    None if requested_by is None else AT_NOW,
                    job_id,
                    ending,
                ),
            )
            await self._record_runs(connection, rows, str(state))
        log.info("job.recorded", job_id=job_id, job_type=job_type, state=str(state))
        await self._tell_ended(job_id)
        await self._tell_settled(rows)
        return job_id

    async def fail(
        self,
        job_id: str,
        worker_id: str,
        error: str,
        *,
        permanent: bool = False,
        retry_in: float | None = None,
        expected: bool = False,
    ) -> JobState | None:
        message = _for_the_record(error)
        now = self._now()
        retry_at = None if retry_in is None else int(now + retry_in)

        async with self._writing() as connection:
            if permanent:
                rows = await _fetch(
                    connection, _FAIL_PERMANENTLY, (message, now, job_id, worker_id)
                )
            else:
                rows = await _fetch(connection, _FAIL, (message, now, retry_at, job_id, worker_id))
            if not rows:
                return None

            state = JobState.FAILED if permanent else JobState(rows[0]["state"])
            if state is JobState.FAILED:
                await self._record_runs(connection, rows, "failed")

        if state is JobState.FAILED:
            await self._tell_ended(job_id)
            await self._tell_settled(rows)

        if state is JobState.PAUSED:
            log.info("job.paused", job_id=job_id, worker_id=worker_id)
            return state

        said = log.debug if expected else log.warning
        said(
            "job.failed" if state is JobState.FAILED else "job.retrying",
            job_id=job_id,
            worker_id=worker_id,
            error=message,
        )
        return state

    async def block(self, job_id: str, worker_id: str, reason: str, waits_for: WaitsFor) -> bool:
        asked = (waits_for, _for_the_record(reason), self._now(), job_id, worker_id)
        async with self._writing() as connection:
            rows = await _fetch(connection, _BLOCK, asked)
        if not rows:
            return False

        log.info(f"job.{rows[0]['state']}", job_id=job_id, worker_id=worker_id)
        return True

    async def hold(
        self,
        job_id: str,
        worker_id: str,
        reason: str,
        *,
        retry_in: float,
        one_waits: bool = False,
    ) -> bool:
        now = self._now()
        async with self._writing() as connection:
            rows = (
                await _fetch(connection, _LEAVE_TO_THE_ONE_WAITING, (job_id, worker_id))
                if one_waits
                else []
            ) or await _fetch(
                connection,
                _HOLD,
                (_for_the_record(reason), int(now + retry_in), now, job_id, worker_id),
            )
        if not rows:
            return False
        log.info("job.held", job_id=job_id, worker_id=worker_id, retry_in=retry_in)
        return True

    async def give_way(
        self, job_id: str, worker_id: str, storage: str, *, said: str | None = None
    ) -> bool:
        reason = None if said is None else _for_the_record(said)
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _GIVE_WAY, (storage, reason, self._now(), job_id, worker_id)
            )
        if not rows:
            return False
        self.reads_its_file.add(str(rows[0]["type"]))
        if int(rows[0]["priority"]) >= BACKGROUND_PRIORITY:
            self._since_background = BACKGROUND_TURN - 1
        log.info("job.gave_way", job_id=job_id, worker_id=worker_id, storage=storage)
        return True

    async def waiting_storages(
        self, after: str, limit: int
    ) -> list[tuple[str, str | None, str | None]]:
        rows = await self._db.fetch_all(_WAITING_STORAGES, (after, limit))
        return [(row["id"], row["asset_id"], row["storage"]) for row in rows]

    async def write_storage(self, job_ids: Sequence[str], storage: str | None) -> int:
        async with self._db.write() as connection:
            cursor = await connection.execute(_WRITE_STORAGE, (storage, json.dumps(list(job_ids))))
            return cursor.rowcount

    async def unblock(
        self, *, job_type: str | None = None, waiting_for: WaitsFor | None = None
    ) -> list[str]:
        which = (job_type, job_type, waiting_for, waiting_for)
        async with self._writing() as connection:
            rows = await _fetch(connection, _UNBLOCK, (self._now(), *which))

        released = [row["id"] for row in rows]
        if released:
            log.info(
                "job.unblocked",
                job_count=len(released),
                job_type=job_type,
                waiting_for=waiting_for,
            )
            self._work_arrived_unknown()
        return released

    async def pause(self, job_id: str, *, for_benchmark: bool = False) -> bool:
        now = self._now()
        word = PAUSED_FOR_BENCHMARK if for_benchmark else STOP_TO_PAUSE
        async with self._writing() as connection:
            held = word if for_benchmark else None
            rows = await _fetch(connection, _PAUSE_WAITING, (held, now, job_id, held))
            asked = False
            if not rows:
                rows = await _fetch(connection, _ASK_TO_PAUSE, (word, now, job_id, word))
                asked = bool(rows)

        if not rows:
            return False
        log.info("job.pause", job_id=job_id, asked_to_stop=asked)
        if asked:
            self._stop_asked([job_id])
        return True

    async def pause_running(self, job_id: str, worker_id: str, reason: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _PAUSE_RUNNING, (self._now(), job_id, worker_id))
        if not rows:
            return False

        log.info("job.paused", job_id=job_id, worker_id=worker_id, reason=reason)
        return True

    async def follow_the_pause(self, pause: Pause) -> None:
        from sift.kernel.jobs.registry import made_by

        rows = await self._db.fetch_all(_RUNNING_NOW)
        to_ask: list[str] = []
        to_let_go: list[str] = []
        stopping: set[str] = set()
        for row in rows:
            kind = str(row["type"])
            held = pause.holds(kind, await made_by(kind, _products_named(row["products"])))
            if held:
                stopping.add(str(row["id"]))
            if held and row["stop_wanted"] in (None, PAUSE_WITHDRAWN):
                to_ask.append(str(row["id"]))
            elif not held and row["stop_wanted"] == PAUSED_WITH_ITS_KIND:
                to_let_go.append(str(row["id"]))
        told: list[str] = []
        for sql, ids in ((_ASK_WITH_ITS_KIND, to_ask), (_UNASK_WITH_ITS_KIND, to_let_go)):
            if ids:
                async with self._writing() as connection:
                    changed = await _fetch(connection, sql, (self._now(), json.dumps(ids)))
                told += [str(row["id"]) for row in changed]
        if told:
            log.info("jobs.pause_followed", asked=len(to_ask), let_go=len(to_let_go))
            self._stop_asked(told)
        if pause != Pause():
            self._pause_waits_for(stopping)

    async def put_back(self, job_id: str, worker_id: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _PUT_BACK, (self._now(), job_id, worker_id))
        return bool(rows)

    async def resume(self, job_id: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _RESUME, (self._now(), job_id))
            if not rows:
                unasked = await _fetch(connection, _UNASK_PAUSE, (self._now(), job_id))
                if not unasked:
                    return False
                log.info("job.pause_withdrawn", job_id=job_id)
                self._stop_asked([job_id])
                return True

        log.info("job.resumed", job_id=job_id)
        self._work_arrived_unknown()
        return True

    async def resume_after_benchmark(self, *, chunk: int = PAUSE_CHUNK) -> list[str]:
        async with self._writing() as connection:
            unasked = await _fetch(connection, _UNASK_AFTER_BENCHMARK, (self._now(),))
        if unasked:
            self._stop_asked([str(row["id"]) for row in unasked])
        resumed: list[str] = []
        while True:
            async with self._writing() as connection:
                rows = await _fetch(connection, _RESUME_AFTER_BENCHMARK, (self._now(), chunk))
            resumed += [str(row["id"]) for row in rows]
            if len(rows) < chunk:
                self._work_arrived_unknown()
                return resumed

    async def beat(self, job_id: str, worker_id: str) -> Beat | None:
        now = self._now()
        async with self._db.write() as connection:
            rows = await _fetch(connection, _HEARTBEAT, (now, now, job_id, worker_id))
        if not rows:
            return None
        if (job_id, worker_id) in self.in_hand:
            self.in_hand[job_id, worker_id] = now
        stop = rows[0]["stop_wanted"]
        if stop is None or stop == PAUSE_WITHDRAWN:
            return Beat(stop=None)
        a_pause = stop in (PAUSED_FOR_BENCHMARK, PAUSED_WITH_ITS_KIND)
        return Beat(stop=STOP_TO_PAUSE if a_pause else str(stop))

    async def set_progress(
        self, job_id: str, worker_id: str, fraction: float, *, note: str | None = None
    ) -> bool:
        value = min(1.0, max(0.0, fraction))
        said = None if note is None else _for_the_record(note)
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_PROGRESS, (value, said, self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def set_units(self, job_id: str, worker_id: str, units: int) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_UNITS, (max(0, units), self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def set_note(self, job_id: str, worker_id: str, note: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_NOTE, (_for_the_record(note), self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def carry_forward(self, job_id: str, worker_id: str, payload: Mapping[str, Any]) -> bool:
        body = dict(payload)
        _check_payload(body)
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _CARRY_FORWARD, (json.dumps(body), self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def say_on_canceled(self, job_id: str, payload: Mapping[str, Any], note: str) -> bool:
        body = dict(payload)
        _check_payload(body)
        async with self._writing() as connection:
            rows = await _fetch(
                connection,
                _SAY_ON_CANCELED,
                (json.dumps(body), _for_the_record(note), self._now(), job_id),
            )
        if rows:
            await self._tell_ended(job_id)
        return bool(rows)

    async def add_to_weight(self, job_id: str, worker_id: str, added: Mapping[str, int]) -> bool:
        now = self._now()
        changed = False
        async with self._writing() as connection:
            for key, count in added.items():
                if count > 0:
                    params = (key, key, count, now, job_id, worker_id)
                    changed = bool(await _fetch(connection, _ADD_TO_WEIGHT, params)) or changed
        return changed

    async def set_weight(self, job_id: str, worker_id: str, lacking: Mapping[str, int]) -> bool:
        now = self._now()
        changed = False
        async with self._writing() as connection:
            for key, count in lacking.items():
                params = (key, max(0, count), key, now, job_id, worker_id)
                changed = bool(await _fetch(connection, _SET_WEIGHT, params)) or changed
        return changed

    async def weighed_whole(self, job_id: str, worker_id: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _WEIGHED_WHOLE, (self._now(), job_id, worker_id))
        return bool(rows)

    async def mark_stopping(self) -> list[str]:
        async with self._writing() as connection:
            rows = await _fetch(connection, _MARK_STOPPING, (_STOPPING,))
        return [str(row["id"]) for row in rows]

    async def refund_stopped(self) -> list[str]:
        async with self._writing() as connection:
            rows = [
                row
                for begins in _STOPPING_BEGINS
                for row in await _fetch(connection, _REFUND_STOPPED, (f"{begins}%",))
            ]
        return [str(row["id"]) for row in rows]

    async def refund_in_hand(self, job_ids: Sequence[str]) -> list[str]:
        if not job_ids:
            return []
        async with self._writing() as connection:
            rows = await _fetch(connection, _REFUND_IN_HAND, (json.dumps(list(job_ids)),))
        return [str(row["id"]) for row in rows]

    async def release_running(self) -> list[str]:
        async with self._writing() as connection:
            rows = await _fetch(connection, _RELEASE_RUNNING, (_HANDED_BACK, self._now()))
        ids = [str(row["id"]) for row in rows]
        if ids:
            log.info("jobs.released", job_count=len(ids))
        return ids

    def quiet_in_hand(self, stale_after: int) -> frozenset[str]:
        quiet_before = self._now() - stale_after
        return frozenset(held[0] for held, at in self.in_hand.items() if at < quiet_before)

    async def reclaim(
        self, *, stale_after: int | None, error: str, spare: Collection[str] = ()
    ) -> tuple[list[str], list[str]]:
        now = self._now()
        stale_before = None if stale_after is None else now - stale_after
        left = json.dumps(sorted(self.settling.union(spare)))

        async with self._writing() as connection:
            exhausted = await _fetch(
                connection,
                _RECLAIM_EXHAUSTED,
                (_for_the_record(error), now, stale_before, stale_before, left),
            )
            requeued = await _fetch(
                connection, _RECLAIM_REQUEUE, (now, stale_before, stale_before, left)
            )
        for row in exhausted:
            await self._tell_ended(str(row["id"]))
        settled = [row for row in exhausted if row["state"] == "failed"]
        if stale_after is None:
            self._settled_at_start.extend(settled)
        else:
            await self._tell_settled(settled)
        if requeued:
            self._work_arrived_unknown()
        return [row["id"] for row in requeued], [row["id"] for row in exhausted]
