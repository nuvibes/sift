# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the scanner remembers about the files it would not take, keyed by path, size and mtime,
and for a file removed from Sift by its identity as well. A refused file is left where it is, so
without this every scan would refuse it again."""

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.ingress import Reason
from sift.kernel.migrations import column_exists

SCAN_MEMORY_COMPONENT = "scan_memory"
SCAN_MEMORY_VERSION = 3

# One row per path, rewritten when the file changes.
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
  UNIQUE(root_id, rel_path)
)
"""

_INDEXES = (
    # The hot path of every scan.
    "CREATE INDEX IF NOT EXISTS ix_scan_rejections_root ON scan_rejections(root_id, rel_path)",
)


#: Refusals under a rule the gate no longer applies, forgotten once so the next scan retries them.
_FORGET_RETIRED_REFUSALS = "DELETE FROM scan_rejections WHERE reason = ?"
_RETIRED_REASONS = (Reason.EXTENSION_CONTRADICTS_SIGNATURE.value,)

#: A file removed from Sift keeps its identity, so a moved or renamed copy of the same bytes is
#: still left out. Sought by size first: a scan hashes a file only when a removed one shares it.
_ADD_IDENTITY = "ALTER TABLE scan_rejections ADD COLUMN identity TEXT"
#: Whether the file was on disk at its path when last looked for. A removed file whose path has
#: gone keeps its row, so a copy found later is still left out; Skipped lists only the rest.
_ADD_ON_DISK = "ALTER TABLE scan_rejections ADD COLUMN on_disk INTEGER NOT NULL DEFAULT 1"
_INDEX_REMOVED_SIZES = (
    "CREATE INDEX IF NOT EXISTS ix_scan_rejections_removed"
    " ON scan_rejections(size_bytes, identity) WHERE identity IS NOT NULL"
)


async def initialize_scan_memory(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_SCAN_REJECTIONS)
        for index in _INDEXES:
            await connection.execute(index)
    if on_disk < 2:
        for reason in _RETIRED_REASONS:
            await connection.execute(_FORGET_RETIRED_REFUSALS, (reason,))
    if on_disk < 3:
        if not await column_exists(connection, "scan_rejections", "identity"):
            await connection.execute(_ADD_IDENTITY)
        if not await column_exists(connection, "scan_rejections", "on_disk"):
            await connection.execute(_ADD_ON_DISK)
        await connection.execute(_INDEX_REMOVED_SIZES)


register_schema_initializer(
    SCAN_MEMORY_COMPONENT,
    SCAN_MEMORY_VERSION,
    initialize_scan_memory,
    depends_on=["library"],
    baseline=1,
)
