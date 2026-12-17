# SPDX-License-Identifier: AGPL-3.0-or-later
"""What this feature records about the library: which files it has described, and with what model.

The vector table needs an extension that can be absent, so the store creates it on first real
need; this is the ordinary, resumable half a restart or a model change reads. The model is
recorded per file because two models' numbers mix without error and return wrong neighbours.
"""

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
  asset_id   TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  revision   TEXT NOT NULL,
  frames     INTEGER NOT NULL,
  indexed_at INTEGER NOT NULL
)
"""

_INDEXES = (
    # The sweep asks which files another model described, and must answer "none" on a settled
    # library without reading every row.
    "CREATE INDEX IF NOT EXISTS ix_semantic_revision ON semantic_indexed(revision)",
)


#: One file's whole description, pooled, in an ORDINARY table read by primary key (the frames'
#: virtual table cannot be indexed). Written with the frames (`VectorStore.describes`); the
#: revision is in the key, since one model's numbers mean nothing to another's; no foreign key,
#: since it lives and dies with the frames, swept by the same forgetting
#: (`store._ForgetFromVectors`).
_CREATE_POOLED = """
CREATE TABLE IF NOT EXISTS semantic_pooled (
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  pooled   BLOB NOT NULL,
  PRIMARY KEY (asset_id, revision)
)
"""


#: Which file each vector is of, by rowid: the virtual tables keep it as text read row by row, so
#: a viewer's scope is a join here. No foreign key, as `semantic_pooled` has none.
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
  asset_id TEXT NOT NULL UNIQUE,
  revision TEXT NOT NULL
)
""",
)


#: How many files each model has described and how many frames it holds, kept by the triggers
#: below so the settings pane reads rows rather than counting the index.
_CREATE_COUNTS = """
CREATE TABLE IF NOT EXISTS semantic_counts (
  revision TEXT PRIMARY KEY,
  files    INTEGER NOT NULL DEFAULT 0,
  frames   INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID
"""

#: Files whose numbers are held with no record beside them. A deleted file's record goes with it
#: and its numbers cannot (no foreign key on a virtual table), so every file that has left the
#: library is in here, and Maintenance asks the kernel about these alone.
_CREATE_UNRECORDED = """
CREATE TABLE IF NOT EXISTS semantic_unrecorded (
  asset_id TEXT PRIMARY KEY
) WITHOUT ROWID
"""

# Each count's row is made on its model's first file. No conflict clause in a trigger body: the
# statement that fired it would override it.
_TRIGGERS = (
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
    """
CREATE TRIGGER IF NOT EXISTS semantic_unrecorded_keyed AFTER INSERT ON semantic_file_keys BEGIN
  INSERT INTO semantic_unrecorded (asset_id) SELECT NEW.asset_id
   WHERE NOT EXISTS (SELECT 1 FROM semantic_indexed WHERE asset_id = NEW.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = NEW.asset_id);
END
""",
    """
CREATE TRIGGER IF NOT EXISTS semantic_unrecorded_unkeyed AFTER DELETE ON semantic_file_keys BEGIN
  DELETE FROM semantic_unrecorded WHERE asset_id = OLD.asset_id;
END
""",
)

#: The counts and the unrecorded files of an index described before they were kept, taken again
#: from nothing so the step can be run twice.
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


#: Each frame's numbers in an ordinary table beside the vector table, which a whole read of takes
#: minutes, so the frames' copy (`kept_files.KeptFrames`) is read from here in key order. Written
#: in the same transaction as the vector row; no foreign key, as `semantic_pooled` has none.
_CREATE_FRAME_VECTORS = """
CREATE TABLE IF NOT EXISTS semantic_frame_vectors (
  frame    INTEGER PRIMARY KEY,
  asset_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  at_ms    INTEGER NOT NULL,
  vector   BLOB NOT NULL
)
"""

#: The frames held before the plain table, still to be copied into it: keys after `after` up to
#: `upto`. One row or none. Copied in the background (`store.frame_vectors_filled`), never here.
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


#: The two hashes a file's Similar compares, mirrored by the triggers below in the transaction of
#: each write to `assets` (`prints` reads it): one row per file that has or had a fingerprint,
#: both NULL once it has none, `mark` above every other row's after each write. The blocks of a
#: 16-digit `phash` are indexed four digits at a time; every other `phash` by its length.
_CREATE_PRINTS = (
    """
CREATE TABLE IF NOT EXISTS similar_prints (
  asset_id  TEXT NOT NULL UNIQUE,
  mark      INTEGER NOT NULL,
  phash     TEXT,
  videohash TEXT
)
""",
    # The changes since a mark; the rows the fill wrote carry 0 and are no change.
    "CREATE INDEX IF NOT EXISTS ix_similar_prints_mark ON similar_prints(mark) WHERE mark > 0",
    # The gone files' rows, taken out once the copy has seen them.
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
    # The files `assets` held before the triggers, owed to the mirror from after this id.
    "CREATE TABLE IF NOT EXISTS similar_prints_owed (after TEXT NOT NULL)",
)

#: Every file owed to the mirror, filled behind the start (`prints.PrintsTable.fill`).
OWE_EVERY_PRINT = (
    "DELETE FROM similar_prints_owed",
    "INSERT INTO similar_prints_owed (after) VALUES ('')",
)

_MEMBER = "{0}.phash IS NOT NULL OR {0}.video_phash IS NOT NULL"

#: One file's row as it is now, its mark above every other; no conflict clause, which the
#: statement that fired the trigger would override.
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

#: How many of the mirror's triggers are on `assets`, given their names as a JSON list.
PRESENT_PRINT_TRIGGERS = """
SELECT COUNT(*) AS present FROM sqlite_master
 WHERE type = 'trigger' AND tbl_name = 'assets' AND name IN (SELECT value FROM json_each(?))
"""


async def keep_the_print_triggers(connection: Connection) -> None:
    """On every boot: a rebuild of `assets` drops its triggers, and the mirror would fall behind
    unseen, so they are made again and the mirror emptied and owed whole."""
    rows = list(
        await connection.execute_fetchall(PRESENT_PRINT_TRIGGERS, (json.dumps(PRINT_TRIGGERS),))
    )
    if rows and int(rows[0][0]) == len(PRINT_TRIGGERS):
        return
    log.error("similar.triggers_restored", at="boot")
    for statement in (*_PRINT_TRIGGERS, "DELETE FROM similar_prints", *OWE_EVERY_PRINT):
        await connection.execute(statement)


#: Version 8: a file may be described by two sets at once, the one the library reads and the one
#: a switch-over writes beside it, so the record and the files' keys are keyed by both. Each table
#: is made again and copied, its triggers with it, then the counts taken again.
_REKEY = (
    # Each names the other table, which a rename checks, so they go first and are made again.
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
    # One revision's rows are cleared a batch at a time, found by these.
    "CREATE INDEX IF NOT EXISTS ix_semantic_file_keys_revision"
    " ON semantic_file_keys(revision, file)",
    "CREATE INDEX IF NOT EXISTS ix_semantic_frame_keys_revision"
    " ON semantic_frame_keys(revision, frame)",
)


def _trigger_named(name: str) -> str:
    (found,) = (one for one in _TRIGGERS if one.split()[5] == name)
    return found


#: The counts' triggers on the two tables made again, as version 5 made them, but for the
#: unrecorded files, counted now by file rather than by record: a file is unrecorded while it
#: holds numbers under any set and is on record under none.
_TRIGGERS_BY_SET = (
    _trigger_named("semantic_counts_file_added"),
    _trigger_named("semantic_counts_file_moved"),
    """
CREATE TRIGGER semantic_counts_file_removed AFTER DELETE ON semantic_indexed BEGIN
  UPDATE semantic_counts SET files = files - 1 WHERE revision = OLD.revision;
  INSERT INTO semantic_unrecorded (asset_id) SELECT OLD.asset_id
   WHERE EXISTS (SELECT 1 FROM semantic_file_keys WHERE asset_id = OLD.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_indexed WHERE asset_id = OLD.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = OLD.asset_id);
END
""",
    """
CREATE TRIGGER semantic_unrecorded_keyed AFTER INSERT ON semantic_file_keys BEGIN
  INSERT INTO semantic_unrecorded (asset_id) SELECT NEW.asset_id
   WHERE NOT EXISTS (SELECT 1 FROM semantic_indexed WHERE asset_id = NEW.asset_id)
     AND NOT EXISTS (SELECT 1 FROM semantic_unrecorded WHERE asset_id = NEW.asset_id);
END
""",
    """
CREATE TRIGGER semantic_unrecorded_unkeyed AFTER DELETE ON semantic_file_keys BEGIN
  DELETE FROM semantic_unrecorded WHERE asset_id = OLD.asset_id
   AND NOT EXISTS (SELECT 1 FROM semantic_file_keys WHERE asset_id = OLD.asset_id);
END
""",
)

#: Which set the library reads, and which a switch-over is writing beside it (NULL: none). One
#: row. Filled from what is held: a library with any file described by `compact` reads it, and
#: one that also holds `standard` descriptions has a switch-over under way.
_CREATE_SET = """
CREATE TABLE IF NOT EXISTS semantic_set (
  id      INTEGER PRIMARY KEY CHECK (id = 1),
  reading TEXT NOT NULL,
  beside  TEXT
)
"""
_FILL_SET = "INSERT OR IGNORE INTO semantic_set (id, reading, beside) VALUES (1, ?, ?)"
_FILES_OF = "SELECT COALESCE(SUM(files), 0) AS files FROM semantic_counts WHERE revision = ?"
#: The set chosen before there was one set: the removed setting's row, read only where the
#: settings table is there already, as it is in every library this step brings forward.
_CHOSEN = "SELECT value FROM app_settings WHERE key = 'semantic.model'"
_SETTINGS_KEPT = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'app_settings'"


async def _chosen_before(connection: Connection) -> str | None:
    """The set a person had chosen, as one of today's two, or None where nobody chose."""
    if not await connection.execute_fetchall(_SETTINGS_KEPT):
        return None
    rows = list(await connection.execute_fetchall(_CHOSEN))
    try:
        chosen = json.loads(str(rows[0][0])) if rows else None
    except ValueError:
        return None
    # `full` writes under the standard set's revision: the same descriptions.
    return {
        weights.COMPACT: weights.COMPACT,
        weights.STANDARD: weights.STANDARD,
        "full": weights.STANDARD,
    }.get(chosen if isinstance(chosen, str) else "")


async def _set_read(connection: Connection) -> tuple[str, str | None]:
    """Which set a library described before the step reads, and which is written beside it.

    The set the person chose, unless it described nothing and the other did; where nobody
    chose, the set that described more. The new set is beside a library reading compact only
    where it has described something; any other set held is cleared after the start."""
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


async def _by_set(connection: Connection) -> None:
    await _each(connection, (*_REKEY, *_TRIGGERS_BY_SET, *_MARKS, *_FILL))
    await connection.execute(_CREATE_SET)
    await connection.execute(_FILL_SET, await _set_read(connection))


async def _each(connection: Connection, statements: Sequence[str]) -> None:
    for statement in statements:
        await connection.execute(statement)


#: Made on import, so a kept count knows this table marks whatever version the library is at.
_MARKS = marks("semantic_indexed")


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await _each(connection, (_CREATE_INDEXED, *_INDEXES, _CREATE_POOLED))
    if on_disk < 3:
        await _each(connection, _CREATE_KEYS)
        await index_files(connection)
    # Version 4: a description written or forgotten marks its file for the passes' kept counts.
    if on_disk < 4:
        await _each(connection, _MARKS)
    # Version 5: each model's files and frames, and the files held with no record, kept as rows.
    if on_disk < 5:
        await _each(connection, (_CREATE_COUNTS, _CREATE_UNRECORDED, *_TRIGGERS, *_FILL))
    # Version 6: each frame's numbers in a plain table, what is already held owed to it.
    if on_disk < 6:
        await _each(connection, (_CREATE_FRAME_VECTORS, _CREATE_OWED, _OWE_EVERY_FRAME))
    # Version 7: the hashes a file's Similar compares, mirrored by triggers; the files already
    # held are owed to it and filled behind the start.
    if on_disk < 7:
        await _each(connection, (*_CREATE_PRINTS, *_PRINT_TRIGGERS, *OWE_EVERY_PRINT))
    # Version 8: two sets of descriptions beside each other, and which one the library reads.
    if on_disk < 8:
        await _by_set(connection)


# On the content component for the tables its marks write into.
register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["content"], baseline=2)
register_schema_invariant("similar_prints_triggers", keep_the_print_triggers)
