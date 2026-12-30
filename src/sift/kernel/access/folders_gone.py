# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder's row goes while its files stay on record: what kept them out of sight follows them.

A copy with no folder row is judged by its library folder alone, so a hide or a restrict that
reached a file through a folder would end with the folder's row. Before the row goes, each file
under it is hidden for every User whose Hidden held it through a folder, and kept from every guest
a folder kept it from, by rows of its own. A share through the folder is not carried: it ends.

The files are given theirs a page a write. The rows go only after the last page, so a stop between
two pages loses nothing: the folder still holds its files, and the removal starts again."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence

from sift.kernel.access import groups, held_paths
from sift.kernel.access import held_follows as held_follows  # registers its triggers
from sift.kernel.db import Connection, Database, register_schema_invariant
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

# Whether anything is held through a folder or a library folder at all: most libraries hold nothing.
_ANY_HELD = """
SELECT 1 WHERE EXISTS (SELECT 1 FROM folder_user_state WHERE hidden = 1)
   OR EXISTS (SELECT 1 FROM root_user_state WHERE hidden = 1)
   OR EXISTS (SELECT 1 FROM acl_grants WHERE object_type IN ('folder', 'root')
                                         AND effect = 'restrict')
"""

# Every file with a copy in one of the folders going, or in the library folder going.
_FILES = """
SELECT l.asset_id AS id FROM json_each(:folders) going
  CROSS JOIN asset_locations l ON l.folder_id = going.value
UNION
SELECT asset_id FROM asset_locations WHERE root_id = :root
 ORDER BY 1
"""

# A page of those files, each copy in one of the folders going, and every folder above that copy.
_ABOVE = """
  FROM json_each(:files) f
  CROSS JOIN asset_locations l ON l.asset_id = f.value
  CROSS JOIN json_each(:folders) going ON going.value = l.folder_id
  CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id"""
# The same page's copies in the library folder going.
_IN_ROOT = """
  FROM json_each(:files) f
  CROSS JOIN asset_locations l ON l.asset_id = f.value AND l.root_id = :root"""

_HIDDEN = """
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
SELECT DISTINCT l.asset_id, h.user_id, 1, :now, :now{{FROM}}
 WHERE true
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = 1, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
 WHERE asset_user_state.hidden = 0
"""
_HIDE = _HIDDEN.replace(
    "{{FROM}}",
    _ABOVE + "\n  CROSS JOIN folder_user_state h ON h.folder_id = an.ancestor_id AND h.hidden = 1",
)
_HIDE_OF_ROOT = _HIDDEN.replace(
    "{{FROM}}",
    _IN_ROOT + "\n  CROSS JOIN root_user_state h ON h.root_id = l.root_id AND h.hidden = 1",
)

_RESTRICTED = (
    "SELECT DISTINCT l.asset_id AS asset_id, g.subject_user_id AS user_id,"
    " g.object_id AS through{{FROM}}"
)
_HIDDEN_FROM = (
    "SELECT DISTINCT l.asset_id AS asset_id, h.user_id AS user_id, {{THROUGH}} AS through{{FROM}}"
)
_KEPT_FROM = _RESTRICTED.replace(
    "{{FROM}}",
    _ABOVE + "\n  CROSS JOIN acl_grants g ON g.object_type = 'folder'"
    " AND g.object_id = an.ancestor_id AND g.effect = 'restrict'",
)
_KEPT_FROM_ROOT = _RESTRICTED.replace(
    "{{FROM}}",
    _IN_ROOT + "\n  CROSS JOIN acl_grants g ON g.object_type = 'root'"
    " AND g.object_id = l.root_id AND g.effect = 'restrict'",
)


# What a page newly gives its files, written down first (`held_follows.MARK`).
def _marks(hidden_from: str, kept_from: str) -> tuple[str, str]:
    now = ":now"
    return (
        splice(
            held_follows.MARK,
            AS="hidden",
            NOW=now,
            HELD=hidden_from,
            ALREADY=held_follows.ALREADY["hidden"],
        ),
        splice(
            held_follows.MARK,
            AS="restricted",
            NOW=now,
            HELD=kept_from,
            ALREADY=held_follows.ALREADY["restricted"],
        ),
    )


_MARKS = {
    _HIDE: _marks(
        _HIDDEN_FROM.replace("{{THROUGH}}", "h.folder_id").replace(
            "{{FROM}}",
            _ABOVE
            + "\n  CROSS JOIN folder_user_state h ON h.folder_id = an.ancestor_id AND h.hidden = 1",
        ),
        _KEPT_FROM,
    ),
    _HIDE_OF_ROOT: _marks(
        _HIDDEN_FROM.replace("{{THROUGH}}", "h.root_id").replace(
            "{{FROM}}",
            _IN_ROOT + "\n  CROSS JOIN root_user_state h ON h.root_id = l.root_id AND h.hidden = 1",
        ),
        _KEPT_FROM_ROOT,
    ),
}

_KEEP_FROM = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'item', ?, ?, 'restrict', ?)
ON CONFLICT(object_type, object_id, subject_user_id, effect) DO NOTHING
"""

# A grant naming a folder or a library folder with no row: left by a removal that stopped after
# its row went. Nothing reads one, and none is kept.
_OF_NO_PLACE = """
 WHERE (object_type = 'folder' AND NOT EXISTS (SELECT 1 FROM folders f WHERE f.id = object_id))
    OR (object_type = 'root' AND NOT EXISTS (SELECT 1 FROM library_roots r WHERE r.id = object_id))
"""
_FORGET_OF_NO_PLACE = (
    "DELETE FROM acl_group_grants" + _OF_NO_PLACE,  # noqa: S608 (module constants)
    "DELETE FROM acl_grants" + _OF_NO_PLACE,  # noqa: S608 (module constants)
)


async def _keep_page(connection: Connection, asked: dict[str, object], *, root: bool) -> int:
    """One page of files given what held them; how many rows that wrote."""
    reads = [(_HIDE, _KEPT_FROM)] + ([(_HIDE_OF_ROOT, _KEPT_FROM_ROOT)] if root else [])
    wrote = 0
    kept: list[tuple[str, str]] = []
    for hide, kept_from in reads:
        for mark in _MARKS[hide]:
            # nosemgrep: sift-no-string-built-sql (module constants)
            await connection.execute(mark, asked)
        # nosemgrep: sift-no-string-built-sql (module constants)
        wrote += (await connection.execute(hide, asked)).rowcount
        # nosemgrep: sift-no-string-built-sql (module constants)
        rows = await connection.execute_fetchall(kept_from, asked)
        kept += [(str(row["asset_id"]), str(row["user_id"])) for row in rows]
    now = asked["now"]
    await connection.executemany(_KEEP_FROM, [(new_id(), file, guest, now) for file, guest in kept])
    return wrote + len(kept)


async def keep_held(
    database: Database, folder_ids: Sequence[str], *, root_id: str | None = None
) -> None:
    """Called before the rows of these folders go, and before their grants are forgotten; with
    `root_id`, before that library folder goes with them."""
    if await database.fetch_one(_ANY_HELD) is None:
        return
    asked: dict[str, object] = {"folders": json.dumps(list(folder_ids)), "root": root_id}
    # What the folders hold themselves is kept by their paths, for a folder made there again.
    async with database.write() as connection:
        await held_paths.keep(connection, str(asked["folders"]), root_id)
    files = [str(row["id"]) for row in await database.fetch_all(_FILES, asked)]
    asked["now"] = int(time.time())
    pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
    done = wrote = 0
    while done < len(files):
        page = files[done : done + pacer.size]
        asked["files"] = json.dumps(page)
        async with database.write() as connection:
            began = time.monotonic()
            wrote += await _keep_page(connection, asked, root=root_id is not None)
        pacer.held((time.monotonic() - began) * 1000)
        done += len(page)
    if wrote:
        log.info("access.folders_gone_kept", folders=len(folder_ids), files=len(files), rows=wrote)


async def forget_grants_of_no_place(connection: Connection) -> None:
    """On every start: the grants a removal left naming a place that is gone."""
    for table in ("acl_grants", "acl_group_grants", "folders", "library_roots"):
        if not await table_exists(connection, table):
            return
    for statement in _FORGET_OF_NO_PLACE:
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(statement)


register_schema_invariant("folders_gone", forget_grants_of_no_place, after=[groups.COMPONENT])
