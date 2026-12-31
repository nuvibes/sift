# SPDX-License-Identifier: AGPL-3.0-or-later
"""The queue read whole: live work by type and payload, tallies, and the shape of the current run."""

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

#: How far back "how fast" looks: several files of slow work, yet quick to follow the workers.
RECENT_WORK_SECONDS = 120

#: The soonest a waiting job of one type may run (see `next_scheduled`).
_NEXT_SCHEDULED = (
    "SELECT MIN(run_after) AS due FROM jobs "
    "WHERE type = ? AND state = 'queued' AND run_after IS NOT NULL"
)

#: The next moment a row put off to later comes due, of any type (`ix_jobs_queued_later`).
_NEXT_DUE = (
    "SELECT MIN(run_after) AS due FROM jobs"
    " WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ?"
)

#: The rows put off to later with the words each was put off with, a handful at most
#: (`ix_jobs_queued_later`): a pass whose every waiting row is one of them is not running.
_PUT_OFF = (
    "SELECT type, error, run_after, json_extract(payload, '$.root_id') AS root,"
    " COALESCE(json_extract(payload, '$.scheduled'), 0) AS scheduled"
    " FROM jobs INDEXED BY ix_jobs_queued_later"
    " WHERE state = 'queued' AND run_after IS NOT NULL AND run_after > ? LIMIT ?"
)

#: How many put-off rows one read of them takes in.
PUT_OFF_READ = 500

#: The same for several types together, each type a seek of `ix_jobs_by_type`.
_NEXT_SCHEDULED_OF = (
    "SELECT type, MIN(run_after) AS due FROM jobs"
    " WHERE type IN (SELECT value FROM json_each(?)) AND state = 'queued' AND run_after IS NOT NULL"
    " GROUP BY type"
)

# The runs a pause holds some waiting work of, beside a pause of everything: a family with a row
# queued of a held type, or of a carrier's whose every product is held (`Pause.holds`). Counted from
# the family tallies; only a held carrier's own family is looked into, up to the first held row.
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

# When the current batch of work began: the oldest unfinished job that is DUE, so tomorrow's backup
# or a paused row cannot pin "this run" to days ago. One live-state IN, so state indexes drive it.
_BURST_START = """
SELECT MIN(created_at) AS since
  FROM jobs
 WHERE unlikely(state IN ('running', 'blocked', 'queued'))
   AND (state != 'queued' OR run_after IS NULL OR run_after <= ?)
"""

# The dashboard's numbers, none of them a read of the week of settled rows: the tallies by type
# and state (kept by the table's triggers), the live rows, and the settled rows of this run and of
# the last minutes through the partial indexes whose terms these repeat word for word; `+type`
# keeps the planner off walking the type index for its order.
_TALLIES = "SELECT type, state, n FROM job_tallies WHERE n > 0"

_LIVE_SUMMARY = """
SELECT type, state, SUM(created_at >= ?) AS in_run, SUM(units * (1 - progress)) AS left_units
  FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
 GROUP BY type, state
"""

# Of those, the rows put off to later, which are no part of the run whenever they were made: the few
# `ix_jobs_queued_later` holds, taken off as `_DUE_BY_TYPE` does, not a test of every live row.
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

# Is this work happening AT ALL (waiting, under way, held or paused), in any of the payloads given,
# leaving out one job by its id (NULL leaves out none)?
# One seek of the live rows' index (`ix_jobs_live_payload`) per payload, whose WHERE this repeats.
_LIVE_LIKE = (
    "SELECT id FROM jobs WHERE type = ? AND payload IN (SELECT value FROM json_each(?))"
    " AND state IN ('queued', 'running', 'blocked', 'paused') AND id IS NOT ? LIMIT 1"
)

#: Does any job of these kinds wait to be taken?
_WAITING_AMONG = (
    "SELECT 1 FROM jobs WHERE state = 'queued' AND type IN (SELECT value FROM json_each(?)) LIMIT 1"
)

#: The live jobs of some kinds for some files: `live_payloads` and `queued_payloads` for a page of
#: files and every kind its work is queued as, in one statement.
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

# The products the live rows of some types name, counted by type, state and quiet hours: a
# handful of lines however many rows, with no payload read into Python.
_LIVE_PRODUCTS = """
SELECT type, state, COALESCE(timing, '') = 'quiet' AS quiet,
       json_extract(payload, '$.products') AS products, COUNT(*) AS n
  FROM jobs
 WHERE type IN (SELECT value FROM json_each(?))
   AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
 GROUP BY 1, 2, 3, 4
"""

# The file each live row of one type is about, without parsing a payload apiece.
_LIVE_ASSET_IDS = """
SELECT json_extract(payload, '$.asset_id') AS asset_id FROM jobs
 WHERE type = ? AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
   AND json_type(payload, '$.asset_id') = 'text'
"""

# The file every live row of any type is about: what is on its way by itself. A blocked row is not:
# it waits for somebody to download the models or sign in, for as long as that takes.
_LIVE_FILES = """
SELECT DISTINCT json_extract(payload, '$.asset_id') AS asset_id FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused')) AND state <> 'blocked'
   AND json_type(payload, '$.asset_id') = 'text'
"""

# The files the live rows are about, by the type of the row and the products it names; of a blocked
# one none, as above: it has made what it could, and waits to make the rest.
_FILES_UNDER_WAY = """
SELECT type, json_extract(payload, '$.products') AS products,
       json_group_array(json_extract(payload, '$.asset_id')) AS files
  FROM jobs
 WHERE unlikely(state IN ('queued', 'running', 'blocked', 'paused')) AND state <> 'blocked'
   AND json_type(payload, '$.asset_id') = 'text'
 GROUP BY 1, 2
"""

# The files on their way in, each once: the live steps of what brings files, by the file, and the
# import or download itself until its first step is queued. A picture created again for a file
# already here heads its own family or a press's, so it is none; nor is what was put off to later.
# With them, in the same statement, what the walks have counted and not handed out: a walk writes
# its count down in the turn that hands the files out, and two statements would count those twice.
# A walk still waiting counts where one could start now (`:starting`).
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

# The payload of the top of every family with a live row of some types: what a run was asked for,
# while its tasks remain after its own page has finished.
_LIVE_TOPS = """
SELECT payload FROM jobs
 WHERE id IN (
   SELECT DISTINCT root_id FROM jobs
    WHERE type IN (SELECT value FROM json_each(?))
      AND unlikely(state IN ('queued', 'running', 'blocked', 'paused'))
 )
"""

# Every file's row of some types of the runs over some files from one id on, live or finished, less
# cancelled rows and rows about no file. The last placeholder is the id.
# The runs first, a seek of `ix_jobs_tops_by_id` from the id, then each run's rows by family: the
# CROSS JOIN keeps the planner from walking every finished row of the types instead.
_PRESSED_SINCE = """
SELECT j.type AS type, j.state AS state,
       json_extract(j.payload, '$.products') AS products,
       COALESCE(json_type(top.payload, '$.roots') = 'array', 0) AS folders,
       COUNT(*) AS n
  FROM jobs AS top
  CROSS JOIN jobs AS j ON j.root_id = top.id
 WHERE j.type IN (SELECT value FROM json_each(?))
   AND j.state IN ('queued', 'running', 'blocked', 'paused', 'done', 'failed')
   -- By the run, not the row: a waiting row a run took over is older than the run and is its work.
   AND top.id >= ?
   AND top.root_id = top.id
   AND json_type(j.payload, '$.asset_id') = 'text'
   AND (json_type(top.payload, '$.roots') = 'array'
        OR (top.requested_by IS NOT NULL AND json_type(top.payload, '$.asset_id') = 'text'))
 GROUP BY 1, 2, 3, 4
"""

# The newest rows of a type that is always a few rows: through `ix_jobs_by_type` and sorted, where
# the list's page of one type walks the table, which suits a type with thousands.
_NEWEST_OF_TYPE = "SELECT * FROM jobs WHERE type = ? ORDER BY id DESC LIMIT ?"

# The same for the rows not yet claimed: what a press can still pull forward.
_QUEUED_PAYLOADS = "SELECT payload FROM jobs WHERE type = ? AND state = 'queued'"

# Everything not finished, by type: whether a kind of work still WANTS the machine. `paused` is the
# one state left out: it asks for none of the machine until somebody resumes it.
_UNFINISHED_BY_TYPE = (
    "SELECT type, SUM(n) AS pending FROM job_tallies"
    " WHERE state IN ('queued', 'running', 'blocked') GROUP BY type HAVING SUM(n) > 0"
)

# What ends a pass (`Ledger.settle`): the same, less rows put off to later, which begin the next
# run, and while a job has the queue to itself, all but what runs and its own kind. The tallies,
# less the few put off (`ix_jobs_queued_later`), which no tally can tell from the rest. Named, as
# the claim names it: sampled statistics can price the state index cheaper on a long queue.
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

# The queue now by type and state, off the tallies: a waiting row put off to later is not waiting
# now, and the running tops nobody pressed of the quiet types Activity's list leaves out are said
# apart (`BY_ITSELF`).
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

#: Under this in `right_now`: the running rows the list leaves out, counted under running too.
BY_ITSELF = "by_itself"

# Every live row by type AND state: what the Tasks rows say of each kind of work.
_LIVE_BY_TYPE = (
    "SELECT type, state, n FROM job_tallies"
    " WHERE state IN ('queued', 'running', 'blocked', 'paused') AND n > 0"
)

# The parked rows whose reason is the password, by kind. `substr` rather than LIKE, because LIKE
# folds case and reads `_` as a wildcard, and this is an exact prefix. See `WaitingForPassword`.
_PARKED_UNTIL_UNLOCKED = (
    "SELECT type, COUNT(*) AS n FROM jobs "
    "WHERE state = 'blocked' AND substr(error, 1, ?) = ? GROUP BY type"
)

# The walks waiting or under way, due now: a walk names a root and no file; one naming `paths` is a
# few files nobody counts ahead. What is left of one under way is its units times what it has not
# read; one still waiting has no units yet, and all it counted is left. One put back with words
# of its own (its folder did not answer) is no folder about to be counted: it holds no row's time.
# Nor is one quiet hours hold back (`_DEMAND_BY_TYPE`'s rule): its count waits for them too.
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

#: The key of a walk's `to_read` that holds the bytes of its files still to read, beside the kinds.
TO_READ_BYTES = "bytes"

# A walk's files still to read by kind: while it waits, or while this worker holds it.
_SET_TO_READ = (
    "UPDATE jobs SET to_read = ? WHERE id = ?"
    " AND (state = 'queued' OR (state = 'running' AND claimed_by = ?)) RETURNING id"
)

#: Which of a named handful of jobs are still going to be worked on. See `unfinished_among`.
_UNFINISHED_AMONG = (
    "SELECT id FROM jobs WHERE id IN (?*) AND state IN ('queued', 'running', 'blocked', 'paused')"
)

#: How many ids one of those asks about in one go: under SQLite's default ceiling of 999.
_ASKED_ABOUT_PER_READ = 500

#: How many jobs of the named types have not finished, `blocked` and `paused` included: a pass
#: must not call itself finished while a piece of it is deliberately held.
_OUTSTANDING = """
SELECT COALESCE(SUM(n), 0) AS n FROM job_tallies
 WHERE type IN (SELECT value FROM json_each(?))
   AND state IN ('queued', 'running', 'blocked', 'paused')
"""

# Whether a row of these types was canceled since the newest row of one type was made: a pass
# that walks again when its work is left asks this of the walk, so a cancel is not walked over.
# No newest row compares with nothing, which is no. Stamps are whole seconds: the same one counts.
_CANCELED_SINCE_NEWEST = """
SELECT EXISTS(
    SELECT 1 FROM jobs
     WHERE type IN (SELECT value FROM json_each(?))
       AND state = 'canceled'
       AND updated_at >= (SELECT created_at FROM jobs WHERE type = ? ORDER BY id DESC LIMIT 1)
) AS found
"""


async def made_by(job_type: str, named: Sequence[str]) -> tuple[str, ...]:
    """`registry.made_by`, looked up as it is asked: the registry loads this package."""
    from sift.kernel.jobs import registry

    return await registry.made_by(str(job_type), named)


def family_of(job_type: str) -> Family:
    """`registry.family_of`, looked up as it is asked."""
    from sift.kernel.jobs import registry

    return registry.family_of(job_type)


class Reads(SwitchboardReads):
    """The queue read as a whole, by type, state and payload."""

    async def any_waiting(self, job_types: Iterable[str]) -> bool:
        """Whether a job of any of these types waits to be taken: a read, for a worker that takes
        only those."""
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
        """Whether this exact job is waiting or under way, its payload serialised as `enqueue` writes
        it so the two agree on "identical". The job `besides` is not counted."""
        return await self.any_live(job_type, [payload], besides=besides)

    async def any_live(
        self,
        job_type: str,
        payloads: Sequence[Mapping[str, Any] | None],
        *,
        besides: str | None = None,
    ) -> bool:
        """Whether a job of this type with any of these payloads is waiting or under way: one read
        for a job asked for in more than one shape."""
        bodies = [dict(payload or {}) for payload in payloads]
        for body in bodies:
            _check_payload(body)
        texts = json.dumps([json.dumps(body) for body in bodies])
        return await self._db.fetch_one(_LIVE_LIKE, (job_type, texts, besides)) is not None

    async def live_payloads(self, job_type: str) -> list[dict[str, Any]]:
        """The payload of every job of this kind that is waiting or under way: for a counter that
        has to know what a run was ASKED for, read from the queue so it answers after a restart."""
        rows = await self._db.fetch_all(_LIVE_PAYLOADS, (job_type,))
        return [json.loads(row["payload"]) for row in rows]

    async def live_for(
        self, job_types: Sequence[str], asset_ids: Sequence[str], *, of_job: str | None = None
    ) -> list[dict[str, Any]]:
        """Every job of these kinds waiting or under way for one of these files, in one read: its
        type, state, priority, timing, run_after, requested_by, payload (parsed), and `own`:
        whether it is of the same run as the job `of_job`."""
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
        """Every job of these kinds about one of these files that failed, or was canceled past
        `canceled_after`: its type and its payload."""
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
        """The live rows of these types, counted in SQL by type, state, quiet hours and products."""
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
        """The live rows of these types, counted by type and products, split by whether a person
        pressed them for some files (`LIVE_BY_PRESS`): both halves read at one moment."""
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
        """Every file's row of these types, of the runs over some files made since `since` (seconds),
        counted by type, state and products (`_PRESSED_SINCE`)."""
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
        """The payload of the top of every family with a live row of these types (`_LIVE_TOPS`): a
        run's first page carries its products and folders, and finishes long before its tasks."""
        if not job_types:
            return []
        asked = (json.dumps(sorted(set(job_types))),)
        rows = await self._kept_read(
            ("live_tops", *asked), lambda: self._db.fetch_all(_LIVE_TOPS, asked)
        )
        return [json.loads(row["payload"]) for row in rows]

    async def live_asset_ids(self, job_type: str) -> list[str]:
        """The file each waiting or running job of this type is about, where its payload names
        one. See `_LIVE_ASSET_IDS`."""
        rows = await self._kept_read(
            ("live_asset_ids", job_type), lambda: self._db.fetch_all(_LIVE_ASSET_IDS, (job_type,))
        )
        return [str(row["asset_id"]) for row in rows]

    async def live_files(self) -> list[str]:
        """Every file a job is under way for, or waits its turn or a resume for. See `_LIVE_FILES`."""
        rows = await self._kept_read(("live_files",), lambda: self._db.fetch_all(_LIVE_FILES, ()))
        return [str(row["asset_id"]) for row in rows]

    async def files_under_way(self, connection: Connection) -> dict[str, set[str]]:
        """The files the live jobs are about by the kind of work done for them, read on the
        caller's snapshot: a job's own type and the types of the products a carrier's task makes,
        and apart from them the files being read (`BEING_READ`), whose end hands on every
        product. A job that does something else to a file brings none of its other work nearer."""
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
        """How many files the `walks` have still to hand out, or have a task of these `steps`
        queued or running that an import or download (`bring`) or a walk began, or are one of
        `bring` itself (`_BEING_IMPORTED`); and which it is, for one file Sift has already.
        `starting` is whether a walk that waits could start."""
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
        """The newest rows of a type that is always a few, in any state (`_NEWEST_OF_TYPE`)."""
        rows = await self._db.fetch_all(_NEWEST_OF_TYPE, (job_type, min(limit, MAX_PAGE_SIZE)))
        return [_to_job(row) for row in rows]

    async def queued_payloads(self, job_type: str) -> list[dict[str, Any]]:
        """The payload of every job of this kind still WAITING to be claimed: what a press of the
        same work pulls forward, by enqueueing that payload again with `dedupe`."""
        rows = await self._db.fetch_all(_QUEUED_PAYLOADS, (job_type,))
        return [json.loads(row["payload"]) for row in rows]

    async def counts(self) -> dict[str, int]:
        """How many jobs are in each state. What the dashboard is, underneath."""
        counts: dict[str, int] = {}
        for row in await self._db.fetch_all(_TALLIES):
            counts[str(row["state"])] = counts.get(str(row["state"]), 0) + int(row["n"])
        return counts

    async def waiting_for_password(self) -> dict[str, int]:
        """How many jobs of each kind are parked until somebody gives the password: what the
        shell's unlock bar follows, read through the few blocked rows. See `WaitingForPassword`."""
        rows = await self._kept_read(
            ("waiting_for_password",),
            lambda: self._db.fetch_all(_PARKED_UNTIL_UNLOCKED, (len(UNLOCK_WAIT), UNLOCK_WAIT)),
        )
        return {str(row["type"]): int(row["n"]) for row in rows}

    async def work_summary(self, *, window_seconds: int = RECENT_WORK_SECONDS) -> WorkSummary:
        """What each kind has left, how much of the run it has done and how fast; read from the
        tallies and the rows of this run, never the whole table. Held for `KEPT_FOR_COST` times
        what it cost and a few seconds at most, so on a short queue a press is seen immediately."""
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
                # Per minute: a rate under one a second would read as 0.0.
                run[kind].per_minute = round(lately.get(kind, 0) * 60 / window_seconds, 2)
        answer = WorkSummary(states=states, run=run, since=since)
        hold = min(float(self._summary_fresh_for), (monotonic() - began) * KEPT_FOR_COST)
        self._work_summary = (moment, answer, hold)
        return answer

    async def counts_by_type(self) -> dict[str, dict[str, int]]:
        """How many jobs of each KIND are in each state, over the whole table: a denominator for
        "how far through is Sift" has to count every row, not a screen's page."""
        rows = await self._db.fetch_all(_TALLIES)
        tally: dict[str, dict[str, int]] = {}
        for row in rows:
            tally.setdefault(str(row["type"]), {})[str(row["state"])] = int(row["n"])
        return tally

    async def unfinished_by_type(self) -> dict[str, int]:
        """Unfinished work by kind, in one query: what the machine's budget divides on."""
        rows = await self._db.fetch_all(_UNFINISHED_BY_TYPE)
        return {row["type"]: row["pending"] for row in rows}

    async def right_now(self, quiet: Sequence[str]) -> dict[str, dict[str, int]]:
        """How many rows of each type are in each state now, those put off to later left out
        (`_RIGHT_NOW`), with the running ones of the `quiet` types nobody pressed."""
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
        """How many runs wait for the Resume of a type or a product somebody paused (`_HELD_RUNS`);
        `leaving_out` names the types no list shows."""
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
        """How many timed tasks' coming runs stand at their moment, which a press over every run
        leaves there (`queue_controls._PLACED_FOR_LATER`); `leaving_out` names types no list shows."""
        from sift.kernel.jobs.queue_controls import _PLACED_FOR_LATER
        from sift.kernel.jobs.schedules import registered_schedules

        timed = {one.job_type for one in registered_schedules().values() if one.every}
        named = json.dumps(sorted(kind for kind in timed - set(leaving_out) if kind))
        return len(await self._db.fetch_all(_PLACED_FOR_LATER, (self._now(), named)))

    async def due_by_type(self) -> dict[str, int]:
        """Unfinished work due now by kind (`_DUE_BY_TYPE`), for the ledger on the pool's timer."""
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
        """Whose work the due tasks of each type that names its products are (`pass_of`), for the
        ledger: only of the types in `due`, and nothing is read with none."""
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
        """Whether no work starts yet: the check of the file at a start is still reading it."""
        return self._db.being_checked

    async def held_by_exclusive(self) -> bool:
        """Whether a job that has the queue to itself runs or waits to (`_EXCLUSIVE_HELD`)."""
        from sift.kernel.jobs.worker_pool import exclusive_job_types

        exclusive = sorted(exclusive_job_types())
        if not exclusive:
            return False
        sql, params = in_clause(_EXCLUSIVE_HELD, exclusive)
        return bool(await self._db.fetch_all(sql, (*params, int(self._now()))))

    async def live_by_type(self) -> dict[str, dict[str, int]]:
        """How many rows of each kind are in each live state: what the Tasks rows say, where waiting
        is what has not started and a running job is "Running now"."""
        rows = await self._db.fetch_all(_LIVE_BY_TYPE)
        tally: dict[str, dict[str, int]] = {}
        for row in rows:
            tally.setdefault(str(row["type"]), {})[str(row["state"])] = int(row["n"])
        return tally

    async def outstanding(self, *job_types: str) -> int:
        """How many jobs of these types have not finished, `blocked` included: what tells "work is
        left" from "something is doing it", which a count of unfinished files cannot."""
        if not job_types:
            return 0
        # The types go in as ONE JSON parameter, so no part of the statement is built by formatting.
        (row,) = await self._db.fetch_all(_OUTSTANDING, (json.dumps(list(job_types)),))
        return int(row["n"])

    async def canceled_since_newest(self, newest_of: str, job_types: Sequence[str]) -> bool:
        """Whether any job of these types was canceled since the newest `newest_of` was asked for."""
        (row,) = await self._db.fetch_all(
            _CANCELED_SINCE_NEWEST, (json.dumps(list(job_types)), newest_of)
        )
        return bool(row["found"])

    async def files_to_read(self, job_types: Sequence[str]) -> FilesToRead:
        """What the live walks of these types still have to read, their files left shared out by
        their kinds (`_TO_READ`). A walk of a whole library folder and one of a part of it meet the
        same files, so of the two the one with more left is counted."""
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
            # Both only fall, and each is written on its own beat (the progress every so often, the
            # kinds with the files handed out): the smaller is the later of the two.
            left = whole if row["left"] is None else min(whole, float(row["left"]))
            for kind, files in kinds.items():
                if files > 0:
                    share = left * files / whole
                    walk.by_kind[kind] = walk.by_kind.get(kind, 0.0) + share
            if nbytes is not None and whole > 0:
                # The bytes were written with the kinds: what is left of them, as of the files.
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
        """Write a walk's files still to read by kind, and their bytes, while it waits or while
        `worker_id` holds it."""
        async with self._writing() as connection:
            rows = await _fetch(
                connection, *self.to_read_write(job_id, kinds, worker_id=worker_id, nbytes=nbytes)
            )
        return bool(rows)

    @staticmethod
    def to_read_write(
        job_id: str, kinds: Mapping[str, int], *, worker_id: str | None, nbytes: int | None
    ) -> tuple[str, tuple[Any, ...]]:
        """`set_to_read` as a statement, for the write that hands the files out: in two writes,
        the files between them were counted neither as still to read nor as handed out."""
        kept: dict[str, int] = dict(kinds)
        if nbytes is not None:
            kept[TO_READ_BYTES] = max(0, nbytes)
        return _SET_TO_READ, (json.dumps(kept), job_id, worker_id)

    async def unfinished_among(self, job_ids: Sequence[str]) -> set[str]:
        """Which of these jobs are still going to be worked on: the boot sweep of the job
        workspaces asks about a handful, in chunks under SQLite's parameter cap."""
        living: set[str] = set()
        ids = list(job_ids)
        for start in range(0, len(ids), _ASKED_ABOUT_PER_READ):
            chunk = ids[start : start + _ASKED_ABOUT_PER_READ]
            sql, params = in_clause(_UNFINISHED_AMONG, chunk)
            living.update(str(row["id"]) for row in await self._db.fetch_all(sql, params))
        return living

    async def next_scheduled(self, job_type: str) -> int | None:
        """The earliest moment a WAITING job of this type may run, or None; rows with no time are
        skipped, since NULL means as soon as a worker is free."""
        (row,) = await self._db.fetch_all(_NEXT_SCHEDULED, (job_type,))
        due = row["due"]
        return None if due is None else int(due)

    async def seconds_until_due(self) -> float | None:
        """How long until the next row put off to later comes due or quiet hours open, or None:
        what an idle worker waits for when no work arrives."""
        now = self._clock()
        (row,) = await self._db.fetch_all(_NEXT_DUE, (int(now),))
        hold = self._hold_seen()
        opens_at = None if hold is None or hold.open else hold.opens_at
        moments = [int(one) for one in (row["due"], opens_at) if one is not None]
        return max(0.0, min(moments) - now) if moments else None

    async def put_off(self, *, most: int = PUT_OFF_READ) -> dict[str, list[PutOff]]:
        """The rows put off to later by type, up to `most` of them."""
        rows = await self._db.fetch_all(_PUT_OFF, (int(self._clock()), most))
        found: dict[str, list[PutOff]] = {}
        for row in rows:
            root = row["root"] if isinstance(row["root"], str) else None
            found.setdefault(str(row["type"]), []).append(
                PutOff(str(row["error"] or ""), root, int(row["run_after"]), bool(row["scheduled"]))
            )
        return found

    async def next_scheduled_of(self, job_types: Sequence[str]) -> dict[str, int]:
        """`next_scheduled` for several types in one statement; a type with none is absent."""
        if not job_types:
            return {}
        rows = await self._db.fetch_all(_NEXT_SCHEDULED_OF, (json.dumps(sorted(set(job_types))),))
        return {str(row["type"]): int(row["due"]) for row in rows if row["due"] is not None}
