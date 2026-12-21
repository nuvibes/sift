# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `dedup_candidates` table: near-duplicate pairs to look at. Never deleted, so a dismissal
outlives every scan; ids are stored sorted so the UNIQUE key catches a pair found again.

`dedup_fingerprint_marks` counts the writes to what a scan compares, kept by triggers on `assets` in
the same transaction as the write, so "nothing changed since the last scan" is one row read. The
same triggers list each such file in `dedup_changed`, which a scan compares against the kept block
index (`dedup_files`, `dedup_blocks`; see `index`) and takes off the list."""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.log import get_logger

log = get_logger(__name__)

COMPONENT = "dedup"
VERSION = 9

_CREATE_CANDIDATES = """
CREATE TABLE IF NOT EXISTS dedup_candidates (
  id              TEXT PRIMARY KEY,
  asset_a         TEXT REFERENCES assets(id) ON DELETE CASCADE,
  asset_b         TEXT REFERENCES assets(id) ON DELETE CASCADE,
  method          TEXT CHECK(method IN ('phash','videohash','video_phash')),
  distance        INTEGER,
  -- How far apart the two run. NULL is the matcher's word for "nobody can say", and the queue
  -- shows such a pair rather than hiding it when the length control is touched.
  duration_gap_ms INTEGER,
  status          TEXT NOT NULL DEFAULT 'pending'
                  CHECK(status IN ('pending','confirmed','dismissed')),
  created_at      INTEGER NOT NULL,
  UNIQUE(asset_a, asset_b, method)
)
"""

_INDEXES = (
    # Status leads so settled rows are skipped as a reviewed library grows.
    "CREATE INDEX IF NOT EXISTS ix_dedup_status ON dedup_candidates(status, distance)",
    "CREATE INDEX IF NOT EXISTS ix_dedup_asset_a ON dedup_candidates(asset_a)",
    "CREATE INDEX IF NOT EXISTS ix_dedup_asset_b ON dedup_candidates(asset_b)",
)

#: The pending pairs a set of dials shows, read from the index alone.
_SHOWN = (
    "CREATE INDEX IF NOT EXISTS ix_dedup_shown"
    " ON dedup_candidates(status, method, distance, duration_gap_ms, id)"
)


_CREATE_MARKS = """
CREATE TABLE IF NOT EXISTS dedup_fingerprint_marks (
  id      INTEGER PRIMARY KEY CHECK (id = 1),
  changes INTEGER NOT NULL DEFAULT 0
)
"""

_FIRST_MARK = "INSERT OR IGNORE INTO dedup_fingerprint_marks (id, changes) VALUES (1, 0)"

#: The triggers that count and list each change, by name: a scan trusts the list only while all
#: of them are on `assets`, which a rebuild of that table would drop.
MARK_TRIGGERS = ("dedup_fingerprint_added", "dedup_fingerprint_removed", "dedup_fingerprint_moved")

_DROP_MARK_TRIGGERS = (
    "DROP TRIGGER IF EXISTS dedup_fingerprint_added",
    "DROP TRIGGER IF EXISTS dedup_fingerprint_removed",
    "DROP TRIGGER IF EXISTS dedup_fingerprint_moved",
)

#: Counted and listed when a fingerprinted file arrives, goes, or has any column the scan's read of
#: a fingerprint returns (`kernel.content.duplicates`) moved; a write that moves none is not. The
#: listed mark is the count after this write, so a scan can tell a file that moved again after it
#: read the list.
_MARK_TRIGGERS = (
    """
CREATE TRIGGER IF NOT EXISTS dedup_fingerprint_added AFTER INSERT ON assets
WHEN NEW.phash IS NOT NULL OR NEW.video_phash IS NOT NULL
BEGIN
  UPDATE dedup_fingerprint_marks SET changes = changes + 1 WHERE id = 1;
  INSERT OR REPLACE INTO dedup_changed (asset_id, mark)
  VALUES (NEW.id, (SELECT changes FROM dedup_fingerprint_marks WHERE id = 1));
END
""",
    """
CREATE TRIGGER IF NOT EXISTS dedup_fingerprint_removed AFTER DELETE ON assets
WHEN OLD.phash IS NOT NULL OR OLD.video_phash IS NOT NULL
BEGIN
  UPDATE dedup_fingerprint_marks SET changes = changes + 1 WHERE id = 1;
  INSERT OR REPLACE INTO dedup_changed (asset_id, mark)
  VALUES (OLD.id, (SELECT changes FROM dedup_fingerprint_marks WHERE id = 1));
END
""",
    """
CREATE TRIGGER IF NOT EXISTS dedup_fingerprint_moved
AFTER UPDATE OF identity, media_type, phash, videohash, video_phash, duration_ms,
                fingerprint_version, oshash, size_bytes ON assets
WHEN (NEW.phash IS NOT NULL OR NEW.video_phash IS NOT NULL
      OR OLD.phash IS NOT NULL OR OLD.video_phash IS NOT NULL)
 AND (NEW.identity IS NOT OLD.identity OR NEW.media_type IS NOT OLD.media_type
      OR NEW.phash IS NOT OLD.phash OR NEW.videohash IS NOT OLD.videohash
      OR NEW.video_phash IS NOT OLD.video_phash OR NEW.duration_ms IS NOT OLD.duration_ms
      OR NEW.fingerprint_version IS NOT OLD.fingerprint_version
      OR NEW.oshash IS NOT OLD.oshash OR NEW.size_bytes IS NOT OLD.size_bytes)
BEGIN
  UPDATE dedup_fingerprint_marks SET changes = changes + 1 WHERE id = 1;
  INSERT OR REPLACE INTO dedup_changed (asset_id, mark)
  VALUES (NEW.id, (SELECT changes FROM dedup_fingerprint_marks WHERE id = 1));
END
""",
)

#: Each mark trigger's statement, by name, so one gone can be made again.
_MARK_TRIGGER_OF = dict(zip(MARK_TRIGGERS, _MARK_TRIGGERS, strict=True))

#: The mark triggers on `assets`, as a JSON list of names: read with the count, one row.
PRESENT_TRIGGERS = """
SELECT json_group_array(name) FROM sqlite_master
 WHERE type = 'trigger' AND tbl_name = 'assets' AND name IN (SELECT value FROM json_each(?))
"""


def missing_triggers(present: str | None) -> tuple[str, ...]:
    """The mark triggers not in `present`, the JSON list `PRESENT_TRIGGERS` reads."""
    there = set(json.loads(present or "[]"))
    return tuple(name for name in MARK_TRIGGERS if name not in there)


def restoring(missing: Sequence[str]) -> tuple[str, ...]:
    """The statements that put these mark triggers back. The writes made while they were gone were
    neither counted nor listed, so the index is no longer trusted (the next scan compares the
    whole library) and the count moves (a scan held at the old count does not skip). Asked only
    with a trigger missing (`missing_triggers`)."""
    return (
        *(_MARK_TRIGGER_OF[name] for name in missing),
        "UPDATE dedup_index SET version = 0 WHERE id = 1",
        "UPDATE dedup_fingerprint_marks SET changes = changes + 1 WHERE id = 1",
    )


async def keep_the_mark_triggers(connection: Connection) -> None:
    """On every boot: a rebuild of `assets` drops its triggers, and without them no fingerprint
    write is counted, so every settle would find nothing changed."""
    rows = list(await connection.execute_fetchall(PRESENT_TRIGGERS, (json.dumps(MARK_TRIGGERS),)))
    missing = missing_triggers(str(rows[0][0]) if rows else None)
    if missing:
        log.error("dedup.triggers_restored", missing=list(missing), at="boot")
        for statement in restoring(missing):
            await connection.execute(statement)


#: The files whose fingerprint moved since a scan last took them; no key to `assets`, since a
#: file that went is listed too.
_CREATE_CHANGED = """
CREATE TABLE IF NOT EXISTS dedup_changed (
  asset_id TEXT PRIMARY KEY,
  mark     INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID
"""

#: Each indexed file under a small number, with the words it is indexed under (8 bytes each).
_CREATE_FILES = """
CREATE TABLE IF NOT EXISTS dedup_files (
  slot     INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL UNIQUE,
  method   TEXT NOT NULL CHECK(method IN ('phash','videohash','video_phash')),
  words    BLOB NOT NULL
)
"""

#: One bucket per method, block and block value: its members packed as (word, slot), by slot.
_CREATE_BLOCKS = """
CREATE TABLE IF NOT EXISTS dedup_blocks (
  method  TEXT NOT NULL,
  block   INTEGER NOT NULL,
  key     INTEGER NOT NULL,
  members BLOB NOT NULL,
  PRIMARY KEY (method, block, key)
) WITHOUT ROWID
"""

#: Which version of the index is whole, 0 for none: a scan compares the whole library until then.
_CREATE_INDEX_STATE = """
CREATE TABLE IF NOT EXISTS dedup_index (
  id      INTEGER PRIMARY KEY CHECK (id = 1),
  version INTEGER NOT NULL DEFAULT 0
)
"""

_FIRST_INDEX_STATE = "INSERT OR IGNORE INTO dedup_index (id, version) VALUES (1, 0)"

#: How many pairs wait for an answer, whatever the dials, kept by the triggers below in the
#: write's own transaction: the review queue's count is one row, not a count of every pair.
_CREATE_PENDING = """
CREATE TABLE IF NOT EXISTS dedup_pending (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  n  INTEGER NOT NULL DEFAULT 0
)
"""

PENDING_TRIGGERS = ("dedup_pending_added", "dedup_pending_removed", "dedup_pending_moved")

_PENDING_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS dedup_pending_added AFTER INSERT ON dedup_candidates"
    " WHEN NEW.status = 'pending'"
    " BEGIN UPDATE dedup_pending SET n = n + 1 WHERE id = 1; END",
    "CREATE TRIGGER IF NOT EXISTS dedup_pending_removed AFTER DELETE ON dedup_candidates"
    " WHEN OLD.status = 'pending'"
    " BEGIN UPDATE dedup_pending SET n = n - 1 WHERE id = 1; END",
    "CREATE TRIGGER IF NOT EXISTS dedup_pending_moved AFTER UPDATE OF status ON dedup_candidates"
    " WHEN (OLD.status = 'pending') IS NOT (NEW.status = 'pending')"
    " BEGIN UPDATE dedup_pending"
    " SET n = n + (NEW.status = 'pending') - (OLD.status = 'pending') WHERE id = 1; END",
)

#: Each change to a pair, in order, kept by the triggers below in the write's own transaction: a
#: kept grouping reads what changed since it was made rather than every pair (`duplicate_groups`).
#: `kind` 2 is a pair changed while it stayed waiting, which only grouping again can place; any
#: other change is placed by the pair as it is now. AUTOINCREMENT, so a mark is never given twice.
_CREATE_PAIR_CHANGES = """
CREATE TABLE IF NOT EXISTS dedup_pair_changes (
  mark INTEGER PRIMARY KEY AUTOINCREMENT,
  pair TEXT NOT NULL,
  kind INTEGER NOT NULL
)
"""

#: Below this mark the list was let go of: a grouping kept before it groups again.
_CREATE_PAIR_FLOOR = """
CREATE TABLE IF NOT EXISTS dedup_pair_floor (
  id    INTEGER PRIMARY KEY CHECK (id = 1),
  floor INTEGER NOT NULL DEFAULT 0
)
"""

_FIRST_PAIR_FLOOR = "INSERT OR IGNORE INTO dedup_pair_floor (id, floor) VALUES (1, 0)"

PAIR_TRIGGERS = ("dedup_pair_added", "dedup_pair_removed", "dedup_pair_changed")

_PAIR_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS dedup_pair_added AFTER INSERT ON dedup_candidates"
    " WHEN NEW.status = 'pending'"
    " BEGIN INSERT INTO dedup_pair_changes (pair, kind) VALUES (NEW.id, 0); END",
    "CREATE TRIGGER IF NOT EXISTS dedup_pair_removed AFTER DELETE ON dedup_candidates"
    " WHEN OLD.status = 'pending'"
    " BEGIN INSERT INTO dedup_pair_changes (pair, kind) VALUES (OLD.id, 0); END",
    "CREATE TRIGGER IF NOT EXISTS dedup_pair_changed AFTER UPDATE ON dedup_candidates"
    " WHEN OLD.status = 'pending' OR NEW.status = 'pending'"
    " BEGIN INSERT INTO dedup_pair_changes (pair, kind)"
    " VALUES (NEW.id, CASE WHEN OLD.status = 'pending' AND NEW.status = 'pending'"
    " THEN 2 ELSE 0 END); END",
)

#: A change no grouping can place, so every grouping kept before it groups again.
_REGROUP_EVERY_DIAL = "INSERT INTO dedup_pair_changes (pair, kind) VALUES ('', 2)"

#: The count taken afresh: when the table is made, and when a trigger was found missing.
_RECOUNT_PENDING = (
    "INSERT OR REPLACE INTO dedup_pending (id, n)"
    " VALUES (1, (SELECT COUNT(*) FROM dedup_candidates WHERE status = 'pending'))"
)

_PRESENT_PENDING_TRIGGERS = """
SELECT json_group_array(name) FROM sqlite_master
 WHERE type = 'trigger' AND tbl_name = 'dedup_candidates'
   AND name IN (SELECT value FROM json_each(?))
"""


async def keep_the_pending_count(connection: Connection) -> None:
    """On every boot: a trigger gone leaves the kept count behind, so it is put back and the count
    taken afresh."""
    rows = list(
        await connection.execute_fetchall(
            _PRESENT_PENDING_TRIGGERS, (json.dumps(PENDING_TRIGGERS),)
        )
    )
    there = set(json.loads(str(rows[0][0]) if rows else "[]"))
    if there >= set(PENDING_TRIGGERS):
        return
    log.error("dedup.pending_triggers_restored", missing=sorted(set(PENDING_TRIGGERS) - there))
    for statement in (*_PENDING_TRIGGERS, _RECOUNT_PENDING):
        await connection.execute(statement)


async def keep_the_pair_changes(connection: Connection) -> None:
    """On every boot: a trigger gone leaves changes off the list, so it is put back and every kept
    grouping groups again."""
    rows = list(
        await connection.execute_fetchall(_PRESENT_PENDING_TRIGGERS, (json.dumps(PAIR_TRIGGERS),))
    )
    there = set(json.loads(str(rows[0][0]) if rows else "[]"))
    if there >= set(PAIR_TRIGGERS):
        return
    log.error("dedup.pair_triggers_restored", missing=sorted(set(PAIR_TRIGGERS) - there))
    for statement in (*_PAIR_TRIGGERS, _REGROUP_EVERY_DIAL):
        await connection.execute(statement)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_CANDIDATES)
        for index in _INDEXES:
            await connection.execute(index)
    if on_disk < 5:
        await connection.execute(_CREATE_MARKS)
        await connection.execute(_FIRST_MARK)
    if on_disk < 6:
        for table in (_CREATE_CHANGED, _CREATE_FILES, _CREATE_BLOCKS, _CREATE_INDEX_STATE):
            await connection.execute(table)
        await connection.execute(_FIRST_INDEX_STATE)
        await connection.execute(_SHOWN)
        # The triggers before this version counted and listed nothing; their bodies are replaced.
        for statement in (*_DROP_MARK_TRIGGERS, *_MARK_TRIGGERS):
            await connection.execute(statement)
    for version, statements in _LATER_STEPS:
        if on_disk < version:
            for statement in statements:
                await connection.execute(statement)


#: Removing extra copies by itself: what a person turned on from the panel, where new copies
#: start, and what the last pass did. One row.
_CREATE_EXTRA_COPIES = """
CREATE TABLE IF NOT EXISTS dedup_extra_copies (
  id        INTEGER PRIMARY KEY CHECK (id = 1),
  mode      TEXT CHECK(mode IS NULL OR mode IN ('sift','disk')),
  by_user   TEXT NOT NULL,
  since     INTEGER NOT NULL,
  ended_at  INTEGER,
  ran_mode  TEXT,
  removed   INTEGER NOT NULL DEFAULT 0,
  files     INTEGER NOT NULL DEFAULT 0,
  freed     INTEGER NOT NULL DEFAULT 0,
  left_said TEXT NOT NULL DEFAULT '{}'
)
"""

#: The copies the last pass left, with why. No foreign key: a copy gone since is not shown.
_CREATE_EXTRA_COPIES_LEFT = """
CREATE TABLE IF NOT EXISTS dedup_extra_copies_left (
  location_id      TEXT PRIMARY KEY,
  asset_id         TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  reason           TEXT NOT NULL,
  root_id          TEXT NOT NULL,
  rel_path         TEXT NOT NULL,
  archive_rel_path TEXT
) WITHOUT ROWID
"""


#: Each later step, its statements in order. At 8 a grouping kept before the list has no mark,
#: and groups again on its first read.
_LATER_STEPS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (7, (_CREATE_PENDING, *_PENDING_TRIGGERS, _RECOUNT_PENDING)),
    (8, (_CREATE_PAIR_CHANGES, _CREATE_PAIR_FLOOR, _FIRST_PAIR_FLOOR, *_PAIR_TRIGGERS)),
    (9, (_CREATE_EXTRA_COPIES, _CREATE_EXTRA_COPIES_LEFT)),
)


# SQLite resolves a foreign key's parent when a row is written; the triggers read `assets`.
register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["content"], baseline=4)
register_schema_invariant("dedup_mark_triggers", keep_the_mark_triggers)
register_schema_invariant("dedup_pending_triggers", keep_the_pending_count)
register_schema_invariant("dedup_pair_triggers", keep_the_pair_changes)
