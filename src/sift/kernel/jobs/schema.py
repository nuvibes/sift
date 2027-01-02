# SPDX-License-Identifier: AGPL-3.0-or-later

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
VERSION = 26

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
  ending       TEXT,
  waits_for    TEXT
)
"""

_CLAIM_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_claim_by_id ON jobs(state, priority, id, run_after)"
)

_INDEXES = (
    _CLAIM_INDEX,
    "CREATE INDEX IF NOT EXISTS ix_jobs_watchdog ON jobs(state, heartbeat_at)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_parent ON jobs(parent_id)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_state_by_id ON jobs(state, id)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_family ON jobs(root_id, state)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_family_by_id ON jobs(root_id, id)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_tops_by_id ON jobs(id) WHERE root_id = id",
    "CREATE INDEX IF NOT EXISTS ix_jobs_last_run ON jobs(type, updated_at, id)"
    " WHERE state IN ('done', 'canceled') AND started_at IS NOT NULL",
)

_BY_TYPE_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_by_type ON jobs(type, state, id)",
    "CREATE INDEX IF NOT EXISTS ix_jobs_unpressed_tops ON jobs(type, state)"
    " WHERE root_id = id AND requested_by IS NULL",
)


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

_SETTLED_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_settled_by_created ON jobs(created_at, state, type)"
    " WHERE state IN ('done', 'failed')",
    "CREATE INDEX IF NOT EXISTS ix_jobs_done_by_updated ON jobs(updated_at, type)"
    " WHERE state = 'done'",
)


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

_LATER_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_queued_later ON jobs(run_after)"
    " WHERE state = 'queued' AND run_after IS NOT NULL"
)


_LIVE_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_claim_heads ON jobs(type, timing, priority, id)"
    " WHERE state = 'queued' AND run_after IS NULL",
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


_CREATE_HOLDS = """
CREATE TABLE IF NOT EXISTS job_holds (
  kind TEXT NOT NULL CHECK (kind IN ('all', 'type', 'product')),
  name TEXT NOT NULL,
  PRIMARY KEY (kind, name)
) WITHOUT ROWID
"""


_LIVE_ASSET_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_live_asset ON jobs(json_extract(payload, '$.asset_id'))"
    " WHERE state IN ('queued', 'running', 'blocked', 'paused')"
)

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


_CLAIM_HEADS = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_claim_heads ON jobs(type, timing, priority, id)"
    " WHERE state = 'queued' AND run_after IS NULL AND storage IS NULL"
)
_GIVEN_WAY_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_jobs_given_way ON jobs(storage, type, timing, priority, id)"
    " WHERE state = 'queued' AND storage IS NOT NULL"
)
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


_WHAT_IS_WAITED_FOR = """
UPDATE jobs
   SET waits_for = CASE
           WHEN error LIKE 'Waiting for your password to unlock %' THEN 'sign_in'
           WHEN error LIKE 'Waiting for someone to sign in%' THEN 'sign_in'
           WHEN type = 'download' THEN 'cookies'
           ELSE 'face_models'
       END
 WHERE state = 'blocked'
"""


async def _to_version_26(connection: Connection) -> None:
    if not await column_exists(connection, "jobs", "waits_for"):
        await connection.execute("ALTER TABLE jobs ADD COLUMN waits_for TEXT")
    await connection.execute(_WHAT_IS_WAITED_FOR)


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
    (26, _to_version_26, False),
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


_TALLIES_OFF = """
SELECT type, state, SUM(kept) AS kept, SUM(counted) AS counted FROM (
  SELECT type, state, n AS kept, 0 AS counted FROM job_tallies
  UNION ALL
  SELECT type, state, 0, COUNT(*) FROM jobs GROUP BY type, state
) GROUP BY type, state HAVING SUM(kept) <> SUM(counted)
"""

_FAMILY_TALLIES_OFF = """
SELECT type, state, SUM(kept) AS kept, SUM(counted) AS counted FROM (
  SELECT type, state, n AS kept, 0 AS counted FROM job_family_tallies
  UNION ALL
  SELECT type, state, 0, n FROM job_tallies
) GROUP BY type, state HAVING SUM(kept) <> SUM(counted)
"""


async def keep_the_tallies_true(connection: Connection) -> None:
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
