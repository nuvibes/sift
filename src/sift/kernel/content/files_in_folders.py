# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file linked to the folder its path names: the triggers put back at a start, and the paced
relink of what they missed."""

from __future__ import annotations

import asyncio
import json
import time
import weakref

from sift.kernel.changes import announce_arrival
from sift.kernel.content.schema import (
    FOLDER_OF_LOCATION,
    FOLDER_TRIGGER_STATEMENTS,
    FOLDER_TRIGGERS,
)
from sift.kernel.db import Connection, Database, after_boot, register_schema_invariant
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

_TRIGGERS_PRESENT = """
SELECT json_group_array(name) FROM sqlite_master
 WHERE type = 'trigger' AND name IN (SELECT value FROM json_each(?))
"""

#: Locations outside the folder row their path names: zero whenever the triggers hold.
_FOLDERLESS = splice(
    "SELECT COUNT(*) FROM asset_locations WHERE folder_id IS NULL AND {{FOLDER}} IS NOT NULL",
    FOLDER=FOLDER_OF_LOCATION,
)

# Keyset by rowid over `ix_loc_folder`, so each page reads only folderless rows.
_FOLDERLESS_PAGE = """
SELECT rowid FROM asset_locations
 WHERE folder_id IS NULL AND rowid > ?
 ORDER BY rowid
 LIMIT ?
"""

# The same under one folder just made: its files, found by path, whatever their status.
_FOLDERLESS_UNDER_PAGE = """
SELECT rowid FROM asset_locations
 WHERE root_id = ? AND folder_id IS NULL AND rel_path > ? AND rel_path < ? AND rowid > ?
 ORDER BY rowid
 LIMIT ?
"""

_RELINK = splice(
    "UPDATE asset_locations SET folder_id = {{FOLDER}}"
    " WHERE rowid IN (SELECT value FROM json_each(?)) AND {{FOLDER}} IS NOT NULL RETURNING rowid",
    FOLDER=FOLDER_OF_LOCATION,
)

RELINK_FIRST_PAGE = 50
RELINK_MOST = 2000


async def folderless(connection: Connection) -> int:
    """How many locations sit outside the folder row their path names. The self-check: zero."""
    rows = list(await connection.execute_fetchall(_FOLDERLESS))
    return int(rows[0][0])


async def keep_files_in_their_folders(connection: Connection) -> None:
    """On every boot: a rebuild of a table drops its triggers, so any missing is put back."""
    rows = list(
        await connection.execute_fetchall(_TRIGGERS_PRESENT, (json.dumps(FOLDER_TRIGGERS),))
    )
    there = set(json.loads(str(rows[0][0]) if rows else "[]"))
    if there >= set(FOLDER_TRIGGERS):
        return
    log.error("library.folder_triggers_restored", missing=sorted(set(FOLDER_TRIGGERS) - there))
    for statement in FOLDER_TRIGGER_STATEMENTS:
        await connection.execute(statement)


#: Where folderless files are looked for: one folder's path in a root, or None for the library.
Scope = tuple[str, str] | None

_OWED: weakref.WeakKeyDictionary[Database, list[Scope]] = weakref.WeakKeyDictionary()
_RUNNING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()


async def relink_page(
    connection: Connection, after: int, size: int, scope: Scope = None
) -> tuple[int, int] | None:
    """One page of folderless locations given their folder: `(last rowid read, rows linked)`, or
    None once none are left past `after`."""
    if scope is None:
        rows = list(await connection.execute_fetchall(_FOLDERLESS_PAGE, (after, size)))
    else:
        root_id, rel_path = scope
        rows = list(
            await connection.execute_fetchall(
                _FOLDERLESS_UNDER_PAGE, (root_id, rel_path + "/", rel_path + "0", after, size)
            )
        )
    if not rows:
        return None
    ids = [int(row[0]) for row in rows]
    linked = list(await connection.execute_fetchall(_RELINK, (json.dumps(ids),)))
    return ids[-1], len(linked)


def relink_soon(database: Database, scope: Scope) -> None:
    """Owe a relink of `scope`, and start the paced pages unless they are running already."""
    _OWED.setdefault(database, []).append(scope)
    running = _RUNNING.get(database)
    if running is None or running.done():
        _RUNNING[database] = asyncio.get_running_loop().create_task(
            _relink_owed(database), name="library.relink"
        )


async def relink_settled(database: Database) -> None:
    """Wait for the pages owed so far to finish: for a caller that must read the result."""
    while (running := _RUNNING.get(database)) is not None and not running.done():
        await running


async def relink_in_background(database: Database) -> None:
    """After start-up: every location left outside the folder its path names is linked to it.
    What the triggers hold from now on, this mends in what came before."""
    relink_soon(database, None)
    await relink_settled(database)


async def _relink_owed(database: Database) -> None:
    """Each owed scope a paced page per write, announced, until none is owed."""
    linked = 0
    pacer = PagePacer(RELINK_FIRST_PAGE, most=RELINK_MOST)
    try:
        while owed := _OWED.get(database):
            scope, after = owed.pop(0), 0
            while True:
                async with database.write() as connection:
                    began = time.monotonic()
                    page = await relink_page(connection, after, pacer.size, scope)
                    if page is not None and page[1]:
                        # A folder's wall gains these files, as when a file arrives.
                        await announce_arrival(connection)
                if page is None:
                    break
                after, linked = page[0], linked + page[1]
                pacer.held((time.monotonic() - began) * 1000)
                await asyncio.sleep(pacer.pause)
    except Exception:
        # The next start goes over them again.
        _OWED.pop(database, None)
        log.exception("library.relink_stopped")
        return
    if linked:
        log.info("library.files_relinked", locations=linked)


register_schema_invariant("library_files_in_their_folders", keep_files_in_their_folders)
after_boot(relink_in_background)
