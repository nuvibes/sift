# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap's Undo under way: its mark, and what it made that the Undo is still to let go.

Written at the press, before anything goes, and struck off a page at a time in the write that
lets each page go, so what has not been let go is on the plan at every instant and a stop, a
restart or a crash takes up from it. The files need no list: the swap's own lines on the ledger
name them, and one already removed is no longer in its folder. The mark counts what has gone so
far and goes, with the plan, in the write that says the swap undone.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.db import Connection, Database

#: The order things are let go in: the usernames first, then the people they named, then the
#: Sites the usernames were on.
KINDS = ("username", "person", "site")

CREATE_UNDOING = """
CREATE TABLE IF NOT EXISTS swap_undoing (
  session_id TEXT PRIMARY KEY REFERENCES swap_sessions(id) ON DELETE CASCADE,
  actor_id   TEXT NOT NULL,
  started_at INTEGER NOT NULL,
  files      INTEGER NOT NULL DEFAULT 0,
  in_use     INTEGER NOT NULL DEFAULT 0,
  changed    INTEGER NOT NULL DEFAULT 0,
  people     INTEGER NOT NULL DEFAULT 0,
  sites      INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID
"""
CREATE_UNDO_MADE = """
CREATE TABLE IF NOT EXISTS swap_undo_made (
  session_id TEXT NOT NULL REFERENCES swap_undoing(session_id) ON DELETE CASCADE,
  place      INTEGER NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN ('username', 'person', 'site')),
  row_id     TEXT NOT NULL,
  PRIMARY KEY (session_id, place, row_id)
) WITHOUT ROWID
"""

_MARK = (
    "INSERT INTO swap_undoing (session_id, actor_id, started_at) VALUES (?, ?, ?)"
    " ON CONFLICT(session_id) DO NOTHING"
)
_PLAN = (
    "INSERT OR IGNORE INTO swap_undo_made (session_id, place, kind, row_id)"
    " SELECT ?, ?, ?, value FROM json_each(?)"
)
_MARK_OF = (
    "SELECT actor_id, started_at, files, in_use, changed, people, sites"
    " FROM swap_undoing WHERE session_id = ?"
)
_PLANNED = "SELECT kind, row_id FROM swap_undo_made WHERE session_id = ? ORDER BY place, row_id"
_STRIKE = (
    "DELETE FROM swap_undo_made WHERE session_id = ? AND place = ?"
    " AND row_id IN (SELECT value FROM json_each(?))"
)
_LET_GO = "UPDATE swap_undoing SET people = people + ?, sites = sites + ? WHERE session_id = ?"
_FILES = (
    "UPDATE swap_undoing SET files = files + ?, in_use = coalesce(?, in_use),"
    " changed = coalesce(?, changed) WHERE session_id = ?"
)
_UNDER_WAY = "SELECT session_id FROM swap_undoing ORDER BY started_at, session_id"
_FINISH = "DELETE FROM swap_undoing WHERE session_id = ?"


@dataclass(frozen=True, slots=True)
class Mark:
    """An Undo under way: who pressed it, when, and what has gone so far."""

    actor_id: str
    started_at: int
    files: int = 0
    in_use: int = 0
    changed: int = 0
    people: int = 0
    sites: int = 0


async def begin_on(
    connection: Connection,
    session_id: str,
    *,
    actor_id: str,
    now: int,
    made: Mapping[str, Sequence[str]],
) -> bool:
    """Mark the Undo and write down what it is to let go; False where one is under way."""
    cursor = await connection.execute(_MARK, (session_id, actor_id, now))
    if not cursor.rowcount:
        return False
    for place, kind in enumerate(KINDS):
        await connection.execute(_PLAN, (session_id, place, kind, json.dumps(list(made[kind]))))
    return True


async def mark_of(database: Database, session_id: str) -> Mark | None:
    row = await database.fetch_one(_MARK_OF, (session_id,))
    if row is None:
        return None
    return Mark(
        actor_id=str(row["actor_id"]),
        started_at=int(row["started_at"]),
        files=int(row["files"]),
        in_use=int(row["in_use"]),
        changed=int(row["changed"]),
        people=int(row["people"]),
        sites=int(row["sites"]),
    )


async def planned(database: Database, session_id: str) -> dict[str, tuple[str, ...]]:
    """What the Undo has still to let go, by kind, in the order it goes."""
    out: dict[str, list[str]] = {kind: [] for kind in KINDS}
    for row in await database.fetch_all(_PLANNED, (session_id,)):
        out[str(row["kind"])].append(str(row["row_id"]))
    return {kind: tuple(ids) for kind, ids in out.items()}


async def struck_on(
    connection: Connection,
    session_id: str,
    page: Sequence[tuple[str, str]],
    went: Mapping[str, int],
) -> None:
    """A page let go: its rows off the plan, what went counted on the mark, in its own write."""
    for place, kind in enumerate(KINDS):
        ids = [row_id for one, row_id in page if one == kind]
        if ids:
            await connection.execute(_STRIKE, (session_id, place, json.dumps(ids)))
    await connection.execute(_LET_GO, (went["person"], went["site"], session_id))


async def count_files_on(
    connection: Connection,
    session_id: str,
    files: int,
    *,
    in_use: int | None = None,
    changed: int | None = None,
) -> None:
    """Files removed since the last count; with `in_use` and `changed`, what the file pass left."""
    await connection.execute(_FILES, (files, in_use, changed, session_id))


async def under_way(database: Database) -> list[str]:
    """Every swap whose Undo is under way."""
    return [str(row["session_id"]) for row in await database.fetch_all(_UNDER_WAY, ())]


async def finish_on(connection: Connection, session_id: str) -> None:
    """The Undo is over: its mark goes, and its plan with it."""
    await connection.execute(_FINISH, (session_id,))
