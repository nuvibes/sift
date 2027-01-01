# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.content.backlog import marks
from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.log import get_logger
from sift.slices.semantic import weights
from sift.slices.semantic.store import index_files

log = get_logger(__name__)

COMPONENT = "semantic"
VERSION = 8

_CREATE_INDEXED = """
CREATE TABLE IF NOT EXISTS semantic_indexed (
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  revision   TEXT NOT NULL,
  frames     INTEGER NOT NULL,
  indexed_at INTEGER NOT NULL,
  PRIMARY KEY (asset_id, revision)
)
"""

_INDEXES = ("CREATE INDEX IF NOT EXISTS ix_semantic_revision ON semantic_indexed(revision)",)


_CREATE_POOLED = """
CREATE TABLE IF NOT EXISTS semantic_pooled (
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  pooled   BLOB NOT NULL,
  PRIMARY KEY (asset_id, revision)
)
"""


_CREATE_KEYS = (
    """
CREATE TABLE IF NOT EXISTS semantic_frame_keys (
  frame    INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL
)
""",
    "CREATE INDEX IF NOT EXISTS ix_semantic_frame_keys_asset ON semantic_frame_keys(asset_id)",
    """
CREATE TABLE IF NOT EXISTS semantic_file_keys (
  file     INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  UNIQUE (asset_id, revision)
)
""",
)


_CREATE_COUNTS = """
CREATE TABLE IF NOT EXISTS semantic_counts (
  revision TEXT PRIMARY KEY,
  files    INTEGER NOT NULL DEFAULT 0,
  frames   INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID
"""

_CREATE_UNRECORDED = """
CREATE TABLE IF NOT EXISTS semantic_unrecorded (
  asset_id TEXT PRIMARY KEY
) WITHOUT ROWID
"""

# quirk: SQLite overrides a conflict clause inside a trigger with that of the statement that fired it
_TRIGGERS_BY_SET = (
    """
CREATE TRIGGER IF NOT EXISTS semantic_counts_file_added AFTER INSERT ON semantic_indexed BEGIN
  INSERT INTO semantic_counts (revision) SELECT NEW.revision
   WHERE NOT EXISTS (SELECT 1 FROM semantic_counts WHERE revision = NEW.revision);
  UPDATE semantic_counts SET files = files + 1 WHERE revision = NEW.revision;
  DELETE FROM semantic_unrecorded WHERE asset_id = NEW.asset_id;
END
""",
    """
CREATE TRIGGER IF NOT EXISTS semantic_counts_file_removed AFTER DELETE ON semantic_indexed BEGIN
  UPDATE semantic_counts SET files = files - 1 WHERE revision = OLD.revision;
  INSERT INTO semantic_unrecorded (asset_id) SELECT OLD.asset_id
   WHERE EXISTS (SELECT 1 FROM semantic_file_keys WHERE asset_id = OLD.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_indexed WHERE asset_id = OLD.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = OLD.asset_id);
END
""",
    """
CREATE TRIGGER IF NOT EXISTS semantic_counts_file_moved
AFTER UPDATE OF revision ON semantic_indexed WHEN OLD.revision IS NOT NEW.revision BEGIN
  UPDATE semantic_counts SET files = files - 1 WHERE revision = OLD.revision;
  INSERT INTO semantic_counts (revision) SELECT NEW.revision
   WHERE NOT EXISTS (SELECT 1 FROM semantic_counts WHERE revision = NEW.revision);
  UPDATE semantic_counts SET files = files + 1 WHERE revision = NEW.revision;
END
""",
    """
CREATE TRIGGER IF NOT EXISTS semantic_unrecorded_keyed AFTER INSERT ON semantic_file_keys BEGIN
  INSERT INTO semantic_unrecorded (asset_id) SELECT NEW.asset_id
   WHERE NOT EXISTS (SELECT 1 FROM semantic_indexed WHERE asset_id = NEW.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = NEW.asset_id);
END
""",
    """
CREATE TRIGGER IF NOT EXISTS semantic_unrecorded_unkeyed AFTER DELETE ON semantic_file_keys BEGIN
  DELETE FROM semantic_unrecorded WHERE asset_id = OLD.asset_id
   AND NOT EXISTS (SELECT 1 FROM semantic_file_keys WHERE asset_id = OLD.asset_id);
END
""",
)

_TRIGGERS = (
    *_TRIGGERS_BY_SET,
    """
CREATE TRIGGER IF NOT EXISTS semantic_counts_frame_added AFTER INSERT ON semantic_frame_keys BEGIN
  INSERT INTO semantic_counts (revision) SELECT NEW.revision
   WHERE NOT EXISTS (SELECT 1 FROM semantic_counts WHERE revision = NEW.revision);
  UPDATE semantic_counts SET frames = frames + 1 WHERE revision = NEW.revision;
END
""",
    """
CREATE TRIGGER IF NOT EXISTS semantic_counts_frame_removed AFTER DELETE ON semantic_frame_keys BEGIN
  UPDATE semantic_counts SET frames = frames - 1 WHERE revision = OLD.revision;
END
""",
)

_FILL = (
    "DELETE FROM semantic_counts",
    "DELETE FROM semantic_unrecorded",
    """
INSERT INTO semantic_counts (revision, files, frames)
SELECT revision, SUM(files), SUM(frames) FROM (
  SELECT revision, COUNT(*) AS files, 0 AS frames FROM semantic_indexed GROUP BY revision
  UNION ALL
  SELECT revision, 0, COUNT(*) FROM semantic_frame_keys GROUP BY revision
) GROUP BY revision
""",
    "INSERT INTO semantic_unrecorded (asset_id) SELECT k.asset_id FROM semantic_file_keys k"
    " WHERE NOT EXISTS (SELECT 1 FROM semantic_indexed i WHERE i.asset_id = k.asset_id)",
)


_CREATE_FRAME_VECTORS = """
CREATE TABLE IF NOT EXISTS semantic_frame_vectors (
  frame    INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  at_ms    INTEGER NOT NULL,
  vector   BLOB NOT NULL
)
"""

_CREATE_OWED = """
CREATE TABLE IF NOT EXISTS semantic_frame_vectors_owed (
  after INTEGER NOT NULL,
  upto  INTEGER NOT NULL
)
"""
_OWE_EVERY_FRAME = (
    "INSERT INTO semantic_frame_vectors_owed (after, upto)"
    " SELECT 0, MAX(frame) FROM semantic_frame_keys HAVING MAX(frame) IS NOT NULL"
)


_CREATE_PRINTS = (
    """
CREATE TABLE IF NOT EXISTS similar_prints (
  asset_id  TEXT NOT NULL UNIQUE,
  mark      INTEGER NOT NULL,
  phash     TEXT,
  videohash TEXT
)
""",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_mark ON similar_prints(mark) WHERE mark > 0",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_gone ON similar_prints(mark)"
    " WHERE phash IS NULL AND videohash IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_block0 ON similar_prints(substr(phash, 1, 4))"
    " WHERE length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*'",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_block1 ON similar_prints(substr(phash, 5, 4))"
    " WHERE length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*'",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_block2 ON similar_prints(substr(phash, 9, 4))"
    " WHERE length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*'",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_block3 ON similar_prints(substr(phash, 13, 4))"
    " WHERE length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*'",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_loose ON similar_prints(length(phash))"
    " WHERE phash <> '' AND NOT (length(phash) = 16 AND phash NOT GLOB '*[^0-9a-f]*')",
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_wide ON similar_prints(length(videohash))"
    " WHERE videohash <> ''",
    "CREATE TABLE IF NOT EXISTS similar_prints_owed (after TEXT NOT NULL)",
)

OWE_EVERY_PRINT = (
    "DELETE FROM similar_prints_owed",
    "INSERT INTO similar_prints_owed (after) VALUES ('')",
)

_MEMBER = "{0}.phash IS NOT NULL OR {0}.video_phash IS NOT NULL"

_PUT_PRINT = """
  UPDATE similar_prints
     SET mark = (SELECT COALESCE(MAX(mark), 0) + 1 FROM similar_prints WHERE mark > 0),
         phash = {phash}, videohash = {videohash}
   WHERE asset_id = {id};
  INSERT INTO similar_prints (asset_id, mark, phash, videohash)
  SELECT {id}, (SELECT COALESCE(MAX(mark), 0) + 1 FROM similar_prints WHERE mark > 0),
         {phash}, {videohash}
   WHERE NOT EXISTS (SELECT 1 FROM similar_prints WHERE asset_id = {id});
"""

PRINT_TRIGGERS = ("similar_print_added", "similar_print_removed", "similar_print_moved")

_PRINT_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS similar_print_added AFTER INSERT ON assets"
    f" WHEN {_MEMBER.format('NEW')} BEGIN"
    + _PUT_PRINT.format(id="NEW.id", phash="NEW.phash", videohash="NEW.videohash")
    + "END",
    "CREATE TRIGGER IF NOT EXISTS similar_print_removed AFTER DELETE ON assets"
    f" WHEN {_MEMBER.format('OLD')} BEGIN"
    + _PUT_PRINT.format(id="OLD.id", phash="NULL", videohash="NULL")
    + "END",
    "CREATE TRIGGER IF NOT EXISTS similar_print_moved"
    " AFTER UPDATE OF phash, videohash, video_phash ON assets"
    f" WHEN ({_MEMBER.format('NEW')} OR {_MEMBER.format('OLD')})"
    " AND (NEW.phash IS NOT OLD.phash OR NEW.videohash IS NOT OLD.videohash"
    " OR (NEW.video_phash IS NULL) IS NOT (OLD.video_phash IS NULL)) BEGIN"
    + _PUT_PRINT.format(
        id="NEW.id",
        phash=f"CASE WHEN {_MEMBER.format('NEW')} THEN NEW.phash END",
        videohash=f"CASE WHEN {_MEMBER.format('NEW')} THEN NEW.videohash END",
    )
    + "END",
)

PRESENT_PRINT_TRIGGERS = """
SELECT COUNT(*) AS present FROM sqlite_master
 WHERE type = 'trigger' AND tbl_name = 'assets' AND name IN (SELECT value FROM json_each(?))
"""


async def keep_the_print_triggers(connection: Connection) -> None:
    # quirk: SQLite drops a table's triggers with the table, so a rebuild of a table loses them
    rows = list(
        await connection.execute_fetchall(PRESENT_PRINT_TRIGGERS, (json.dumps(PRINT_TRIGGERS),))
    )
    if rows and int(rows[0][0]) == len(PRINT_TRIGGERS):
        return
    log.error("similar.triggers_restored", at="boot")
    for statement in (*_PRINT_TRIGGERS, "DELETE FROM similar_prints", *OWE_EVERY_PRINT):
        await connection.execute(statement)


_REKEY = (
    "DROP TRIGGER IF EXISTS semantic_unrecorded_keyed",
    "DROP TRIGGER IF EXISTS semantic_unrecorded_unkeyed",
    "DROP TRIGGER IF EXISTS semantic_counts_file_removed",
    """
CREATE TABLE semantic_indexed_by_set (
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  revision   TEXT NOT NULL,
  frames     INTEGER NOT NULL,
  indexed_at INTEGER NOT NULL,
  PRIMARY KEY (asset_id, revision)
)
""",
    "INSERT INTO semantic_indexed_by_set (asset_id, revision, frames, indexed_at)"
    " SELECT asset_id, revision, frames, indexed_at FROM semantic_indexed",
    "DROP TABLE semantic_indexed",
    "ALTER TABLE semantic_indexed_by_set RENAME TO semantic_indexed",
    *_INDEXES,
    """
CREATE TABLE semantic_file_keys_by_set (
  file     INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  UNIQUE (asset_id, revision)
)
""",
    "INSERT INTO semantic_file_keys_by_set (file, asset_id, revision)"
    " SELECT file, asset_id, revision FROM semantic_file_keys",
    "DROP TABLE semantic_file_keys",
    "ALTER TABLE semantic_file_keys_by_set RENAME TO semantic_file_keys",
)

_REVISION_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_semantic_file_keys_revision"
    " ON semantic_file_keys(revision, file)",
    "CREATE INDEX IF NOT EXISTS ix_semantic_frame_keys_revision"
    " ON semantic_frame_keys(revision, frame)",
)


_CREATE_SET = """
CREATE TABLE IF NOT EXISTS semantic_set (
  id      INTEGER PRIMARY KEY CHECK (id = 1),
  reading TEXT NOT NULL,
  beside  TEXT
)
"""
_FILL_SET = "INSERT OR IGNORE INTO semantic_set (id, reading, beside) VALUES (1, ?, ?)"
_FILES_OF = "SELECT COALESCE(SUM(files), 0) AS files FROM semantic_counts WHERE revision = ?"
_CHOSEN = "SELECT value FROM app_settings WHERE key = 'semantic.model'"
_SETTINGS_KEPT = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'app_settings'"


async def _chosen_before(connection: Connection) -> str | None:
    if not await connection.execute_fetchall(_SETTINGS_KEPT):
        return None
    rows = list(await connection.execute_fetchall(_CHOSEN))
    try:
        chosen = json.loads(str(rows[0][0])) if rows else None
    except ValueError:
        return None
    return {
        weights.COMPACT: weights.COMPACT,
        weights.STANDARD: weights.STANDARD,
        "full": weights.STANDARD,
    }.get(chosen if isinstance(chosen, str) else "")


async def _set_read(connection: Connection) -> tuple[str, str | None]:
    held = {}
    for family in (weights.COMPACT, weights.STANDARD):
        rows = list(await connection.execute_fetchall(_FILES_OF, (weights.revision_of(family),)))
        held[family] = int(rows[0][0])
    other = {weights.COMPACT: weights.STANDARD, weights.STANDARD: weights.COMPACT}
    chosen = await _chosen_before(connection)
    if chosen is None or (held[chosen] == 0 and held[other[chosen]] > 0):
        chosen = (
            weights.COMPACT if held[weights.COMPACT] > held[weights.STANDARD] else weights.STANDARD
        )
    beside = weights.STANDARD if chosen == weights.COMPACT and held[weights.STANDARD] else None
    return chosen, beside


async def _keep_the_set(connection: Connection) -> None:
    await connection.execute(_CREATE_SET)
    await connection.execute(_FILL_SET, await _set_read(connection))


async def _each(connection: Connection, statements: Sequence[str]) -> None:
    for statement in statements:
        await connection.execute(statement)


_MARKS = marks("semantic_indexed")


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await _each(connection, (_CREATE_INDEXED, *_INDEXES, _CREATE_POOLED))
    if on_disk < 3:
        await _each(connection, _CREATE_KEYS)
        await index_files(connection)
    if on_disk < 4:
        await _each(connection, _MARKS)
    if on_disk < 5:
        await _each(connection, (_CREATE_COUNTS, _CREATE_UNRECORDED, *_TRIGGERS, *_FILL))
    if on_disk < 6:
        await _each(connection, (_CREATE_FRAME_VECTORS, _CREATE_OWED, _OWE_EVERY_FRAME))
    if on_disk < 7:
        await _each(connection, (*_CREATE_PRINTS, *_PRINT_TRIGGERS, *OWE_EVERY_PRINT))
    if 0 < on_disk < 8:
        await _each(connection, (*_REKEY, *_TRIGGERS_BY_SET, *_MARKS, *_FILL))
    if on_disk < 8:
        await _each(connection, _REVISION_INDEXES)
        await _keep_the_set(connection)


register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["content"], baseline=2)
register_schema_invariant("similar_prints_triggers", keep_the_print_triggers)
