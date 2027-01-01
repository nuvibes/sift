# SPDX-License-Identifier: AGPL-3.0-or-later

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

_FOLDERLESS = splice(
    "SELECT COUNT(*) FROM asset_locations WHERE folder_id IS NULL AND {{FOLDER}} IS NOT NULL",
    FOLDER=FOLDER_OF_LOCATION,
)

_FOLDERLESS_PAGE = """
SELECT rowid FROM asset_locations
 WHERE folder_id IS NULL AND rowid > ?
 ORDER BY rowid
 LIMIT ?
"""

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
    rows = list(await connection.execute_fetchall(_FOLDERLESS))
    return int(rows[0][0])


async def keep_files_in_their_folders(connection: Connection) -> None:
    # quirk: SQLite drops a table's triggers with the table, so a rebuild of a table loses them
    rows = list(
        await connection.execute_fetchall(_TRIGGERS_PRESENT, (json.dumps(FOLDER_TRIGGERS),))
    )
    there = set(json.loads(str(rows[0][0]) if rows else "[]"))
    if there >= set(FOLDER_TRIGGERS):
        return
    log.error("library.folder_triggers_restored", missing=sorted(set(FOLDER_TRIGGERS) - there))
    for statement in FOLDER_TRIGGER_STATEMENTS:
        await connection.execute(statement)


Scope = tuple[str, str] | None

_OWED: weakref.WeakKeyDictionary[Database, list[Scope]] = weakref.WeakKeyDictionary()
_RUNNING: weakref.WeakKeyDictionary[Database, asyncio.Task[None]] = weakref.WeakKeyDictionary()


async def relink_page(
    connection: Connection, after: int, size: int, scope: Scope = None
) -> tuple[int, int] | None:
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
    _OWED.setdefault(database, []).append(scope)
    running = _RUNNING.get(database)
    if running is None or running.done():
        _RUNNING[database] = asyncio.get_running_loop().create_task(
            _relink_owed(database), name="library.relink"
        )


async def relink_settled(database: Database) -> None:
    while (running := _RUNNING.get(database)) is not None and not running.done():
        await running


async def relink_in_background(database: Database) -> None:
    relink_soon(database, None)
    await relink_settled(database)


async def _relink_owed(database: Database) -> None:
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
                        announce_arrival()
                if page is None:
                    break
                after, linked = page[0], linked + page[1]
                pacer.held((time.monotonic() - began) * 1000)
                await asyncio.sleep(pacer.pause)
    except Exception:
        _OWED.pop(database, None)
        log.exception("library.relink_stopped")
        return
    if linked:
        log.info("library.files_relinked", locations=linked)


register_schema_invariant("library_files_in_their_folders", keep_files_in_their_folders)
after_boot(relink_in_background)
