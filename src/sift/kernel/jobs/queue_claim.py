# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking work out: the claim, the caps it honours, and what has the queue to itself."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import TypedDict

from sift.kernel.db import Connection, Row, in_clause
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_by_product import NOTHING_BY_PRODUCT, ByProduct, HeldByProduct
from sift.kernel.jobs.queue_rows import Job, _fetch, _to_job
from sift.kernel.jobs.queue_settle import BACKGROUND_TURN, PAUSE_CHUNK, PAUSED_FOR_BENCHMARK
from sift.kernel.jobs.switchboard import QuietHold
from sift.kernel.jobs.tuning import (
    BACKGROUND_PRIORITY,
    JUST_CHANGED_PRIORITY,
    WAITED_ON_PRIORITY,
)
from sift.kernel.lanes import expect, full_storages, rows_wait
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger("sift.kernel.jobs.queue")

_NOTHING_PAUSED = Pause()

#: Whether a worker's next claim would be something a person pressed: anything queued and claimable
#: at the waited-on urgency or better, one seek of `ix_jobs_claim_by_id`. Asked by the process's own
#: loops before each piece of housekeeping, so nothing a person waits on shares the database.
_SOMEBODY_WAITING = """
SELECT EXISTS (SELECT 1 FROM jobs
                WHERE state = 'queued' AND priority <= ?
                  AND (run_after IS NULL OR run_after <= ?)) AS waiting
"""

# The claim. `attempts` goes up on the attempt, not on the failure, so a job whose handler takes the
# process down still runs out of attempts and stops. One seek per kind of work and timing that
# waits (`ix_jobs_claim_heads`), so a claim reads a few dozen rows however long the queue and
# whatever is at its cap; and the rows put off to a moment now past (`ix_jobs_queued_later`), which
# go before the work of their urgency that never waited: a settle asked for during a run runs in it.
# Then the read (the scan family: a file's first step) up to its cap, so files keep arriving, and
# every other worker on the oldest work: no kind waits while another runs. Held products are read
# row by row.
# A row whose file's storage is known (`storage`) is outside the heads: while that storage's lane is
# full (`:full`) the rows of the types that read their file (`:reads`) are passed over without being
# read, and the rest are sought per storage, kind and timing (`ix_jobs_given_way`), in the same order
# as the heads. The storages are found by a seek each (`stored`), never a read of their rows.
# On the background's turn (`:turn`, `BACKGROUND_TURN`) each kind's first row at the background's
# urgency is sought as well, and goes after everything a person waits on and before the rest.
# A walk somebody pressed goes before older pressed work and a scan of what just changed (`:urgent`),
# while no pressed walk runs: one row that brings a folder in never waits out thousands of per-file
# rows. At its type's cap it runs beside a walk nobody pressed (`:pressed`), unless that one walks
# its root.
# The pass over every folder names no root and hands the walks out: known by its type (`:every`).
# The tasks a pause of products leaves free are given by id (`:free`, `queue_by_product`).
_CLAIM = """
WITH RECURSIVE stored(storage) AS (
     SELECT MIN(storage) FROM jobs INDEXED BY ix_jobs_given_way
      WHERE state = 'queued' AND storage IS NOT NULL AND run_after IS NULL
     UNION ALL
     SELECT (SELECT MIN(later.storage) FROM jobs AS later INDEXED BY ix_jobs_given_way
              WHERE later.state = 'queued' AND later.storage IS NOT NULL
                AND later.run_after IS NULL AND later.storage > stored.storage)
       FROM stored WHERE stored.storage IS NOT NULL
)
UPDATE jobs
   SET state = 'running',
       claimed_by = :worker,
       heartbeat_at = :now,
       attempts = attempts + 1,
       error = NULL,
       note = NULL,
       stop_wanted = NULL,
       updated_at = :now,
       started_at = :now
 WHERE id = (
       SELECT id FROM jobs
        WHERE id IN (
              SELECT (SELECT head.id FROM jobs AS head INDEXED BY ix_jobs_claim_heads
                       WHERE head.state = 'queued' AND head.run_after IS NULL
                         AND head.storage IS NULL
                         AND head.type = kind.type AND head.timing IS kind.timing
                         AND head.priority >= band.least
                         AND (:products IS NULL
                              OR (head.type NOT IN (SELECT value FROM json_each(:unnamed))
                                 AND NOT EXISTS (SELECT 1 FROM json_each(head.payload, '$.products')))
                              OR EXISTS (SELECT 1 FROM json_each(head.payload, '$.products') AS made
                                          WHERE made.value NOT IN (SELECT value FROM json_each(:products))))
                       ORDER BY head.priority, head.id
                       LIMIT 1)
                FROM (SELECT tally.type AS type, timing.value AS timing
                        FROM job_tallies AS tally,
                             (SELECT NULL AS value UNION ALL SELECT 'now' UNION ALL SELECT 'quiet')
                             AS timing
                       WHERE tally.state = 'queued' AND tally.n > 0
                         AND tally.type NOT IN (SELECT value FROM json_each(:capped))) AS kind,
                     (SELECT 0 AS least UNION ALL SELECT :background WHERE :turn) AS band
               WHERE :open OR NOT (kind.timing IS 'quiet'
                                   OR (kind.timing IS NULL
                                       AND kind.type IN (SELECT value FROM json_each(:quiet))))
              UNION ALL
              SELECT (SELECT gave.id FROM jobs AS gave INDEXED BY ix_jobs_given_way
                       WHERE gave.state = 'queued' AND gave.storage = lane.storage
                         AND gave.type = kind.type AND gave.timing IS kind.timing
                         AND gave.priority >= band.least
                         AND gave.run_after IS NULL
                         AND (:products IS NULL
                              OR (gave.type NOT IN (SELECT value FROM json_each(:unnamed))
                                 AND NOT EXISTS (SELECT 1 FROM json_each(gave.payload, '$.products')))
                              OR EXISTS (SELECT 1 FROM json_each(gave.payload, '$.products') AS made
                                          WHERE made.value NOT IN (SELECT value FROM json_each(:products))))
                       ORDER BY gave.priority, gave.id
                       LIMIT 1)
                FROM stored AS lane,
                     (SELECT tally.type AS type, timing.value AS timing
                        FROM job_tallies AS tally,
                             (SELECT NULL AS value UNION ALL SELECT 'now' UNION ALL SELECT 'quiet')
                             AS timing
                       WHERE tally.state = 'queued' AND tally.n > 0
                         AND tally.type NOT IN (SELECT value FROM json_each(:capped))) AS kind,
                     (SELECT 0 AS least UNION ALL SELECT :background WHERE :turn) AS band
               WHERE lane.storage IS NOT NULL
                 AND (lane.storage NOT IN (SELECT value FROM json_each(:full))
                      OR kind.type NOT IN (SELECT value FROM json_each(:reads)))
                 AND (:open OR NOT (kind.timing IS 'quiet'
                                    OR (kind.timing IS NULL
                                        AND kind.type IN (SELECT value FROM json_each(:quiet)))))
              UNION ALL
              SELECT due.id FROM jobs AS due INDEXED BY ix_jobs_queued_later
               WHERE due.state = 'queued' AND due.run_after IS NOT NULL AND due.run_after <= :now
                 AND (due.storage IS NULL OR due.storage NOT IN (SELECT value FROM json_each(:full))
                      OR due.type NOT IN (SELECT value FROM json_each(:reads)))
                 AND due.type NOT IN (SELECT value FROM json_each(:capped))
                 AND (:open OR NOT (COALESCE(due.timing, '') = 'quiet'
                                    OR (due.timing IS NULL
                                        AND due.type IN (SELECT value FROM json_each(:quiet)))))
                 AND (:products IS NULL
                      OR (due.type NOT IN (SELECT value FROM json_each(:unnamed))
                         AND NOT EXISTS (SELECT 1 FROM json_each(due.payload, '$.products')))
                      OR EXISTS (SELECT 1 FROM json_each(due.payload, '$.products') AS made
                                  WHERE made.value NOT IN (SELECT value FROM json_each(:products))))
              UNION ALL
              SELECT freed.id FROM json_each(:free) AS look CROSS JOIN jobs AS freed ON freed.id = look.value
               WHERE +freed.state = 'queued'
                 AND (freed.run_after IS NULL OR freed.run_after <= :now)
                 AND (freed.storage IS NULL OR freed.storage NOT IN (SELECT value FROM json_each(:full))
                      OR freed.type NOT IN (SELECT value FROM json_each(:reads)))
                 AND (:open OR NOT (COALESCE(freed.timing, '') = 'quiet'
                                    OR (freed.timing IS NULL
                                        AND freed.type IN (SELECT value FROM json_each(:quiet)))))
              UNION ALL
              SELECT (SELECT asked.id FROM jobs AS asked INDEXED BY ix_jobs_by_type
                       WHERE asked.state = 'queued' AND asked.run_after IS NULL
                         AND asked.type = beside.value
                         AND (asked.storage IS NULL
                              OR asked.storage NOT IN (SELECT value FROM json_each(:full)))
                         AND (json_type(asked.payload, '$.paths') IS NOT NULL
                              OR json_type(asked.payload, '$.folder_id') IS NOT NULL)
                         AND (:open OR NOT (COALESCE(asked.timing, '') = 'quiet'
                                            OR (asked.timing IS NULL
                                                AND asked.type IN (SELECT value FROM json_each(:quiet)))))
                       ORDER BY asked.priority, asked.id
                       LIMIT 1)
                FROM json_each(:beside) AS beside
              UNION ALL
              SELECT (SELECT walk.id FROM jobs AS walk INDEXED BY ix_jobs_by_type
                       WHERE walk.state = 'queued' AND walk.run_after IS NULL
                         AND walk.type = pressed.value AND walk.timing = 'now'
                         AND (walk.storage IS NULL
                              OR walk.storage NOT IN (SELECT value FROM json_each(:full)))
                         AND json_type(walk.payload, '$.root_id') = 'text'
                         AND json_type(walk.payload, '$.asset_id') IS NULL
                         AND NOT EXISTS (
                             SELECT 1 FROM jobs AS going INDEXED BY ix_jobs_by_type
                              WHERE going.type = walk.type AND going.state = 'running'
                                AND json_type(going.payload, '$.paths') IS NULL
                                AND json_type(going.payload, '$.folder_id') IS NULL
                                AND json_extract(going.payload, '$.root_id')
                                    = json_extract(walk.payload, '$.root_id'))
                       ORDER BY walk.priority, walk.id
                       LIMIT 1)
                FROM json_each(:pressed) AS pressed
        )
        ORDER BY CASE WHEN type IN (SELECT value FROM json_each(:walking)) AND timing IS 'now'
                       AND (json_type(payload, '$.root_id') = 'text'
                            OR type IN (SELECT value FROM json_each(:every)))
                       AND json_type(payload, '$.asset_id') IS NULL
                      THEN MIN(priority, :urgent) - 0.5
                      WHEN :turn AND priority >= :background
                      THEN :waited_on + priority / 10000.0
                      ELSE priority END,
                 run_after IS NULL, run_after,
                 type NOT IN (SELECT value FROM json_each(:reading)), id
        LIMIT 1
 )
RETURNING *
"""


def reading_types() -> list[str]:
    """The job types that read files or walk folders."""
    from sift.kernel.jobs.worker_pool import registered_families

    return sorted(kind for kind, family in registered_families().items() if family is Family.SCAN)


def walk_giving_types() -> str:
    """The types that hand out a walk of every folder, as `:every` takes them."""
    from sift.kernel.jobs.registry import walk_giving_job_types

    return json.dumps(sorted(walk_giving_job_types()))


def _kept_types() -> frozenset[str]:
    from sift.kernel.jobs.registry import kept_for_job_types

    return kept_for_job_types()


class _Beside(TypedDict):
    """The walks at their cap with a place beside it, as `claim_parameters` takes them."""

    beside: list[str]
    pressed: list[str]
    walk_pressed: bool


def claim_parameters(
    worker_id: str,
    now: int,
    capped: Collection[str],
    quiet: tuple[bool, str],
    products: str | None,
    beside: Collection[str] = (),
    full: Collection[str] = (),
    pressed: Collection[str] = (),
    walk_pressed: bool = False,
    reads: Collection[str] = (),
    turn: bool = False,
    by_product: HeldByProduct = NOTHING_BY_PRODUCT,
) -> dict[str, object]:
    """`_CLAIM`'s parameters: the types at their cap, quiet hours (open, types), the held products,
    the walks at their cap whose one place beside it is free (`_ASKED_RUNNING`), the storages whose
    lane is full (`lanes.full_storages`), the walks at their cap a pressed one may run beside,
    whether a pressed walk runs already, so the next waits its turn, the types that read their file
    and so wait for its storage, whether the background has its turn (`BACKGROUND_TURN`), and what
    a pause of products holds and leaves free (`queue_by_product`)."""
    reading = reading_types()
    return {
        "reading": json.dumps(reading),
        "worker": worker_id,
        "now": now,
        "capped": json.dumps(sorted({*capped, *by_product.types})),
        "open": quiet[0],
        "quiet": quiet[1],
        "products": products,
        "unnamed": json.dumps(by_product.unnamed),
        "free": json.dumps([one for one, kind, _ in by_product.free if kind not in capped]),
        "every": walk_giving_types(),
        "beside": json.dumps(sorted(beside)),
        "full": json.dumps(sorted(full)),
        "pressed": json.dumps(sorted(pressed)),
        "walking": json.dumps([] if walk_pressed else reading),
        "urgent": JUST_CHANGED_PRIORITY,
        "reads": json.dumps(sorted(reads)),
        "turn": turn,
        "background": BACKGROUND_PRIORITY,
        "waited_on": WAITED_ON_PRIORITY,
    }


# The kinds with rows waiting for a full storage, each with that storage: a seek for each pair.
_BEHIND_A_LANE = """
SELECT kind.value AS type, lane.value AS storage
  FROM json_each(:reads) AS kind, json_each(:full) AS lane
 WHERE EXISTS (SELECT 1 FROM jobs AS held INDEXED BY ix_jobs_given_way
                WHERE held.state = 'queued' AND held.storage = lane.value
                  AND held.type = kind.value AND held.run_after IS NULL)
"""


# A walk somebody or the watcher asked for (some named files, or one folder) runs beside a whole
# walk at its type's cap, in one place of its own (`narrow`), and a whole one a person pressed in
# another (`pressed`), a folder pressed included: what fills those places now, of these types.
_ASKED_RUNNING = """
SELECT type,
       json_type(payload, '$.paths') IS NOT NULL
       OR json_type(payload, '$.folder_id') IS NOT NULL AS narrow,
       timing IS 'now' AS pressed
  FROM jobs INDEXED BY ix_jobs_by_type
 WHERE type IN (SELECT value FROM json_each(?)) AND state = 'running'
   AND json_type(payload, '$.asset_id') IS NULL
   AND (json_type(payload, '$.root_id') = 'text' OR json_type(payload, '$.paths') IS NOT NULL
        OR json_type(payload, '$.folder_id') IS NOT NULL)
"""

# The pressed walk the claim takes next, ahead of its place by urgency and age (`_CLAIM`): the head
# of each of these types' pressed rows, where it is a walk, a seek each. None while one is running.
_WALK_NEXT = """
SELECT walk.id, walk.priority
  FROM json_each(:reading) AS kind
  JOIN jobs AS walk ON walk.id = (
       SELECT head.id FROM jobs AS head INDEXED BY ix_jobs_claim_heads
        WHERE head.state = 'queued' AND head.run_after IS NULL AND head.storage IS NULL
          AND head.type = kind.value AND head.timing = 'now'
        ORDER BY head.priority, head.id
        LIMIT 1)
 WHERE (json_type(walk.payload, '$.root_id') = 'text'
        OR walk.type IN (SELECT value FROM json_each(:every)))
   AND json_type(walk.payload, '$.asset_id') IS NULL
   AND NOT EXISTS (
       SELECT 1 FROM jobs AS going INDEXED BY ix_jobs_by_type
        WHERE going.type IN (SELECT value FROM json_each(:reading)) AND going.state = 'running'
          AND going.timing = 'now' AND json_type(going.payload, '$.root_id') = 'text'
          AND json_type(going.payload, '$.asset_id') IS NULL)
 ORDER BY walk.priority, walk.id
 LIMIT 1
"""

# Which of those types wait as walks (a root and no file, as `_TO_READ` reads a walk): one seek of
# each type's oldest waiting row, so a type of per-file rows is never read through for an asked-for
# walk it cannot hold.
_WALKS_WAITING = """
SELECT kind.value AS type FROM json_each(?) AS kind
 WHERE (SELECT json_type(walk.payload, '$.asset_id') IS NULL FROM jobs AS walk
         WHERE walk.type = kind.value AND walk.state = 'queued'
         ORDER BY walk.id LIMIT 1)
"""

_RUNNING_BY_TYPE = (
    "SELECT type, COUNT(*) AS running FROM jobs WHERE state = 'running' GROUP BY type"
)

# THE QUEUE TO ITSELF: whether a job of a type that has it (`worker_pool._EXCLUSIVE`) runs or waits
# claimable now. Asked inside the write lock, so a seek of `ix_jobs_by_type` per type and state.
_EXCLUSIVE_HELD = """
SELECT state FROM jobs
 WHERE type IN (?*)
   AND unlikely(state IN ('running', 'queued'))
   AND (state = 'running' OR run_after IS NULL OR run_after <= ?)
"""

# The claim of named types only: an exclusive one waiting, or what a pause of everything leaves to
# run (`registry._WATCHED`). `+priority` keeps the planner on the types' own waiting rows rather than
# every waiting row in claim order, inside the write lock.
_CLAIM_ONLY = """
UPDATE jobs
   SET state = 'running',
       claimed_by = ?,
       heartbeat_at = ?,
       attempts = attempts + 1,
       error = NULL,
       note = NULL,
       stop_wanted = NULL,
       updated_at = ?,
       started_at = ?
 WHERE id = (
       SELECT id FROM jobs
        WHERE state = 'queued' AND (run_after IS NULL OR run_after <= ?)
          AND type IN (?*)
          AND (? OR NOT (COALESCE(timing, '') = 'quiet'
                         OR (timing IS NULL AND type IN (SELECT value FROM json_each(?)))))
        ORDER BY +priority, id
        LIMIT 1
 )
RETURNING *
"""

# A walk of named files, of a kind of walk with a place for one, or work a worker is kept for.
_SMALL_WALK = """state = 'queued' AND (run_after IS NULL OR run_after <= :now)
   AND type IN (SELECT value FROM json_each(:types))
   AND (type IN (SELECT value FROM json_each(:kept)) OR json_type(payload, '$.paths') IS NOT NULL)"""

_SMALL_WALK_WAITS = splice(
    "SELECT 1 FROM jobs INDEXED BY ix_jobs_by_type WHERE {{SMALL}} LIMIT 1", SMALL=_SMALL_WALK
)

_CLAIM_SMALL_WALK = splice(
    """
UPDATE jobs
   SET state = 'running',
       claimed_by = :worker,
       heartbeat_at = :now,
       attempts = attempts + 1,
       error = NULL,
       note = NULL,
       stop_wanted = NULL,
       updated_at = :now,
       started_at = :now
 WHERE id = (
       SELECT id FROM jobs
        WHERE {{SMALL}}
          AND (storage IS NULL OR storage NOT IN (SELECT value FROM json_each(:full)))
          AND (:open OR NOT (COALESCE(timing, '') = 'quiet'
                             OR (timing IS NULL AND type IN (SELECT value FROM json_each(:quiet)))))
        ORDER BY +priority, id
        LIMIT 1
 )
RETURNING *
""",
    SMALL=_SMALL_WALK,
)

# What a benchmark holds back: every waiting row the claim would take now, but its own kind.
_PAUSE_CLAIMABLE = """
UPDATE jobs SET state = 'paused', stop_wanted = ?, updated_at = ?
 WHERE id IN (
       SELECT id FROM jobs
        WHERE state = 'queued' AND (run_after IS NULL OR run_after <= ?)
          AND type NOT IN (?*)
          AND (? OR NOT (COALESCE(timing, '') = 'quiet'
                         OR (timing IS NULL AND type IN (SELECT value FROM json_each(?)))))
        LIMIT ?
 )
RETURNING id
"""


async def _claim_only(
    connection: Connection, worker_id: str, now: int, types: Sequence[str], hold: tuple[bool, str]
) -> Job | None:
    """`_CLAIM_ONLY` for these types."""
    sql, params = in_clause(_CLAIM_ONLY, types)
    rows = await _fetch(connection, sql, (worker_id, now, now, now, now, *params, *hold))
    return _claimed(rows, worker_id)


def _claimed(rows: Sequence[Row], worker_id: str) -> Job | None:
    """The row a claim took, as a job, logged; None where it took nothing."""
    if not rows:
        return None
    job = _to_job(rows[0])
    log.info(
        "job.claimed",
        job_id=job.id,
        job_type=job.type,
        worker_id=worker_id,
        attempt=job.attempts,
    )
    return job


#: Why a claim took nothing at all: the library takes no writes, or a job with the queue to
#: itself runs or waits.
STOPPED_WRITING, STOPPED_EXCLUSIVE = "writing_stopped", "exclusive"
#: Why a claim passed a kind over: at its cap, paused (a cap of zero), its readiness not met, its
#: quiet hours closed, or its files on a storage with every place taken.
HELD_CAP, HELD_PAUSED, HELD_NOT_READY, HELD_QUIET = "cap", "paused", "not_ready", "quiet_hours"
HELD_LANE = "lane_full"


def _held_by(
    caps: Mapping[str, int], full: Collection[str], not_ready: Collection[str], quiet: QuietHold
) -> dict[str, str]:
    """The kinds a claim passed over and why, from what it already knew: no statement."""
    held = {kind: HELD_QUIET for kind in (() if quiet.open else quiet.types)}
    held.update(dict.fromkeys(not_ready, HELD_NOT_READY))
    held.update({kind: HELD_PAUSED if caps.get(kind, 1) <= 0 else HELD_CAP for kind in full})
    return held


def _capped(limits: Mapping[str, int] | None) -> dict[str, int]:
    """The caps a claim must honour: what the pool was told, plus what the work itself declares.

    A type declared `alone` does its own work twice when two run, on any machine and any setting,
    so its cap is a floor of one that a setting may not raise (`min`), and a type paused at zero
    stays paused. Read through the registry, so every claimer honours it and not only the pool.
    """
    from sift.kernel.jobs.worker_pool import registered_alone

    merged = dict(limits or {})
    for job_type in registered_alone():
        merged[job_type] = min(1, merged.get(job_type, 1))
    return merged


class Claiming(ByProduct):
    """Taking work out of the queue."""

    async def somebody_waiting(self) -> bool:
        """Whether anything a person is waiting for is queued and claimable now. See
        `_SOMEBODY_WAITING`."""
        row = await self._db.fetch_one(_SOMEBODY_WAITING, (WAITED_ON_PRIORITY, int(self._now())))
        return bool(row is not None and row["waiting"])

    async def claim(
        self,
        worker_id: str,
        *,
        limits: Mapping[str, int] | None = None,
        pause: Pause = _NOTHING_PAUSED,
        only: Collection[str] | None = None,
        small_walks: bool = False,
    ) -> Job | None:
        """Take the next job, atomically. Returns None when there is nothing to take. What `pause`
        holds by its products is passed over; what it holds by type is `limits`' to say
        (`Holding.caps`). With `only`, nothing but those types is taken, and with `small_walks`
        nothing but a walk of named files and the types a worker is kept for, by the same caps,
        readiness and quiet hours.

        The count and the claim share one short `write()` block, so no other writer starts a capped
        type between them; readiness and quiet hours are asked BEFORE the lock.

        Nothing is claimed before the file's start-up check has answered, nor ever once it is
        found damaged: every job writes.
        """
        await self._db.checked()
        if self._db.damage.writing_stopped:
            self.claim_stopped = STOPPED_WRITING
            return None
        self.claim_stopped = None
        now = self._now()
        held_back = await self._not_ready_types()
        # QUIET HOURS, asked before the lock for the reason readiness is: it is a settings read.
        quiet = await self._held()
        hold = (quiet.open, json.dumps(sorted(quiet.types)))
        by_product = await self.held_by_product(pause, held_back)

        from sift.kernel.jobs.worker_pool import exclusive_job_types

        exclusive = sorted(exclusive_job_types())

        async with self._writing() as connection:
            caps = _capped(limits)
            full = await self._at_capacity(connection, caps)
            at_capacity = full | held_back
            lanes_full = {kind: why for kind, why in self.held_by.items() if why == HELD_LANE}
            self.held_by = lanes_full | _held_by(caps, full, held_back, quiet)

            # A JOB THAT HAS THE QUEUE TO ITSELF IS ALONE ON THE MACHINE (the device's benchmark
            # must measure the machine, not other work): while one runs nothing else is claimed, and
            # while one waits it is the only thing that can be. Asked inside the lock with the claim.
            if exclusive:
                sql, params = in_clause(_EXCLUSIVE_HELD, exclusive)
                states = {row["state"] for row in await _fetch(connection, sql, (*params, now))}
                if "running" in states:
                    self.claim_stopped = STOPPED_EXCLUSIVE
                    return None
                if "queued" in states:
                    wanted = [one for one in exclusive if one not in at_capacity]
                    if not wanted:
                        self.claim_stopped = STOPPED_EXCLUSIVE
                        return None
                    return await _claim_only(connection, worker_id, now, wanted, hold)

            self._full = (now, frozenset(at_capacity))
            if only is not None:
                wanted = sorted(set(only) - at_capacity)
                if not wanted:
                    return None
                return await _claim_only(connection, worker_id, now, wanted, hold)
            beside = await self._beside_the_cap(connection, at_capacity - held_back, limits)
            if small_walks:
                return await self._claim_small(
                    connection, worker_id, now, at_capacity, beside["beside"], hold
                )
            rows = await self._take_any(
                connection, worker_id, now, at_capacity, hold, by_product, beside
            )

        return _claimed(rows, worker_id)

    async def _take_any(
        self,
        connection: Connection,
        worker_id: str,
        now: int,
        at_capacity: Collection[str],
        hold: tuple[bool, str],
        by_product: HeldByProduct,
        beside: _Beside,
    ) -> list[Row]:
        """The claim of any work, with what the queue knows of its storages and turns."""
        asked = claim_parameters(
            worker_id,
            now,
            at_capacity,
            hold,
            by_product.products,
            full=full_storages(),
            reads=self.reads_its_file,
            turn=self._since_background >= BACKGROUND_TURN - 1,
            by_product=by_product,
            **beside,
        )
        return await self._take(connection, asked)

    async def small_walk_waits(self) -> bool:
        """Whether the worker kept for short walks has one to take: a read, for that worker."""
        rows = await self._db.fetch_all(_WALKS_WAITING, (json.dumps(reading_types()),))
        kept = _kept_types()
        types = {str(row["type"]) for row in rows} | kept
        if not types:
            return False
        asked = {
            "now": self._now(),
            "types": json.dumps(sorted(types)),
            "kept": json.dumps(sorted(kept)),
        }
        return await self._db.fetch_one(_SMALL_WALK_WAITS, asked) is not None

    async def _claim_small(
        self,
        connection: Connection,
        worker_id: str,
        now: int,
        at_capacity: Collection[str],
        beside: Collection[str],
        hold: tuple[bool, str],
    ) -> Job | None:
        """`_CLAIM_SMALL_WALK`, of each kind with a place: under its cap, or beside it for a walk
        of named files."""
        waiting = await _fetch(connection, _WALKS_WAITING, (json.dumps(reading_types()),))
        kept = _kept_types() - set(at_capacity)
        walks = {str(row["type"]) for row in waiting}
        types = kept | (walks - set(at_capacity)) | set(beside)
        asked = {
            "worker": worker_id,
            "now": now,
            "types": json.dumps(sorted(types)),
            "kept": json.dumps(sorted(kept)),
            "full": json.dumps(sorted(full_storages())),
            "open": hold[0],
            "quiet": hold[1],
        }
        return _claimed(
            list(await connection.execute_fetchall(_CLAIM_SMALL_WALK, asked)), worker_id
        )

    async def _take(self, connection: Connection, asked: Mapping[str, object]) -> list[Row]:
        """The row `_CLAIM` takes, counted towards the background's turn and its storage's places."""
        rows = list(await connection.execute_fetchall(_CLAIM, asked))
        await self._note_the_full_lanes(connection, asked, took=bool(rows))
        for row in rows:
            self._count_the_turn(int(row["priority"]))
            self._took_a_free_one(str(row["id"]))
            if row["storage"] is not None and row["type"] in self.reads_its_file:
                expect(str(row["storage"]), str(row["id"]))
        return rows

    async def _note_the_full_lanes(
        self, connection: Connection, asked: Mapping[str, object], *, took: bool
    ) -> None:
        """Say which kinds wait behind a full lane, and have each place freed there said while they
        do. Only a claim that took nothing knows no other storage has rows waiting."""
        behind: list[Row] = []
        if asked["full"] != "[]" and asked["reads"] != "[]":
            pairs = {"reads": asked["reads"], "full": asked["full"]}
            behind = list(await connection.execute_fetchall(_BEHIND_A_LANE, pairs))
        held = {kind: why for kind, why in self.held_by.items() if why != HELD_LANE}
        self.held_by = dict.fromkeys((str(row["type"]) for row in behind), HELD_LANE) | held
        rows_wait({str(row["storage"]) for row in behind}, nowhere_else=not took)

    def _count_the_turn(self, priority: int) -> None:
        """Count a claim towards the background's turn, or give the turn up to the row that had it.
        Work somebody waits on is outside the count, as the turn never goes before it."""
        if priority >= BACKGROUND_PRIORITY:
            self._since_background = 0
        elif priority > WAITED_ON_PRIORITY:
            self._since_background += 1

    async def pause_waiting_for_benchmark(self, *, chunk: int = PAUSE_CHUNK) -> int:
        """Pause, as the benchmark's, every waiting row the claim would take now. How many."""
        from sift.kernel.jobs.worker_pool import exclusive_job_types

        quiet = await self._held()
        hold = (quiet.open, json.dumps(sorted(quiet.types)))
        sql, params = in_clause(_PAUSE_CLAIMABLE, sorted(exclusive_job_types()) or [""])
        paused = 0
        while True:
            now = self._now()
            async with self._writing() as connection:
                rows = await _fetch(
                    connection,
                    sql,
                    (PAUSED_FOR_BENCHMARK, now, now, *params, *hold, chunk),
                )
            paused += len(rows)
            if len(rows) < chunk:
                return paused

    @staticmethod
    async def _beside_the_cap(
        connection: Connection, at_capacity: Collection[str], limits: Mapping[str, int] | None
    ) -> _Beside:
        """Which walks at their cap, not paused, have a place free beside it."""
        reading = reading_types()
        if not reading:
            return _Beside(beside=[], pressed=[], walk_pressed=False)
        running = await _fetch(connection, _ASKED_RUNNING, (json.dumps(reading),))
        walk_pressed = any(row["pressed"] for row in running)
        capped = [
            kind for kind in reading if kind in at_capacity and (limits or {}).get(kind, 1) > 0
        ]
        if not capped:
            return _Beside(beside=[], pressed=[], walk_pressed=walk_pressed)
        rows = await _fetch(connection, _WALKS_WAITING, (json.dumps(capped),))
        walks = {str(row["type"]) for row in rows}
        narrow = {str(row["type"]) for row in running if row["narrow"] and not row["pressed"]}
        return _Beside(
            beside=sorted(walks - narrow),
            pressed=[] if walk_pressed else sorted(walks),
            walk_pressed=walk_pressed,
        )

    @staticmethod
    async def _at_capacity(connection: Connection, limits: Mapping[str, int]) -> set[str]:
        """The job types that already have as many running as they are allowed."""
        if not limits:
            return set()
        # A type capped at zero is paused, and it is at capacity whether or not anything of it is
        # running. It has to be added from the limits rather than found in the rows below: a paused
        # type has nothing running, so it never appears in a count of what is running, and reading
        # only those rows would let the one thing that must not start be the one thing that does.
        paused = {job_type for job_type, limit in limits.items() if limit <= 0}
        rows = await _fetch(connection, _RUNNING_BY_TYPE, ())
        return paused | {
            row["type"]
            for row in rows
            if row["type"] in limits and row["running"] >= limits[row["type"]]
        }
