# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.ingress import Reason
from sift.kernel.migrations import column_exists

SCAN_MEMORY_COMPONENT = "scan_memory"
SCAN_MEMORY_VERSION = 8

_CREATE_SCAN_REJECTIONS = """
CREATE TABLE IF NOT EXISTS scan_rejections (
  id            TEXT PRIMARY KEY,
  root_id       TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  rel_path      TEXT NOT NULL,
  size_bytes    INTEGER NOT NULL,
  mtime_ns      INTEGER NOT NULL,
  reason        TEXT NOT NULL,
  detected      TEXT,
  first_seen_at INTEGER NOT NULL,
  last_seen_at  INTEGER NOT NULL,
  identity      TEXT,
  on_disk       INTEGER NOT NULL DEFAULT 1,
  asset_id      TEXT,
  UNIQUE(root_id, rel_path)
)
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_scan_rejections_root ON scan_rejections(root_id, rel_path)",
)


_FORGET_RETIRED_REFUSALS = "DELETE FROM scan_rejections WHERE reason = ?"
_RETIRED_REASONS = (Reason.EXTENSION_CONTRADICTS_SIGNATURE.value,)

_ADD_IDENTITY = "ALTER TABLE scan_rejections ADD COLUMN identity TEXT"
_ADD_ON_DISK = "ALTER TABLE scan_rejections ADD COLUMN on_disk INTEGER NOT NULL DEFAULT 1"
_ADD_ASSET_ID = "ALTER TABLE scan_rejections ADD COLUMN asset_id TEXT"
_INDEX_REMOVED_SIZES = (
    "CREATE INDEX IF NOT EXISTS ix_scan_rejections_removed"
    " ON scan_rejections(size_bytes, identity) WHERE identity IS NOT NULL"
)


_CREATE_SCAN_ARCHIVES = """
CREATE TABLE IF NOT EXISTS scan_archives (
  root_id    TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  rel_path   TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  mtime_ns   INTEGER NOT NULL,
  pictures   INTEGER NOT NULL,
  taken_at   INTEGER NOT NULL,
  PRIMARY KEY(root_id, rel_path)
)
"""

_ARCHIVE_FORGOTTEN_ON = (
    """
CREATE TRIGGER IF NOT EXISTS scan_archives_removed_added AFTER INSERT ON scan_rejections
BEGIN
  DELETE FROM scan_archives
   WHERE root_id = NEW.root_id
     AND substr(NEW.rel_path, 1, length(rel_path) + 1) = rel_path || '/';
END
""",
    """
CREATE TRIGGER IF NOT EXISTS scan_archives_removed_moved AFTER UPDATE ON scan_rejections
BEGIN
  DELETE FROM scan_archives
   WHERE root_id = NEW.root_id
     AND substr(NEW.rel_path, 1, length(rel_path) + 1) = rel_path || '/';
END
""",
    """
CREATE TRIGGER IF NOT EXISTS scan_archives_removed_gone AFTER DELETE ON scan_rejections
BEGIN
  DELETE FROM scan_archives
   WHERE root_id = OLD.root_id
     AND substr(OLD.rel_path, 1, length(rel_path) + 1) = rel_path || '/';
END
""",
)


_CREATE_ROOT_MOVES = """
CREATE TABLE IF NOT EXISTS library_root_moves (
  id         TEXT NOT NULL,
  root_id    TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  from_path  TEXT NOT NULL,
  to_path    TEXT NOT NULL,
  from_start TEXT NOT NULL,
  to_start   TEXT NOT NULL,
  moved_by   TEXT,
  moved_at   INTEGER NOT NULL,
  PRIMARY KEY (id, root_id)
)
"""
_INDEX_ROOT_MOVES = (
    "CREATE INDEX IF NOT EXISTS ix_library_root_moves_at ON library_root_moves(moved_at)"
)


_CREATE_MOVES_OWED = """
CREATE TABLE IF NOT EXISTS library_root_moves_owed (
  change_id  TEXT NOT NULL,
  root_id    TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('file', 'archive', 'folder', 'waiting')),
  rel_path   TEXT NOT NULL,
  size_bytes INTEGER,
  mtime_ns   INTEGER,
  seen       REAL,
  waiting_id TEXT,
  position   INTEGER
)
"""
_INDEX_MOVES_OWED = (
    "CREATE INDEX IF NOT EXISTS ix_library_root_moves_owed_root"
    " ON library_root_moves_owed(root_id, change_id)"
)

_INDEX_LISTED = (
    "CREATE INDEX IF NOT EXISTS ix_scan_rejections_listed"
    " ON scan_rejections(root_id, rel_path) WHERE on_disk = 1"
)


async def _create_archive_memory(connection: Connection) -> None:
    await connection.execute(_CREATE_SCAN_ARCHIVES)
    for trigger in _ARCHIVE_FORGOTTEN_ON:
        await connection.execute(trigger)


async def initialize_scan_memory(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_SCAN_REJECTIONS)
        for index in _INDEXES:
            await connection.execute(index)
    if on_disk < 2:
        for reason in _RETIRED_REASONS:
            await connection.execute(_FORGET_RETIRED_REFUSALS, (reason,))
    if 0 < on_disk < 3:
        if not await column_exists(connection, "scan_rejections", "identity"):
            await connection.execute(_ADD_IDENTITY)
        if not await column_exists(connection, "scan_rejections", "on_disk"):
            await connection.execute(_ADD_ON_DISK)
    if on_disk < 3:
        await connection.execute(_INDEX_REMOVED_SIZES)
    if on_disk < 4:
        await _create_archive_memory(connection)
    await _change_location_memory(connection, on_disk)


async def _change_location_memory(connection: Connection, on_disk: int) -> None:
    if on_disk < 5:
        await connection.execute(_CREATE_ROOT_MOVES)
        await connection.execute(_INDEX_ROOT_MOVES)
    if on_disk < 6:
        await connection.execute(_CREATE_MOVES_OWED)
        await connection.execute(_INDEX_MOVES_OWED)
    if on_disk < 7:
        await connection.execute(_INDEX_LISTED)
    if 0 < on_disk < 8 and not await column_exists(connection, "scan_rejections", "asset_id"):
        await connection.execute(_ADD_ASSET_ID)


register_schema_initializer(
    SCAN_MEMORY_COMPONENT,
    SCAN_MEMORY_VERSION,
    initialize_scan_memory,
    depends_on=["library"],
    baseline=1,
)
