# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files stored more than once, kept as rows by the writes that change their copies.

The exact-duplicates list, its position lookup and its totals would otherwise group every copy in
the library on each read. A trigger on every write that adds, removes or changes a present copy
works that one file out again from its own copies, in the write's own transaction, so the list is
as long as the files on it and the totals are one row.
"""

from __future__ import annotations

import json

from sift.kernel.content.schema import CONTENT_COMPONENT
from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

COMPONENT = "stored_twice"
VERSION = 1

_CREATE = (
    "CREATE TABLE IF NOT EXISTS stored_twice"
    " (asset_id TEXT PRIMARY KEY, extra INTEGER NOT NULL) WITHOUT ROWID"
)

_CREATE_TOTALS = """
CREATE TABLE IF NOT EXISTS stored_twice_totals (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  assets      INTEGER NOT NULL DEFAULT 0,
  reclaimable INTEGER NOT NULL DEFAULT 0
)
"""


#: One file worked out again from its present copies; `SUM - MAX` matches
#: `Redundancy.reclaimable_bytes`.
_AGAIN = """
  DELETE FROM stored_twice WHERE asset_id = {{ASSET}};
  INSERT INTO stored_twice (asset_id, extra)
  SELECT asset_id, COALESCE(SUM(size_bytes), 0) - COALESCE(MAX(size_bytes), 0)
    FROM asset_locations
   WHERE asset_id = {{ASSET}} AND status = 'present'
   GROUP BY asset_id
  HAVING COUNT(*) > 1;"""


def _again(asset: str) -> str:
    return splice(_AGAIN, ASSET=asset)


TRIGGERS = (
    "stored_twice_copy_added",
    "stored_twice_copy_removed",
    "stored_twice_copy_moved",
    "stored_twice_listed",
    "stored_twice_unlisted",
)

_TRIGGERS = (
    splice(
        "CREATE TRIGGER IF NOT EXISTS stored_twice_copy_added AFTER INSERT ON asset_locations"
        " WHEN NEW.status = 'present' BEGIN{{NEW}}\nEND",
        NEW=_again("NEW.asset_id"),
    ),
    splice(
        "CREATE TRIGGER IF NOT EXISTS stored_twice_copy_removed AFTER DELETE ON asset_locations"
        " WHEN OLD.status = 'present' BEGIN{{OLD}}\nEND",
        OLD=_again("OLD.asset_id"),
    ),
    splice(
        "CREATE TRIGGER IF NOT EXISTS stored_twice_copy_moved"
        " AFTER UPDATE OF asset_id, status, size_bytes ON asset_locations"
        " WHEN (OLD.status = 'present' OR NEW.status = 'present')"
        " AND (OLD.asset_id IS NOT NEW.asset_id OR OLD.status IS NOT NEW.status"
        " OR OLD.size_bytes IS NOT NEW.size_bytes)"
        " BEGIN{{OLD}}{{NEW}}\nEND",
        OLD=_again("OLD.asset_id"),
        NEW=_again("NEW.asset_id"),
    ),
    "CREATE TRIGGER IF NOT EXISTS stored_twice_listed AFTER INSERT ON stored_twice BEGIN"
    " UPDATE stored_twice_totals SET assets = assets + 1, reclaimable = reclaimable + NEW.extra"
    " WHERE id = 1; END",
    "CREATE TRIGGER IF NOT EXISTS stored_twice_unlisted AFTER DELETE ON stored_twice BEGIN"
    " UPDATE stored_twice_totals SET assets = assets - 1, reclaimable = reclaimable - OLD.extra"
    " WHERE id = 1; END",
)

#: Every file stored more than once, grouped afresh from the present copies' index.
FILLED = """
SELECT asset_id, COALESCE(SUM(size_bytes), 0) - COALESCE(MAX(size_bytes), 0)
  FROM asset_locations
 WHERE status = 'present'
 GROUP BY asset_id
HAVING COUNT(*) > 1"""

#: The list and its totals taken afresh: when the tables are made, and when a trigger was missing.
_FILL = (
    "DELETE FROM stored_twice",
    "INSERT OR REPLACE INTO stored_twice_totals (id, assets, reclaimable) VALUES (1, 0, 0)",
    splice("INSERT INTO stored_twice (asset_id, extra){{FILLED}}", FILLED=FILLED),
)

_PRESENT = """
SELECT json_group_array(name) FROM sqlite_master
 WHERE type = 'trigger' AND name IN (SELECT value FROM json_each(?))
"""

#: The files on the list, one page of them by id.
PAGE = "SELECT asset_id FROM stored_twice ORDER BY asset_id LIMIT :limit OFFSET :offset"

#: How many listed files sort before one, or no row when that file is not listed.
POSITION = """
SELECT (SELECT COUNT(*) FROM stored_twice WHERE asset_id < :asset_id) AS at
 WHERE EXISTS (SELECT 1 FROM stored_twice WHERE asset_id = :asset_id)
"""

TOTALS = "SELECT assets, reclaimable FROM stored_twice_totals WHERE id = 1"


async def keep_the_list(connection: Connection) -> None:
    """On every boot: a rebuild of `asset_locations` drops its triggers, and the writes made while
    one was gone were not kept, so the triggers are put back and the list taken afresh."""
    rows = list(await connection.execute_fetchall(_PRESENT, (json.dumps(TRIGGERS),)))
    there = set(json.loads(str(rows[0][0]) if rows else "[]"))
    if there >= set(TRIGGERS):
        return
    log.error("stored_twice.triggers_restored", missing=sorted(set(TRIGGERS) - there))
    for statement in (*_TRIGGERS, *_FILL):
        await connection.execute(statement)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        for statement in (_CREATE, _CREATE_TOTALS, *_TRIGGERS, *_FILL):
            await connection.execute(statement)


register_schema_initializer(
    COMPONENT, VERSION, initialize, depends_on=[CONTENT_COMPONENT], baseline=1
)
register_schema_invariant("stored_twice_triggers", keep_the_list)
