# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the switchboard and quiet hours hold back, asked at most every few seconds."""

from __future__ import annotations

import json
from collections.abc import Collection

from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.queue_core import QueueCore
from sift.kernel.jobs.queue_rows import JobState
from sift.kernel.jobs.switchboard import QuietHold
from sift.kernel.jobs.tuning import BACKGROUND_PRIORITY, PRIORITY_MAX, PRIORITY_MIN
from sift.kernel.lanes import full_storages

#: How long "can this family run here" stays true: the pool's own `RECONFIGURE_SECONDS`.
READINESS_FRESH_FOR_SECONDS = 3

# What the workers could be running of these types: the rows a claim could take now, by its own terms
# (`queue_claim._CLAIM`), and those running; `behind` marks the background's. Rows held, put off to
# later, waiting for a password, or passed over while their storage's lane is full are not in it, or
# work that cannot run would take room from work that can. Each count stops at `:most`, so it reads
# at most that many rows per kind, timing, class and storage however long the queue; only while a
# product is held does it read past the rows that make nothing else, as the claim does.
_DEMAND_BY_TYPE = """
WITH RECURSIVE gave_way(storage) AS (
     SELECT MIN(storage) FROM jobs INDEXED BY ix_jobs_given_way
      WHERE state = 'queued' AND storage IS NOT NULL AND run_after IS NULL
     UNION ALL
     SELECT (SELECT MIN(later.storage) FROM jobs AS later INDEXED BY ix_jobs_given_way
              WHERE later.state = 'queued' AND later.storage IS NOT NULL
                AND later.run_after IS NULL AND later.storage > gave_way.storage)
       FROM gave_way WHERE gave_way.storage IS NOT NULL
),
kinds(type, timing, behind, best, worst) AS MATERIALIZED (
     SELECT asked.value, timing.value, class.behind, class.best, class.worst
       FROM json_each(:types) AS asked,
            (SELECT NULL AS value UNION ALL SELECT 'now' UNION ALL SELECT 'quiet') AS timing,
            (SELECT 0 AS behind, :highest AS best, :background - 1 AS worst
              UNION ALL SELECT 1, :background, :lowest) AS class
      WHERE :open OR NOT (timing.value IS 'quiet'
                          OR (timing.value IS NULL
                              AND asked.value IN (SELECT value FROM json_each(:quiet))))
)
SELECT type, behind, SUM(n) AS wanted FROM (
     SELECT kind.type AS type, kind.behind AS behind,
            (SELECT COUNT(*) FROM (
                    SELECT 1 FROM jobs AS head INDEXED BY ix_jobs_claim_heads
                     WHERE head.state = 'queued' AND head.run_after IS NULL
                       AND head.storage IS NULL
                       AND head.type = kind.type AND head.timing IS kind.timing
                       AND head.priority BETWEEN kind.best AND kind.worst
                       AND (:products IS NULL
                            OR (head.type NOT IN (SELECT value FROM json_each(:unnamed))
                                AND NOT EXISTS (SELECT 1 FROM json_each(head.payload, '$.products')))
                            OR EXISTS (SELECT 1 FROM json_each(head.payload, '$.products') AS made
                                        WHERE made.value NOT IN (SELECT value FROM json_each(:products))))
                     LIMIT :most)) AS n
       FROM kinds AS kind
     UNION ALL
     SELECT kind.type, kind.behind,
            (SELECT COUNT(*) FROM (
                    SELECT 1 FROM jobs AS gave INDEXED BY ix_jobs_given_way
                     WHERE gave.state = 'queued' AND gave.storage = lane.storage
                       AND gave.type = kind.type AND gave.timing IS kind.timing
                       AND gave.priority BETWEEN kind.best AND kind.worst
                       AND gave.run_after IS NULL
                       AND (:products IS NULL
                            OR (gave.type NOT IN (SELECT value FROM json_each(:unnamed))
                                AND NOT EXISTS (SELECT 1 FROM json_each(gave.payload, '$.products')))
                            OR EXISTS (SELECT 1 FROM json_each(gave.payload, '$.products') AS made
                                        WHERE made.value NOT IN (SELECT value FROM json_each(:products))))
                     LIMIT :most))
       FROM gave_way AS lane, kinds AS kind
      WHERE lane.storage IS NOT NULL
        AND (lane.storage NOT IN (SELECT value FROM json_each(:full))
             OR kind.type NOT IN (SELECT value FROM json_each(:reads)))
     UNION ALL
     SELECT due.type, due.priority >= :background, 1
       FROM jobs AS due INDEXED BY ix_jobs_queued_later
      WHERE due.state = 'queued' AND due.run_after IS NOT NULL AND due.run_after <= :now
        AND due.type IN (SELECT value FROM json_each(:types))
        AND (due.storage IS NULL OR due.storage NOT IN (SELECT value FROM json_each(:full))
             OR due.type NOT IN (SELECT value FROM json_each(:reads)))
        AND (:open OR NOT (COALESCE(due.timing, '') = 'quiet'
                           OR (due.timing IS NULL
                               AND due.type IN (SELECT value FROM json_each(:quiet)))))
        AND (:products IS NULL
             OR (due.type NOT IN (SELECT value FROM json_each(:unnamed))
                                AND NOT EXISTS (SELECT 1 FROM json_each(due.payload, '$.products')))
             OR EXISTS (SELECT 1 FROM json_each(due.payload, '$.products') AS made
                         WHERE made.value NOT IN (SELECT value FROM json_each(:products))))
     UNION ALL
     SELECT going.type, going.priority >= :background, 1
       FROM json_each(:kinds) AS asked
       CROSS JOIN jobs AS going INDEXED BY ix_jobs_by_type
         ON going.type = asked.value AND going.state = 'running'
)
 GROUP BY type, behind
HAVING SUM(n) > 0
"""

# Quiet-hours work by type and state: what Tasks counts as held, and what keeps the device awake.
_HELD_BY_TYPE = """
SELECT type, state, COUNT(*) AS held FROM jobs
 WHERE unlikely(state IN ('queued', 'running'))
   AND (COALESCE(timing, '') = 'quiet'
        OR (timing IS NULL AND type IN (SELECT value FROM json_each(?))))
   AND (? IS NULL OR run_after IS NULL OR run_after < ?)
 GROUP BY type, state
"""


class SwitchboardReads(QueueCore):
    """What the board and quiet hours hold back, kept for a few seconds between asks."""

    async def _held(self) -> QuietHold:
        """What the claim holds back of the work nobody pressed right now (quiet hours, and a disk
        with no room), kept for `READINESS_FRESH_FOR_SECONDS`, and never past the opening."""
        now, seen = self._now(), self._hold_seen()
        if (
            seen is not None
            and self._quiet_seen is not None
            and now - self._quiet_seen[0] < READINESS_FRESH_FOR_SECONDS
        ):
            return seen
        answer = await self._switchboard.unpressed_hold()
        self._quiet_seen = (now, answer)
        return answer

    def forget_quiet_hours(self) -> None:
        """Ask quiet hours again at the next claim: a saved When or range reaches the queue immediately."""
        self._quiet_seen = None

    async def demand_by_type(
        self, kinds: Collection[str], *, most: int, pause: Pause, unnamed: Collection[str] = ()
    ) -> tuple[dict[str, int], dict[str, int]]:
        """How many rows of these kinds the workers could be running now, counted no further than
        `most` or so: the background's apart, second. Of the types in `unnamed`, a row that names
        no product is held. See `_DEMAND_BY_TYPE`."""
        quiet = await self._held()
        not_ready = await self._not_ready_types()
        waiting = [kind for kind in kinds if kind not in not_ready and not pause.holds(kind)]
        rows = await self._db.fetch_all(
            _DEMAND_BY_TYPE,
            {
                "types": json.dumps(sorted(waiting)),
                "kinds": json.dumps(sorted(kinds)),
                "highest": PRIORITY_MIN,
                "background": BACKGROUND_PRIORITY,
                "lowest": PRIORITY_MAX,
                "open": quiet.open,
                "quiet": json.dumps(sorted(quiet.types)),
                "products": json.dumps(sorted(pause.products)) if pause.products else None,
                "unnamed": json.dumps(sorted(unnamed)),
                "full": json.dumps(sorted(full_storages())),
                "reads": json.dumps(sorted(self.reads_its_file)),
                "now": self._now(),
                "most": most,
            },
        )
        first: dict[str, int] = {}
        behind: dict[str, int] = {}
        for row in rows:
            (behind if row["behind"] else first)[row["type"]] = int(row["wanted"])
        return first, behind

    async def held_by_type(
        self,
        types: frozenset[str] | None = None,
        *,
        due_before: int | None = None,
        waiting_only: bool = False,
    ) -> dict[str, int]:
        """Quiet-hours work not yet finished, by type, open or not; `due_before` leaves out rows due
        from then on, `waiting_only` what has started."""
        if types is None:
            types = (await self._switchboard.quiet_hold()).types
        listed = json.dumps(sorted(types))
        # Kept like the Tasks page's other long reads: exact on a small queue, answered from the
        # last reading and read again behind it on a large one.
        rows = await self._kept_read(
            ("held_by_type", listed, due_before),
            lambda: self._db.fetch_all(_HELD_BY_TYPE, (listed, due_before, due_before)),
        )
        held: dict[str, int] = {}
        for row in rows:
            if waiting_only and row["state"] != JobState.QUEUED.value:
                continue
            held[row["type"]] = held.get(row["type"], 0) + int(row["held"])
        return held

    async def held_and_waiting_by_type(
        self, types: frozenset[str]
    ) -> tuple[dict[str, int], dict[str, int]]:
        """`held_by_type` for these types, and its `waiting_only` reading, from one statement."""
        listed = json.dumps(sorted(types))
        rows = await self._kept_read(
            ("held_by_type", listed, None),
            lambda: self._db.fetch_all(_HELD_BY_TYPE, (listed, None, None)),
        )
        held: dict[str, int] = {}
        waiting: dict[str, int] = {}
        for row in rows:
            held[row["type"]] = held.get(row["type"], 0) + int(row["held"])
            if row["state"] == JobState.QUEUED.value:
                waiting[row["type"]] = waiting.get(row["type"], 0) + int(row["held"])
        return held, waiting

    async def _not_ready_types(self) -> set[str]:
        """The job types whose family cannot run here now, kept `READINESS_FRESH_FOR_SECONDS`; a
        family with no answer is ready, since holding its work back would invent a fault."""
        from sift.kernel.jobs.worker_pool import gated_by_readiness, registered_families

        now = self._now()
        if self._not_ready is not None and now - self._not_ready[0] < READINESS_FRESH_FOR_SECONDS:
            return set(self._not_ready[1])
        answers = await self._switchboard.readiness()
        stopped = {family for family, state in answers.items() if not state.ready}
        held = frozenset(
            job_type
            for job_type, family in registered_families().items()
            if family in stopped and gated_by_readiness(job_type)
        )
        self._not_ready = (now, held)
        return set(held)
