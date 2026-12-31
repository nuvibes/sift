# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finishing and running: done, failed, parked, held, paused and resumed, the heartbeat, the hand-back."""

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
# A job's progress is its own handler's; its children's are counted in `job_family_tallies`.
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

# A run that finished inside a request, written already settled. No attempt is allowed it
# (`max_attempts = 0`), so no retry puts it back in the line: what it did has already happened.
_RECORD_SETTLED = """
INSERT INTO jobs (id, parent_id, type, state, priority, payload, progress, attempts, max_attempts,
                  error, note, created_at, updated_at, units, started_at, requested_by, timing,
                  root_id, ending)
VALUES (?, NULL, ?, ?, ?, ?, 1.0, 1, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
RETURNING id, parent_id, type, started_at, note, requested_by, error
"""

#: Of the claims that take work neither pressed nor in the background while background work also
#: waits, which one in how many goes to the background work. Half as often as a storage's lane turns
#: to a lower kind of reader (`lanes.ORDINARY_TURN`): what waits there is somebody's file, and what
#: waits here nobody asked for, so an import pays at most an eighth and a pass always moves.
BACKGROUND_TURN = 8

#: A benchmark's pause, kept on the paused row so a boot after a run cut short resumes it.
PAUSED_FOR_BENCHMARK = "benchmark"

#: Asked of a running job by a pause of its kind of work, or of every task. It lands waiting rather
#: than paused: the pause holds waiting work already (`holding.Holding`), and Resume lets it go.
PAUSED_WITH_ITS_KIND = "held"

#: Rows paused or started again for a benchmark per write, so no other writer waits long.
PAUSE_CHUNK = 2_000

# Retry or give up, decided in the statement rather than a read-then-write. A pause that was asked
# for wins over both, read from the row rather than the worker's memory so a pause asked between the
# last heartbeat and the raise counts; its attempt goes back and its error goes.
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
       -- A retry that waits (`backoff`) lands queued for later; the old row decides, as above.
       run_after = CASE
           WHEN stop_wanted IN ('pause', 'benchmark') OR attempts >= max_attempts THEN run_after
           ELSE COALESCE(?, run_after)
       END
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING state, id, parent_id, type, started_at, note, requested_by, error
"""

# No retry can fix this, so it fails immediately. A pause asked meanwhile does not save it: its
# Resume would fail again for the same reason.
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

# Waiting is not attempting, so the attempt taken at claim time is handed back.
_BLOCK = """
UPDATE jobs
   SET state = 'blocked',
       claimed_by = NULL,
       heartbeat_at = NULL,
       stop_wanted = NULL,
       error = ?,
       attempts = MAX(attempts - 1, 0),
       updated_at = ?
 WHERE id = ? AND state = 'running' AND claimed_by = ?
RETURNING id
"""

# Held for a while, for `JobHeld`: back in the line with its attempt handed back, not claimable
# before `run_after`. A pause asked for meanwhile wins, as it does over a failure.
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

# Held while a row just like it waits already: that one does the work, so this one goes. Never one a
# person pressed, one with a family, or one that began a plan.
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

# Gave way on a full lane (`lanes.GaveWay`): back in the line as it was, its attempt handed back,
# marked with the storage so the claim passes it over until that lane has a place. A pause asked
# meanwhile wins, as it does over a hold.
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

# The next stretch of the waiting rows, oldest first, each with the asset it names and the storage
# written for it.
_WAITING_STORAGES = """
SELECT id, storage, json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs INDEXED BY ix_jobs_state_by_id
 WHERE state = 'queued' AND id > ?
 ORDER BY id
 LIMIT ?
"""

# A row claimed since it was read keeps what its own read finds.
_WRITE_STORAGE = """
UPDATE jobs SET storage = ?
 WHERE id IN (SELECT value FROM json_each(?)) AND state = 'queued'
"""

# Pausing a job nobody has started: immediately, as there is no handler to ask.
_PAUSE_QUEUED = (
    "UPDATE jobs SET state = 'paused', stop_wanted = ?, updated_at = ? "
    "WHERE id = ? AND state = 'queued' RETURNING id"
)

# Pausing a RUNNING job is a request beside the row, not a write to its state, which is what a
# cancel does. A benchmark's word never replaces a person's pause.
_ASK_TO_PAUSE = (
    "UPDATE jobs SET stop_wanted = ?, updated_at = ? "
    "WHERE id = ? AND state = 'running' AND (? = 'pause' OR COALESCE(stop_wanted, '') <> 'pause')"
    " RETURNING id"
)

# The landing, fenced on the claim, its attempt handed back for `_BLOCK`'s reason: `paused`, unless
# a Resume WITHDREW the request while the handler wound down (`_UNASK_PAUSE`), or its kind of work
# was paused (`PAUSED_WITH_ITS_KIND`).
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

# What runs now, for a pause of a kind of work to ask or let go of.
_RUNNING_NOW = """
SELECT id, type, json_extract(payload, '$.products') AS products, stop_wanted
  FROM jobs WHERE state = 'running'
"""

# Neither a person's pause of one row nor a benchmark's is replaced.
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

# A claim made as its kind was being paused, whose handler has not begun: back as it was.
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

# Starting it again: payload, attempts and priority kept; `run_after` and the old `error` cleared.
_RESUME = (
    "UPDATE jobs SET state = 'queued', error = NULL, stop_wanted = NULL, run_after = NULL, "
    "updated_at = ? WHERE id = ? AND state = 'paused' RETURNING id, parent_id"
)

_RESUME_AFTER_BENCHMARK = (
    "UPDATE jobs SET state = 'queued', error = NULL, stop_wanted = NULL, run_after = NULL, "
    "updated_at = ? WHERE id IN (SELECT id FROM jobs WHERE state = 'paused' "
    "AND stop_wanted = 'benchmark' LIMIT ?) RETURNING id, parent_id"
)

# Resuming a job whose pause has not landed yet withdraws the request; the handler then runs on or
# lands as queued (`_PAUSE_RUNNING`).
_UNASK_PAUSE = (
    "UPDATE jobs SET stop_wanted = 'resume', updated_at = ? "
    "WHERE id = ? AND state = 'running' AND stop_wanted IN ('pause', 'benchmark') RETURNING id"
)

#: The type is bound TWICE, both the same value: positional binding has no other way to say "every
#: type" when none is named; so are the words a row waits with, matched as `_PARKED_UNTIL_UNLOCKED`.
_UNBLOCK = (
    "UPDATE jobs SET state = 'queued', error = NULL, updated_at = ? "
    "WHERE state = 'blocked' AND (? IS NULL OR type = ?)"
    " AND (? IS NULL OR substr(error, 1, length(?)) = ?) RETURNING id"
)

# The heartbeat also answers whether anybody is asking the job to stop: the only channel there is.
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
# A run's weight per product (`each` on its top row) raised by what a running step of it handed
# out beyond it; fenced on that step's claim, and only on a top that carries a weight.
_ADD_TO_WEIGHT = """
UPDATE jobs
   SET payload = json_set(payload, '$.each."' || ? || '"',
                          COALESCE(json_extract(payload, '$.each."' || ? || '"'), 0) + ?),
       updated_at = ?
 WHERE id = (SELECT root_id FROM jobs WHERE id = ? AND state = 'running' AND claimed_by = ?)
   AND json_type(payload, '$.each') = 'object'
RETURNING id
"""
# A run pressed before its count was kept, given its count: its weight per product is what its
# file tasks have made since it began and what still lacks it now, and it is weighed. A top that carries no weight (a whole run) only drops the mark.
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
# A run whose walk has ended weighs what it handed out: its weight is whole as it stands.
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

# Reclaim, in two halves: attempts left goes back in the line, none left is failed. `? IS NULL`
# serves both callers: boot passes no cut-off (every running row is an orphan), the watchdog one.
# The two WHEREs are one predicate written twice and must stay so; a test asserts they agree.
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

# Handing work back on an orderly shutdown without charging an attempt; a crash still charges one.
_HANDED_BACK = (
    "Sift restarted during this task, so it added the task to the queue again. This"
    " doesn't count as a retry."
)
#: Written on every running row the moment an orderly stop begins: whatever cuts the stop short
#: after that (a grace that runs out, a watchdog) was not the job's own crash, and the next boot
#: hands the attempt back by this note.
_STOPPING = (
    "Sift closed during this task. If it didn't finish, Sift adds it to the queue"
    " again without counting a retry."
)
#: How every wording of that note begins: a row an earlier version marked is handed back too.
_STOPPING_BEGINS = (_STOPPING, "Sift was stopping while this ran")
_MARK_STOPPING = "UPDATE jobs SET note = ? WHERE state = 'running' RETURNING id"
_REFUND_STOPPED = "UPDATE jobs SET attempts = MAX(attempts - 1, 0) WHERE state = 'running' AND note LIKE ? RETURNING id"

# The same of the rows a stop could not mark, by the ids it wrote down (`recovery`).
_REFUND_IN_HAND = """
UPDATE jobs SET attempts = MAX(attempts - 1, 0)
 WHERE state = 'running' AND id IN (SELECT value FROM json_each(?))
RETURNING id
"""

# A job ASKED TO PAUSE lands `paused` here and in both reclaims, so "pause it, then quit" does not
# come back running, and its note is left alone.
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
    """Everything a running job's worker writes, and how its row lands."""

    async def complete(
        self,
        job_id: str,
        worker_id: str,
        *,
        pressed: Pressed | None = None,
        ending: Ending | None = None,
        said: str | None = None,
    ) -> bool:
        """Mark a running job done, `ending` as it did with `said` for its note. False means the
        job was no longer this worker's to finish.

        `pressed` is who pressed the pass this job ran over one file, written in the same
        transaction (`kernel.presses`): a job marked done whose press is not recorded, or the
        other way round, would be a file's History naming the wrong person for its last look.
        """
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
        """The queue's clock, for a caller timing a run it will `record_settled`."""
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
        """Write down a run that finished inside a request, so it is listed as any run is: done,
        `ending` as it did, or failed with `error`. Never claimed or retried; pruned as any settled
        row. Its id."""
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
        """Record a failure. Returns the state the job landed in, or None if it was not ours.

        Attempts left: back to `queued`, not claimed for `retry_in` seconds where given; none, or
        `permanent`: `failed`; asked to pause: `paused`, its attempt handed back (`_FAIL` decides
        all three). The message is scrubbed on its way in (`_for_the_record`). An `expected` end
        is said at debug: its run's last line counts them (`gone`).
        """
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
            # Not a failure at all: somebody had asked this job to stop, and the handler stopped,
            # untidily, but it stopped. See `_FAIL`.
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

    async def block(self, job_id: str, worker_id: str, reason: str) -> bool:
        """Park a running job until someone logs in. False if it was not ours."""
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _BLOCK, (_for_the_record(reason), self._now(), job_id, worker_id)
            )
        if not rows:
            return False

        log.info("job.blocked", job_id=job_id, worker_id=worker_id)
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
        """Put a running job back in the line for `retry_in` seconds, its attempt handed back, or
        with `one_waits` leave the work to a row just like it that waits already. See `JobHeld`.
        False if it was not ours."""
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
        """Put a running job back in the line, its attempt handed back, passed over while
        `storage`'s lane is full or it is not answering, `said` on its row where given. False if it
        was not ours. Its type is one whose rows wait for their storage from now on."""
        reason = None if said is None else _for_the_record(said)
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _GIVE_WAY, (storage, reason, self._now(), job_id, worker_id)
            )
        if not rows:
            return False
        self.reads_its_file.add(str(rows[0]["type"]))
        if int(rows[0]["priority"]) >= BACKGROUND_PRIORITY:
            # It had the background's claim and ran nothing: the turn is owed still.
            self._since_background = BACKGROUND_TURN - 1
        log.info("job.gave_way", job_id=job_id, worker_id=worker_id, storage=storage)
        return True

    async def waiting_storages(
        self, after: str, limit: int
    ) -> list[tuple[str, str | None, str | None]]:
        """The next `limit` waiting rows past the id `after`: each id, the asset it names, if any,
        and the storage written for it."""
        rows = await self._db.fetch_all(_WAITING_STORAGES, (after, limit))
        return [(row["id"], row["asset_id"], row["storage"]) for row in rows]

    async def write_storage(self, job_ids: Sequence[str], storage: str | None) -> int:
        """Write the storage these waiting rows' files are on; how many were still waiting. Nothing
        on screen shows it, so no dashboard is told."""
        async with self._db.write() as connection:
            cursor = await connection.execute(_WRITE_STORAGE, (storage, json.dumps(list(job_ids))))
            return cursor.rowcount

    async def unblock(
        self, *, job_type: str | None = None, waiting_for: str | None = None
    ) -> list[str]:
        """Return blocked jobs to the queue, and say which ones went.

        A caller that has supplied ONE thing names the work waiting for it, by its type or by the
        words it waits with (`waiting_for`, how they begin): any other parked work would be
        claimed, run and parked again on every event.
        """
        words = (waiting_for, waiting_for, waiting_for)
        async with self._writing() as connection:
            rows = await _fetch(connection, _UNBLOCK, (self._now(), job_type, job_type, *words))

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
        """Stop a job somebody means to start again. False when there was nothing to stop.

        A waiting job is paused outright; a RUNNING one is asked (`_ASK_TO_PAUSE`) and lands
        `paused` when its attempt ends, or done if it ignores `stopping()`. One row, not a tree.
        `for_benchmark` marks the row (`PAUSED_FOR_BENCHMARK`).
        """
        now = self._now()
        word = PAUSED_FOR_BENCHMARK if for_benchmark else STOP_TO_PAUSE
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _PAUSE_QUEUED, (word if for_benchmark else None, now, job_id)
            )
            asked = False
            if not rows:
                rows = await _fetch(connection, _ASK_TO_PAUSE, (word, now, job_id, word))
                asked = bool(rows)

        if not rows:
            return False
        log.info("job.pause", job_id=job_id, asked_to_stop=asked)
        if asked:
            # Running: the handler hears it now rather than at its next heartbeat.
            self._stop_asked([job_id])
        return True

    async def pause_running(self, job_id: str, worker_id: str, reason: str) -> bool:
        """Park a running job that was asked to pause, once its handler has stopped. False if it
        was not ours: the same fence every other write a worker makes carries."""
        async with self._writing() as connection:
            rows = await _fetch(connection, _PAUSE_RUNNING, (self._now(), job_id, worker_id))
        if not rows:
            return False

        log.info("job.paused", job_id=job_id, worker_id=worker_id, reason=reason)
        return True

    async def follow_the_pause(self, pause: Pause) -> None:
        """Ask every running job this pause holds to stop where it can, and withdraw that from every
        one it no longer holds. Safe to ask again: a row already asked is left."""
        # Looked up as it is asked: the registry loads this package.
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
        """Put a job claimed as its kind was being paused back in the line, not begun."""
        async with self._writing() as connection:
            rows = await _fetch(connection, _PUT_BACK, (self._now(), job_id, worker_id))
        return bool(rows)

    async def resume(self, job_id: str) -> bool:
        """Put a paused job back in the line, exactly as it was. False if it was not paused.

        The same job and not a new one: same payload, same attempts already spent, same priority.
        Only `run_after` and the interrupted attempt's `error` go (see `_RESUME`).
        """
        async with self._writing() as connection:
            rows = await _fetch(connection, _RESUME, (self._now(), job_id))
            if not rows:
                # Asked to pause and still running: withdraw the request. See `_UNASK_PAUSE`.
                unasked = await _fetch(connection, _UNASK_PAUSE, (self._now(), job_id))
                if not unasked:
                    return False
                log.info("job.pause_withdrawn", job_id=job_id)
                # Heard now for the same reason a pause is: a handler that read "pause" and is
                # about to wind up should read the withdrawal first if it can.
                self._stop_asked([job_id])
                return True

        log.info("job.resumed", job_id=job_id)
        self._work_arrived_unknown()
        return True

    async def resume_after_benchmark(self, *, chunk: int = PAUSE_CHUNK) -> list[str]:
        """Start again every row a benchmark paused, after it or at the boot after it. Their ids."""
        resumed: list[str] = []
        while True:
            async with self._writing() as connection:
                rows = await _fetch(connection, _RESUME_AFTER_BENCHMARK, (self._now(), chunk))
            resumed += [str(row["id"]) for row in rows]
            if len(rows) < chunk:
                self._work_arrived_unknown()
                return resumed

    async def beat(self, job_id: str, worker_id: str) -> Beat | None:
        """Say the job is still alive, and hear back whether anything is asking it to stop.

        None means it is no longer this worker's: a worker whose job was requeued under it learns so
        here and stops. A `Beat` carrying a word is somebody asking it to stop (`_HEARTBEAT`).
        """
        now = self._now()
        async with self._db.write() as connection:
            rows = await _fetch(connection, _HEARTBEAT, (now, now, job_id, worker_id))
        if not rows:
            return None
        if (job_id, worker_id) in self.in_hand:
            self.in_hand[job_id, worker_id] = now
        stop = rows[0]["stop_wanted"]
        # A withdrawn pause is not a request; the handler that never noticed it simply carries on.
        if stop is None or stop == PAUSE_WITHDRAWN:
            return Beat(stop=None)
        # A handler hears one pause, whoever asked.
        a_pause = stop in (PAUSED_FOR_BENCHMARK, PAUSED_WITH_ITS_KIND)
        return Beat(stop=STOP_TO_PAUSE if a_pause else str(stop))

    async def heartbeat(self, job_id: str, worker_id: str) -> bool:
        """Whether the job is still this worker's. `beat` above, for a caller that only asks that."""
        return await self.beat(job_id, worker_id) is not None

    async def set_progress(
        self, job_id: str, worker_id: str, fraction: float, *, note: str | None = None
    ) -> bool:
        """Record how far along a job is, as a fraction between 0 and 1, and the sentence that says
        the same where there is one."""
        value = min(1.0, max(0.0, fraction))
        said = None if note is None else _for_the_record(note)
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_PROGRESS, (value, said, self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def set_units(self, job_id: str, worker_id: str, units: int) -> bool:
        """Record how many files a running job is about, once the handler knows."""
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_UNITS, (max(0, units), self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def set_note(self, job_id: str, worker_id: str, note: str) -> bool:
        """Record what a job did, in a sentence, for whoever asked for it.

        Fenced on the claim like every write a handler makes, and scrubbed and bounded exactly as an
        error is: a note is written to be read, so it is likelier than an error to name something.
        """
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_NOTE, (_for_the_record(note), self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def carry_forward(self, job_id: str, worker_id: str, payload: Mapping[str, Any]) -> bool:
        """Write a running job's payload anew: the work still to do when it is handed back at a
        stop, so its next run starts there. Fenced on the claim, and checked as `enqueue` checks."""
        body = dict(payload)
        _check_payload(body)
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _CARRY_FORWARD, (json.dumps(body), self._now(), job_id, worker_id)
            )
        return bool(rows)

    async def say_on_canceled(self, job_id: str, payload: Mapping[str, Any], note: str) -> bool:
        """Write what a job had done by the time it was canceled, on its row while that still says
        canceled: the claim went with the cancel, so `carry_forward` and `set_note` write nothing."""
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
        """Raise the weight per product the run this running job belongs to carries on its top
        row, by what it handed out beyond it. False where the run carries none."""
        now = self._now()
        changed = False
        async with self._writing() as connection:
            for key, count in added.items():
                if count > 0:
                    params = (key, key, count, now, job_id, worker_id)
                    changed = bool(await _fetch(connection, _ADD_TO_WEIGHT, params)) or changed
        return changed

    async def set_weight(self, job_id: str, worker_id: str, lacking: Mapping[str, int]) -> bool:
        """Weigh the run this running job belongs to by a count, in one write: per product what it
        has made so far and `lacking` now."""
        now = self._now()
        changed = False
        async with self._writing() as connection:
            for key, count in lacking.items():
                params = (key, max(0, count), key, now, job_id, worker_id)
                changed = bool(await _fetch(connection, _SET_WEIGHT, params)) or changed
        return changed

    async def weighed_whole(self, job_id: str, worker_id: str) -> bool:
        """Say the run this running job belongs to carries its whole weight: its walk has ended."""
        async with self._writing() as connection:
            rows = await _fetch(connection, _WEIGHED_WHOLE, (self._now(), job_id, worker_id))
        return bool(rows)

    async def mark_stopping(self) -> list[str]:
        """Say on every running row that an orderly stop has begun, before the workers are
        waited for: a stop cut short charges nothing at the next boot. Returns their ids."""
        async with self._writing() as connection:
            rows = await _fetch(connection, _MARK_STOPPING, (_STOPPING,))
        return [str(row["id"]) for row in rows]

    async def refund_stopped(self) -> list[str]:
        """Give back the attempt of each row still running that an orderly stop had marked:
        called at boot, before the reclaim. Returns their ids."""
        async with self._writing() as connection:
            rows = [
                row
                for begins in _STOPPING_BEGINS
                for row in await _fetch(connection, _REFUND_STOPPED, (f"{begins}%",))
            ]
        return [str(row["id"]) for row in rows]

    async def refund_in_hand(self, job_ids: Sequence[str]) -> list[str]:
        """Give back the attempt of each of these rows still running. Returns their ids."""
        if not job_ids:
            return []
        async with self._writing() as connection:
            rows = await _fetch(connection, _REFUND_IN_HAND, (json.dumps(list(job_ids)),))
        return [str(row["id"]) for row in rows]

    async def release_running(self) -> list[str]:
        """Hand back every job still in flight, without charging it an attempt. Returns their ids.

        On the way out of an orderly shutdown, once the workers have had their grace: what is left
        was interrupted by the restart, not by anything wrong with it.
        """
        async with self._writing() as connection:
            rows = await _fetch(connection, _RELEASE_RUNNING, (_HANDED_BACK, self._now()))
        ids = [str(row["id"]) for row in rows]
        if ids:
            log.info("jobs.released", job_count=len(ids))
        return ids

    def quiet_in_hand(self, stale_after: int) -> frozenset[str]:
        """The jobs a worker of this process holds whose heartbeat has been quiet that long."""
        quiet_before = self._now() - stale_after
        return frozenset(held[0] for held, at in self.in_hand.items() if at < quiet_before)

    async def reclaim(
        self, *, stale_after: int | None, error: str, spare: Collection[str] = ()
    ) -> tuple[list[str], list[str]]:
        """Take running jobs back from workers that are not coming back.

        `stale_after` of None takes every running job (boot, where nothing can be running); a number
        takes those whose heartbeat has been quiet that long (the watchdog). Returns (requeued,
        failed): a job out of attempts is failed, since one that hangs its worker hangs the next.
        The jobs in `spare` are left.
        """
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
