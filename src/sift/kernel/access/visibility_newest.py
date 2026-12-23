# SPDX-License-Identifier: AGPL-3.0-or-later
"""The newest file under each folder, kept per user beside the folder's count: of every file they may
see (`newest`) and of those not held back (`newest_shown`), so a level of folders is put in order of
its newest import, and given its covers, by a seek per folder.

A row holds the file's id, and the time is read off the file. NULL is no such file; `TO_FIND` is one
that went (hidden, deleted, moved away): a page behind the write finds the next, from the folders
directly inside and the files directly in it, and until then a reader walks that one folder.
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

from sift.kernel.log import get_logger
from sift.kernel.migrations import column_exists

if TYPE_CHECKING:
    from sift.kernel.db import Connection

log = get_logger("sift.kernel.access.visibility")

TO_FIND = ""

#: Each kept column and what its files are held to.
COLUMNS: dict[str, str] = {"newest": "", "newest_shown": " AND v.concealed = 0"}

# Partial: a folder's row alone holds one. The unfound ones are its first entries.
CREATE_INDEXES = tuple(
    f"CREATE INDEX IF NOT EXISTS ix_viewer_entity_counts_{column}"
    f" ON viewer_entity_counts({column}) WHERE {column} IS NOT NULL"
    for column in COLUMNS
)

#: A file's place in the order of a folder's newest: its import time, then its id.
_ORDER = "printf('%020d', {file}.added_at) || {file}.id"
_ID_FROM = 21

# What a file no longer there, or no longer theirs, was the newest of is found again...
_GONE = (
    "UPDATE viewer_entity_counts SET <<COLUMN>> = '' WHERE kind = 'folder'"
    " AND <<COLUMN>> IN (<<ASSETS>>) AND NOT EXISTS (SELECT 1 FROM viewer_assets v"
    " CROSS JOIN asset_locations l ON l.asset_id = v.asset_id"
    " CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id"
    " AND an.ancestor_id = viewer_entity_counts.object_id"
    " WHERE v.user_id = viewer_entity_counts.user_id"
    " AND v.asset_id = viewer_entity_counts.<<COLUMN>><<HELD>>)"
)
# ...and a file newly theirs, or newly under a folder, is its newest where it is newer. Only a pair
# whose answer moved, or whose file was read whole before the change, can have either.
_CAME = (
    "UPDATE viewer_entity_counts SET <<COLUMN>> = substr(c.best, <<FROM>>) FROM ("
    "SELECT o.user_id AS viewer, an.ancestor_id AS folder, MAX(<<ORDER>>) AS best"
    " FROM visibility_owed o"
    " CROSS JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " CROSS JOIN assets a ON a.id = o.asset_id"
    " CROSS JOIN asset_locations l ON l.asset_id = o.asset_id"
    " CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id"
    " WHERE o.asset_id IN (<<ASSETS>>)<<HELD>> AND (o.concealed IS NOT v.concealed"
    " OR EXISTS (SELECT 1 FROM visibility_members r"
    " WHERE r.asset_id = o.asset_id AND r.side = 0 AND r.kind = '#'))"
    " GROUP BY o.user_id, an.ancestor_id) c"
    " WHERE viewer_entity_counts.user_id = c.viewer AND viewer_entity_counts.kind = 'folder'"
    " AND viewer_entity_counts.object_id = c.folder"
    " AND viewer_entity_counts.<<COLUMN>> IS NOT ''"
    " AND (viewer_entity_counts.<<COLUMN>> IS NULL OR c.best > (SELECT <<HELD_ORDER>>"
    " FROM assets b WHERE b.id = viewer_entity_counts.<<COLUMN>>))"
)


def _of(template: str, column: str) -> str:
    return (
        template.replace("<<COLUMN>>", column)
        .replace("<<HELD>>", COLUMNS[column])
        .replace("<<ORDER>>", _ORDER.format(file="a"))
        .replace("<<HELD_ORDER>>", _ORDER.format(file="b"))
        .replace("<<FROM>>", str(_ID_FROM))
    )


#: What a fold adds once the counts have moved, before it lets the files go.
FOLDED = tuple(_of(one, column) for column in COLUMNS for one in (_GONE, _CAME))

#: A file's import time written again: every folder above a copy of it is found again.
RETIMED = (
    "UPDATE viewer_entity_counts SET newest = '', newest_shown = ''"
    " WHERE user_id IN (SELECT id FROM users) AND kind = 'folder' AND object_id IN"
    " (SELECT an.ancestor_id FROM asset_locations l"
    " CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id WHERE l.asset_id = NEW.id)"
)

# Every folder's newest in one read of the files, `<<SCOPE>>` for one user's alone.
_EVERY = (
    "SELECT v.user_id AS viewer, an.ancestor_id AS folder, MAX(<<ORDER>>) AS best,"
    " MAX(CASE WHEN v.concealed = 0 THEN <<ORDER>> END) AS shown"
    " FROM viewer_assets v CROSS JOIN assets a ON a.id = v.asset_id"
    " CROSS JOIN asset_locations l ON l.asset_id = v.asset_id"
    " CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id<<SCOPE>>"
    " GROUP BY v.user_id, an.ancestor_id"
).replace("<<ORDER>>", _ORDER.format(file="a"))
_FILL = (
    "UPDATE viewer_entity_counts SET newest = substr(t.best, <<FROM>>),"
    " newest_shown = substr(t.shown, <<FROM>>) FROM (<<EVERY>>) t"
    " WHERE viewer_entity_counts.user_id = t.viewer AND viewer_entity_counts.kind = 'folder'"
    " AND viewer_entity_counts.object_id = t.folder"
).replace("<<FROM>>", str(_ID_FROM))


def filled(user: str | None = None) -> str:
    """Every folder's newest beside counts just made from nothing: for the user a trigger
    expression names, or for everybody."""
    scope = "" if user is None else f" WHERE v.user_id = {user}"
    return _FILL.replace("<<EVERY>>", _EVERY.replace("<<SCOPE>>", scope))


#: The kept rows that hold another file than the facts give; one still to be found is no mistake.
DIFFERENCES = (
    "SELECT 'folder newest' AS what, c.user_id || '/' || c.object_id,"  # noqa: S608
    " COALESCE(c.newest, '-') || '/' || COALESCE(c.newest_shown, '-'), c.permitted"
    " FROM viewer_entity_counts c LEFT JOIN (" + _EVERY.replace("<<SCOPE>>", "") + ") t"
    " ON t.viewer = c.user_id AND t.folder = c.object_id WHERE c.kind = 'folder'"
    f" AND ((c.newest IS NOT '' AND c.newest IS NOT substr(t.best, {_ID_FROM}))"
    f" OR (c.newest_shown IS NOT '' AND c.newest_shown IS NOT substr(t.shown, {_ID_FROM})))"
)


# --- the pages that find them -------------------------------------------------------------------

#: The most folders one page finds.
FIND_PAGE = 200

# Folders whose newest went, none with a folder directly inside still to be found: those first.
_NEXT = (
    "SELECT c.user_id, c.object_id FROM viewer_entity_counts c WHERE c.<<COLUMN>> = ''"
    " AND NOT EXISTS (SELECT 1 FROM folders k CROSS JOIN folder_ancestry ka"
    " ON ka.folder_id = k.id AND ka.ancestor_id = c.object_id"
    " CROSS JOIN viewer_entity_counts i ON i.user_id = c.user_id AND i.kind = 'folder'"
    " AND i.object_id = k.id AND i.<<COLUMN>> = '' WHERE k.parent_id = c.object_id) LIMIT ?"
)
_FOUND = (
    "UPDATE viewer_entity_counts SET <<COLUMN>> = (SELECT substr(MAX(best), <<FROM>>) FROM ("
    "SELECT MAX(<<HELD_ORDER>>) AS best FROM folders k CROSS JOIN folder_ancestry ka"
    " ON ka.folder_id = k.id AND ka.ancestor_id = :folder"
    " CROSS JOIN viewer_entity_counts i ON i.user_id = :viewer AND i.kind = 'folder'"
    " AND i.object_id = k.id CROSS JOIN assets b ON b.id = i.<<COLUMN>>"
    " WHERE k.parent_id = :folder UNION ALL SELECT MAX(<<ORDER>>) FROM asset_locations l"
    " CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = l.asset_id<<HELD>>"
    " CROSS JOIN assets a ON a.id = l.asset_id WHERE l.folder_id = :folder))"
    " WHERE user_id = :viewer AND kind = 'folder' AND object_id = :folder"
)
_NEXT_OF = {column: _of(_NEXT, column) for column in COLUMNS}
_FOUND_OF = {column: _of(_FOUND, column) for column in COLUMNS}

#: Whether any folder's newest is still to be found: a seek on each partial index.
ANY_TO_FIND = " UNION ALL ".join(
    f"SELECT 1 FROM viewer_entity_counts WHERE {column} = ''"  # noqa: S608
    for column in COLUMNS
)


async def find_page(
    connection: Connection, limit: int = FIND_PAGE, within_ms: float = math.inf
) -> int:
    """The newest of up to `limit` folders found in this write, each folder after those inside it;
    how many were. No other is begun past `within_ms`: a folder reads every file directly in it."""
    found, began = 0, time.monotonic()
    for column in COLUMNS:
        while found < limit:
            rows = list(await connection.execute_fetchall(_NEXT_OF[column], (limit - found,)))
            if not rows:
                break
            for row in rows:
                asked = {"viewer": row["user_id"], "folder": row["object_id"]}
                await connection.execute(_FOUND_OF[column], asked)
                found += 1
                if (time.monotonic() - began) * 1000 >= within_ms:
                    return found
    return found


# --- the version 40 step ------------------------------------------------------------------------

_ADD = "ALTER TABLE viewer_entity_counts ADD COLUMN {column} TEXT"
_MARK = (
    "UPDATE viewer_entity_counts SET newest = '', newest_shown = ''"
    " WHERE user_id IN (SELECT id FROM users) AND kind = 'folder' AND newest IS NULL"
)


async def add_columns(connection: Connection) -> None:
    """Each column and its index where it is missing, so a step stopped half way can run again.
    Before any step that makes counts."""
    for column in COLUMNS:
        if not await column_exists(connection, "viewer_entity_counts", column):
            # nosemgrep: sift-no-string-built-sql (module constants)
            await connection.execute(_ADD.format(column=column))
    for statement in CREATE_INDEXES:
        await connection.execute(statement)


async def mark_to_find(connection: Connection) -> None:
    """Every folder's newest left to the pages after start-up, but where a rebuild in the same
    upgrade already gave it: a write of one row per folder and user, whatever they hold."""
    began = time.monotonic()
    await connection.execute(_MARK)
    log.info("visibility.newest_to_find", ms=round((time.monotonic() - began) * 1000))
