# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `jobs` table.

One table. Everything slow in Sift (scanning a folder, probing a file, making a thumbnail,
downloading, transcoding, emptying the trash) is a row in it, and the row is the only thing
that survives a restart. Nothing about a job lives in memory that is not first written here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sift.kernel.db import (
    Connection,
    register_last_id,
    register_schema_initializer,
    register_schema_invariant,
)
from sift.kernel.log import get_logger
from sift.kernel.migrations import column_exists

log = get_logger(__name__)

COMPONENT = "jobs"
VERSION = 25

# The state list is repeated in `JobState`, since a CHECK takes no placeholder; a test holds the two
# in step. `paused` is a state, not a flag, so nothing that asks of the state can claim it.
# `to_read` is a walk's files still to read by media kind, as JSON; NULL until it is counted.
_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS jobs (
  id           TEXT PRIMARY KEY,
  parent_id    TEXT REFERENCES jobs(id) ON DELETE CASCADE,
  type         TEXT NOT NULL,
  state        TEXT NOT NULL DEFAULT 'queued'
               CHECK(state IN ('queued','running','done','failed','canceled','blocked','paused')),
  priority     INTEGER NOT NULL DEFAULT 100,
  payload      TEXT NOT NULL,
  progress     REAL NOT NULL DEFAULT 0,
  attempts     INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  claimed_by   TEXT,
  heartbeat_at INTEGER,
  error        TEXT,
  -- What a job did, in a sentence, for whoever asked for it, in the handler's own words: the
  -- counterpart of `error`, so a job that succeeded and did nothing can say so.
  note         TEXT,
  -- The earliest moment a job may be claimed. NULL is "now", which almost every job is, and the
  -- claim reads `run_after IS NULL OR run_after <= ?`. Recurring maintenance is a row like
  -- everything else rather than a timer in memory, so a machine switched off for a week comes back
  -- and runs it.
  run_after    INTEGER,
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL,
  -- How many files this job is about: one for the ordinary job, and a scan's count once it knows.
  -- What is LEFT of a kind is units times the unfinished fraction rather than a count of rows.
  units        INTEGER NOT NULL DEFAULT 1,
  -- The moment a worker actually picked this job up, set on the claim. `created_at` is not it: a
  -- recurring job's row is written when its predecessor finishes. A retry overwrites it.
  started_at   INTEGER,
  -- How a pause reaches a job that is already running, written here because the process running it
  -- is disposable. A word rather than a flag, so the handler is told WHY it is asked to stop;
  -- `pause` is the only word written today. Cleared by the claim, with `error`.
  stop_wanted  TEXT,
  -- The user whose press put this job in the queue, so the history's `ran` line can name who did
  -- it. A user id, not a name and not a key: a job row is pruned within a week. NULL is nobody's
  -- press (a schedule, a file arriving, a pass handing out its own work), and a child does not
  -- inherit it.
  requested_by TEXT,
  -- Whether this row was asked for AT A TIME: `now` runs immediately whatever quiet hours say, `quiet`
  -- is held to quiet hours. NULL is work nobody pressed, whose timing is its task's When, read at
  -- the claim. Unlike `requested_by` it reaches the children of the same family
  -- (`JobContext.enqueue_child`).
  timing       TEXT,
  -- The top of the family this row belongs to, or its own id when it IS the top. Written once at
  -- the insert (`JobQueue.enqueue` copies the parent's) and never moved, so a family's steps are
  -- read through `ix_jobs_family` rather than a recursive walk of the tree.
  root_id      TEXT,
  to_read      TEXT,
  -- The storage the file this job is about is read from, by its lane's key: written as the row is
  -- queued, kept true while it waits (`giving_way`), and corrected by a give-way. NULL where the job
  -- names no file or the storage is not known, and the claim passes no such row over. Version 23.
  storage      TEXT,
  -- How a done run ended (`queue_rows.Ending`), NULL for one that did what it was asked. Version 25.
  ending       TEXT
)
"""

# The queue is ordered BY ID, not by the wall clock: `created_at` is a wall-clock second and a
# clock steps backwards, while an id is a ULID minted under a floor that never goes down
# (`kernel.ids.new_id`), so it is the order the jobs were queued in whatever the clock did.
# The claim's scan path: the oldest queued job of the highest priority, and nothing else read.
# `run_after` last, so the claim's condition and a count of the line (`_POSITIONS` in the queue)
# are answered from the index without reading a row. Version 14.
_CLAIM_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_claim_by_id ON jobs(state, priority, id, run_after)"
)

_INDEXES = (
    _CLAIM_INDEX,
    # The watchdog's: running rows whose heartbeat has gone quiet.
    "CREATE INDEX IF NOT EXISTS ix_jobs_watchdog ON jobs(state, heartbeat_at)",
    # Fan-out. Rolling a child's progress up to its parent, cancelling a parent's whole tree, and
    # the cascade behind the foreign key all filter on this; without it each one is a full scan.
    "CREATE INDEX IF NOT EXISTS ix_jobs_parent ON jobs(parent_id)",
    # The queue SCREEN: the newest rows of one state. The unfiltered list is the primary key's own
    # index walked backwards and needs nothing here.
    "CREATE INDEX IF NOT EXISTS ix_jobs_state_by_id ON jobs(state, id)",
    # A family's steps counted by state, and whether any is failed or running: each one a seek on
    # (family, state), capped, rather than a walk of the tree. See `JobQueue.step_counts`.
    "CREATE INDEX IF NOT EXISTS ix_jobs_family ON jobs(root_id, state)",
    # A family's steps listed in the order they were handed out, a page at a time.
    "CREATE INDEX IF NOT EXISTS ix_jobs_family_by_id ON jobs(root_id, id)",
    # The top rows, newest first: the page Activity folds. Partial, so it holds the tops only.
    # `root_id = id` rather than `parent_id IS NULL` (the same rows) because the planner meets the
    # second with `ix_jobs_parent` and sorts every top instead; see `_FILTERS` in the queue.
    "CREATE INDEX IF NOT EXISTS ix_jobs_tops_by_id ON jobs(id) WHERE root_id = id",
    # Each type's newest run, which the prune never takes (see `_PRUNE_SETTLED`). Partial, so it
    # holds settled runs only. The WHERE must match the prune's own terms word for word, or the
    # planner cannot use it.
    "CREATE INDEX IF NOT EXISTS ix_jobs_last_run ON jobs(type, updated_at, id)"
    " WHERE state IN ('done', 'canceled') AND started_at IS NOT NULL",
)

# The live questions asked of one kind of work, and the quiet rows Activity leaves out. Version 13.
#
# A live row (waiting, running, held) is a handful among a table of settled ones, and the
# statistics are taken when the queue is empty, so they say a state holds a fifth of the table:
# with no index that starts from the type, "is any of this type waiting" is a read of every row.
_BY_TYPE_INDEXES = (
    # Every question about one type: its rows in one state, newest first; how many it has in each
    # state; whether any is live. Type first, so a count of a type is a range of this index, and
    # `id` last, so a page of one type in one state is read in the order the list draws it.
    "CREATE INDEX IF NOT EXISTS ix_jobs_by_type ON jobs(type, state, id)",
    # The tops nobody pressed, by type and state: what the list's `quiet` rule leaves out, counted.
    # Partial, so the count reads these rows only, and its WHERE is the rule's own two terms word
    # for word (`_QUIET_COUNT_HEAD`), or the planner cannot use it.
    "CREATE INDEX IF NOT EXISTS ix_jobs_unpressed_tops ON jobs(type, state)"
    " WHERE root_id = id AND requested_by IS NULL",
)


# The rows by type and state, kept by the table's own triggers, so the tallies above the queue are
# a read of a few dozen rows rather than of every job a week holds. Version 16.
_CREATE_TALLIES = """
CREATE TABLE IF NOT EXISTS job_tallies (
  type  TEXT NOT NULL,
  state TEXT NOT NULL,
  n     INTEGER NOT NULL,
  PRIMARY KEY (type, state)
) WITHOUT ROWID
"""

_TALLY_TRIGGERS = (
    """
CREATE TRIGGER IF NOT EXISTS jobs_tally_added AFTER INSERT ON jobs BEGIN
  INSERT INTO job_tallies (type, state, n) VALUES (NEW.type, NEW.state, 1)
  ON CONFLICT(type, state) DO UPDATE SET n = n + 1;
END
""",
    """
CREATE TRIGGER IF NOT EXISTS jobs_tally_removed AFTER DELETE ON jobs BEGIN
  UPDATE job_tallies SET n = n - 1 WHERE type = OLD.type AND state = OLD.state;
END
""",
    """
CREATE TRIGGER IF NOT EXISTS jobs_tally_moved AFTER UPDATE OF type, state ON jobs
 WHEN OLD.type IS NOT NEW.type OR OLD.state IS NOT NEW.state BEGIN
  UPDATE job_tallies SET n = n - 1 WHERE type = OLD.type AND state = OLD.state;
  INSERT INTO job_tallies (type, state, n) VALUES (NEW.type, NEW.state, 1)
  ON CONFLICT(type, state) DO UPDATE SET n = n + 1;
END
""",
)

_COUNT_INTO_TALLIES = """
INSERT INTO job_tallies (type, state, n) SELECT type, state, COUNT(*) FROM jobs GROUP BY type, state
"""

# The settled rows of the current run and of the last minutes, read without the week behind them.
# Partial, and each WHERE is its reader's term word for word (`queue_reads`), or the planner cannot
# use it.
_SETTLED_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_settled_by_created ON jobs(created_at, state, type)"
    " WHERE state IN ('done', 'failed')",
    "CREATE INDEX IF NOT EXISTS ix_jobs_done_by_updated ON jobs(updated_at, type)"
    " WHERE state = 'done'",
)


# The same by family and timing: what a family's hold or quiet hours keeps back. NULL timing is '',
# and a row reaching nought goes. No index past the key: a read scans a few thousand rows, while an
# index would cost every state move. Version 17.
_CREATE_FAMILY_TALLIES = """
CREATE TABLE IF NOT EXISTS job_family_tallies (
  root_id TEXT NOT NULL,
  state   TEXT NOT NULL,
  type    TEXT NOT NULL,
  timing  TEXT NOT NULL,
  n       INTEGER NOT NULL,
  PRIMARY KEY (root_id, state, type, timing)
) WITHOUT ROWID
"""

_ADD_TO_FAMILY = """
  INSERT INTO job_family_tallies (root_id, state, type, timing, n)
  VALUES (COALESCE(NEW.root_id, NEW.id), NEW.state, NEW.type, COALESCE(NEW.timing, ''), 1)
  ON CONFLICT(root_id, state, type, timing) DO UPDATE SET n = n + 1;
"""

_TAKE_FROM_FAMILY = """
  UPDATE job_family_tallies SET n = n - 1
   WHERE root_id = COALESCE(OLD.root_id, OLD.id) AND state = OLD.state AND type = OLD.type
     AND timing = COALESCE(OLD.timing, '');
  DELETE FROM job_family_tallies
   WHERE root_id = COALESCE(OLD.root_id, OLD.id) AND state = OLD.state AND type = OLD.type
     AND timing = COALESCE(OLD.timing, '') AND n <= 0;
"""

_FAMILY_TALLY_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS jobs_family_added AFTER INSERT ON jobs BEGIN"
    + _ADD_TO_FAMILY
    + "END",
    "CREATE TRIGGER IF NOT EXISTS jobs_family_removed AFTER DELETE ON jobs BEGIN"
    + _TAKE_FROM_FAMILY
    + "END",
    "CREATE TRIGGER IF NOT EXISTS jobs_family_moved AFTER UPDATE OF type, state, timing, root_id"
    " ON jobs WHEN OLD.type IS NOT NEW.type OR OLD.state IS NOT NEW.state"
    " OR OLD.timing IS NOT NEW.timing OR OLD.root_id IS NOT NEW.root_id BEGIN"
    + _TAKE_FROM_FAMILY
    + _ADD_TO_FAMILY
    + "END",
)

_COUNT_INTO_FAMILY_TALLIES = """
INSERT INTO job_family_tallies (root_id, state, type, timing, n)
SELECT COALESCE(root_id, id), state, type, COALESCE(timing, ''), COUNT(*) FROM jobs GROUP BY 1, 2, 3, 4
"""

# The waiting rows put off to later, few however long the queue: what a tally cannot know, since
# "later" moves with the clock. Its WHERE is its readers' terms word for word.
_LATER_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_queued_later ON jobs(run_after)"
    " WHERE state = 'queued' AND run_after IS NOT NULL"
)


# What the claim and the queue's "is this already asked for" read, few rows however long the queue.
# Each WHERE is its readers' terms word for word. Version 18.
_LIVE_INDEXES = (
    # The claim's seek per kind of work and timing: the most urgent, oldest row that never waited.
    "CREATE INDEX IF NOT EXISTS ix_jobs_claim_heads ON jobs(type, timing, priority, id)"
    " WHERE state = 'queued' AND run_after IS NULL",
    # One job, by its type and exact payload, among the live rows only.
    "CREATE INDEX IF NOT EXISTS ix_jobs_live_payload ON jobs(type, payload)"
    " WHERE state IN ('queued', 'running', 'blocked', 'paused')",
)


async def _keep_family_tallies(connection: Connection) -> None:
    await connection.execute(_CREATE_FAMILY_TALLIES)
    await connection.execute("DELETE FROM job_family_tallies")
    await connection.execute(_COUNT_INTO_FAMILY_TALLIES)
    for statement in (*_FAMILY_TALLY_TRIGGERS, _LATER_INDEX):
        await connection.execute(statement)


async def _keep_tallies(connection: Connection) -> None:
    await connection.execute(_CREATE_TALLIES)
    await connection.execute("DELETE FROM job_tallies")
    await connection.execute(_COUNT_INTO_TALLIES)
    for statement in (*_TALLY_TRIGGERS, *_SETTLED_INDEXES):
        await connection.execute(statement)


# A long job's plan, written before it starts, and how far it got: a walk's restart carries on from
# the last settled batch. `worker_id` is the claim that settled it, so boot can tell a restart that
# cut work short from a job that never got anywhere. Gone with the job. Version 19.
_CREATE_PLAN = """
CREATE TABLE IF NOT EXISTS job_plan (
  job_id   TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  seq      INTEGER NOT NULL,
  rel_path TEXT NOT NULL,
  size     INTEGER NOT NULL,
  mtime_ns INTEGER NOT NULL,
  kind     TEXT NOT NULL,
  verdict  TEXT NOT NULL,
  PRIMARY KEY (job_id, seq)
) WITHOUT ROWID
"""

_CREATE_PLAN_MARKS = """
CREATE TABLE IF NOT EXISTS job_plan_marks (
  job_id    TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  settled   INTEGER NOT NULL,
  worker_id TEXT NOT NULL
) WITHOUT ROWID
"""


#: Jobs version 22: what somebody paused, kept so a restart starts paused as it stopped: one `all`
#: row for the whole queue, one `type` or `product` row for each held one. Read at the pool's start.
_CREATE_HOLDS = """
CREATE TABLE IF NOT EXISTS job_holds (
  kind TEXT NOT NULL CHECK (kind IN ('all', 'type', 'product')),
  name TEXT NOT NULL,
  PRIMARY KEY (kind, name)
) WITHOUT ROWID
"""


#: Jobs version 21: the live rows by the file they concern, so a cache's "is work still owed on
#: this file" and any other lookup by asset among live rows is a seek (`_WORK_OWED`).
_LIVE_ASSET_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_live_asset ON jobs(json_extract(payload, '$.asset_id'))"
    " WHERE state IN ('queued', 'running', 'blocked', 'paused')"
)

#: Jobs version 20: a stash-box master key was carried in the enrich job's payload until round P;
#: the job reads it from the sealed store now, and the rows that still hold one let it go.
_FORGET_STASH_BOX_KEYS = (
    "UPDATE jobs SET payload = json_remove(payload, '$.key') "
    "WHERE type = 'stash_box_enrich' AND json_extract(payload, '$.key') IS NOT NULL"
)


async def _to_version_13(connection: Connection) -> None:
    for index in _BY_TYPE_INDEXES:
        await connection.execute(index)


async def _to_version_14(connection: Connection) -> None:
    await connection.execute("DROP INDEX IF EXISTS ix_jobs_claim_by_id")
    await connection.execute(_CLAIM_INDEX)


async def _to_version_15(connection: Connection) -> None:
    if not await column_exists(connection, "jobs", "to_read"):
        await connection.execute("ALTER TABLE jobs ADD COLUMN to_read TEXT")


async def _to_version_18(connection: Connection) -> None:
    for index in _LIVE_INDEXES:
        await connection.execute(index)


async def _to_version_19(connection: Connection) -> None:
    await connection.execute(_CREATE_PLAN)
    await connection.execute(_CREATE_PLAN_MARKS)


async def _to_version_20(connection: Connection) -> None:
    await connection.execute(_FORGET_STASH_BOX_KEYS)


async def _to_version_21(connection: Connection) -> None:
    await connection.execute(_LIVE_ASSET_INDEX)


async def _to_version_22(connection: Connection) -> None:
    await connection.execute(_CREATE_HOLDS)


#: Jobs version 23: the storage a job gave way on, and the claim's seeks by it. The claim's heads
#: leave those rows out, so a storage's waiting rows are passed over in one seek while its lane is
#: full rather than read through; `ix_jobs_given_way` is the seek per storage, type and timing once
#: the lane has a place again.
_CLAIM_HEADS = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_claim_heads ON jobs(type, timing, priority, id)"
    " WHERE state = 'queued' AND run_after IS NULL AND storage IS NULL"
)
_GIVEN_WAY_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_given_way ON jobs(storage, type, timing, priority, id)"
    " WHERE state = 'queued' AND storage IS NOT NULL"
)
# A family's waiting rows of one kind with no storage, in claim order, for a give-way to mark.
# Version 24 drops it.
_SIBLINGS_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_siblings_waiting ON jobs(parent_id, type, priority, id)"
    " WHERE state = 'queued' AND storage IS NULL AND parent_id IS NOT NULL"
)


async def _to_version_23(connection: Connection) -> None:
    if not await column_exists(connection, "jobs", "storage"):
        await connection.execute("ALTER TABLE jobs ADD COLUMN storage TEXT")
    await connection.execute("DROP INDEX IF EXISTS ix_jobs_claim_heads")
    await connection.execute(_CLAIM_HEADS)
    await connection.execute(_GIVEN_WAY_INDEX)
    await connection.execute(_SIBLINGS_INDEX)


#: Jobs version 24: most waiting rows name their storage, so the index the claim seeks them by leaves
#: out the ones put off to later, which it would otherwise read through; and a give-way marks no
#: sibling, so nothing reads the index of a family's unmarked rows.
_STORED_HEADS = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_given_way ON jobs(storage, type, timing, priority, id)"
    " WHERE state = 'queued' AND storage IS NOT NULL AND run_after IS NULL"
)


async def _to_version_24(connection: Connection) -> None:
    await connection.execute("DROP INDEX IF EXISTS ix_jobs_siblings_waiting")
    await connection.execute("DROP INDEX IF EXISTS ix_jobs_given_way")
    await connection.execute(_STORED_HEADS)


async def _to_version_25(connection: Connection) -> None:
    if not await column_exists(connection, "jobs", "ending"):
        await connection.execute("ALTER TABLE jobs ADD COLUMN ending TEXT")


#: (version, the step to it, whether a fresh table needs it too): a fresh install runs the CREATE
#: and then every step marked so, a database behind runs every step past its version.
_STEPS: tuple[tuple[int, Callable[[Connection], Awaitable[None]], bool], ...] = (
    (13, _to_version_13, False),
    (14, _to_version_14, False),
    (15, _to_version_15, False),
    (16, _keep_tallies, True),
    (17, _keep_family_tallies, True),
    (18, _to_version_18, True),
    (19, _to_version_19, True),
    (20, _to_version_20, False),
    (21, _to_version_21, True),
    (22, _to_version_22, True),
    (23, _to_version_23, True),
    (24, _to_version_24, True),
    (25, _to_version_25, False),
)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_TABLE)
        for index in (*_INDEXES, *_BY_TYPE_INDEXES):
            await connection.execute(index)
    for version, step, fresh_too in _STEPS:
        if on_disk < version and (fresh_too or on_disk > 0):
            await step(connection)


register_schema_initializer(COMPONENT, VERSION, initialize, baseline=12)
register_last_id(COMPONENT, "SELECT MAX(id) AS last FROM jobs")


# Where the tallies by type and state are not the rows' own count. From the index, never the rows.
_TALLIES_OFF = """
SELECT type, state, SUM(kept) AS kept, SUM(counted) AS counted FROM (
  SELECT type, state, n AS kept, 0 AS counted FROM job_tallies
  UNION ALL
  SELECT type, state, 0, COUNT(*) FROM jobs GROUP BY type, state
) GROUP BY type, state HAVING SUM(kept) <> SUM(counted)
"""

# Where the tallies by family do not add up to the tallies by type and state: read off the two
# small tables, as counting the rows by family walks every job. A family tally wrong in its
# family alone, its type and state right, is not seen.
_FAMILY_TALLIES_OFF = """
SELECT type, state, SUM(kept) AS kept, SUM(counted) AS counted FROM (
  SELECT type, state, n AS kept, 0 AS counted FROM job_family_tallies
  UNION ALL
  SELECT type, state, 0, n FROM job_tallies
) GROUP BY type, state HAVING SUM(kept) <> SUM(counted)
"""


async def keep_the_tallies_true(connection: Connection) -> None:
    """Count the tallies again where they are not the rows' count. The triggers keep them with
    every write, so only a damaged or repaired database differs, and a pass whose running row is
    not counted reads as waiting until it is put right."""
    rows = await connection.execute_fetchall(_TALLIES_OFF)
    families = await connection.execute_fetchall(_FAMILY_TALLIES_OFF)
    if not rows and not families:
        return
    log.warning(
        "jobs.tallies_recounted",
        differed=[f"{one[0]}/{one[1]}: {int(one[2])} kept, {int(one[3])} rows" for one in rows],
        by_family=[
            f"{one[0]}/{one[1]}: {int(one[2])} kept, {int(one[3])} by type" for one in families
        ],
    )
    await connection.execute("DELETE FROM job_tallies")
    await connection.execute(_COUNT_INTO_TALLIES)
    await connection.execute("DELETE FROM job_family_tallies")
    await connection.execute(_COUNT_INTO_FAMILY_TALLIES)


register_schema_invariant("jobs_tallies", keep_the_tallies_true)
