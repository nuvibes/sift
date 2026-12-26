# SPDX-License-Identifier: AGPL-3.0-or-later
"""A merge under way: the one going is marked from its press until its last row has moved.

The walls leave a marked row out, so it is offered nowhere and no route resolves it; a merge that
names either side of one under way is refused. The mark outlives a restart, which is how a merge
cut short is found and finished.

A thing being deleted a page at a time carries the same mark with nothing kept (`NOBODY`), so it is
off every wall by the same clause; `staying` leaves out only that one, where a merge is still read.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.access import gone_from_hidden
from sift.kernel.being_deleted import staying as staying
from sift.kernel.db import Connection, Database

#: What a mark names as kept when nothing is: the thing is being deleted.
NOBODY: Final = ""

CREATE_MERGING = """
CREATE TABLE IF NOT EXISTS merging (
  kind       TEXT NOT NULL,
  losing_id  TEXT NOT NULL,
  keeping_id TEXT NOT NULL,
  name       TEXT NOT NULL,
  -- The order the set is folded in, and the rows the one going held at the press.
  place      INTEGER NOT NULL,
  rows       INTEGER NOT NULL,
  started_at INTEGER NOT NULL,
  PRIMARY KEY (kind, losing_id)
) WITHOUT ROWID
"""

_MARK = """
INSERT INTO merging (kind, losing_id, keeping_id, name, place, rows, started_at)
VALUES (?, ?, ?, ?, ?, ?, ?)
"""
_INTO = """
SELECT losing_id, name, rows FROM merging WHERE kind = ? AND keeping_id = ?
 ORDER BY place, losing_id
"""
_TOUCHING = """
SELECT 1 FROM merging
 WHERE kind = :kind
   AND (losing_id IN (SELECT value FROM json_each(:ids))
        OR keeping_id IN (SELECT value FROM json_each(:ids)))
 LIMIT 1
"""
_DONE = "DELETE FROM merging WHERE kind = ? AND losing_id = ?"
_LET_GO = "DELETE FROM merging WHERE kind = ? AND keeping_id = ? RETURNING losing_id"
_SURVIVORS = (
    "SELECT DISTINCT keeping_id FROM merging WHERE kind = ? AND keeping_id <> ''"
    " ORDER BY keeping_id"
)
_MARK_WITH = """
INSERT OR IGNORE INTO merging (kind, losing_id, keeping_id, name, place, rows, started_at)
SELECT ?, value, '', '', 0, 0, ? FROM json_each(?)
"""
#: A username's mark goes once its row has.
_USERNAMES_GONE = """
DELETE FROM merging
 WHERE kind = 'username' AND keeping_id = ''
   AND NOT EXISTS (SELECT 1 FROM usernames u WHERE u.id = losing_id)
"""
_DELETING = """
SELECT losing_id, name, rows FROM merging WHERE kind = ? AND keeping_id = ''
 ORDER BY started_at, losing_id
"""


def going(kind: str) -> str:
    """The ids of that kind being merged away, as a subquery's text. `kind` is SQL."""
    return f"SELECT mg.losing_id AS id FROM merging mg WHERE mg.kind = {kind}"  # noqa: S608


def not_going(kind: str, column: str) -> str:
    """The clause that leaves out a thing being merged away: on no wall, in no column, in no count.

    `kind` and `column`, its id, are SQL: a quoted kind, or the column holding it. Whether anything
    is being merged is asked first and once a statement, so a row costs two steps while nothing is.
    """
    return (
        "(NOT EXISTS (SELECT 1 FROM merging)"  # noqa: S608
        f" OR ({kind}, {column}) NOT IN (SELECT mg.kind, mg.losing_id FROM merging mg))"
    )


#: Said to a press that names something a merge under way is still moving.
STILL_MERGING = "One of these is still being merged. Try again once that merge is done."


@dataclass(frozen=True, slots=True)
class Going:
    """One thing being merged away: its id, the name it had, and the rows it held at the press."""

    id: str
    name: str
    rows: int


async def mark(
    connection: Connection, kind: str, going: Sequence[Going], *, keeping: str, now: int
) -> None:
    """Mark each of `going` as merging into `keeping`, in the order given."""
    # Before a page of its files moves.
    await gone_from_hidden.keep(connection, kind, *(one.id for one in going))
    await gone_from_hidden.keep_never_shown(connection, kind, *(one.id for one in going))
    for place, one in enumerate(going):
        await connection.execute(_MARK, (kind, one.id, keeping, one.name, place, one.rows, now))


async def mark_deleting(
    connection: Connection, kind: str, one: Going, *, under: Sequence[str] = (), now: int
) -> None:
    """Mark a thing as being deleted, with the usernames `under` it. It is gone to every reader from
    here, so whose Hidden held it is settled now."""
    await gone_from_hidden.keep(connection, kind, one.id)
    await gone_from_hidden.goes(connection, kind, one.id)
    await connection.execute(_MARK, (kind, one.id, NOBODY, one.name, 0, one.rows, now))
    await connection.execute(_MARK_WITH, ("username", now, json.dumps(list(under))))


async def deleting(database: Database, kind: str) -> list[Going]:
    """What of this kind is being deleted, the first asked first."""
    return [
        Going(id=str(row["losing_id"]), name=str(row["name"]), rows=int(row["rows"]))
        for row in await database.fetch_all(_DELETING, (kind,))
    ]


async def deleted(connection: Connection, kind: str, one: str) -> None:
    """The thing being deleted has gone: its mark with it, and those of the usernames that went."""
    await connection.execute(_DONE, (kind, one))
    await connection.execute(_USERNAMES_GONE)


async def into(database: Database, kind: str, keeping: str) -> list[Going]:
    """What is still being merged into `keeping`, in fold order."""
    rows = await database.fetch_all(_INTO, (kind, keeping))
    return [
        Going(id=str(row["losing_id"]), name=str(row["name"]), rows=int(row["rows"]))
        for row in rows
    ]


async def touching(database: Database, kind: str, ids: Sequence[str]) -> bool:
    """Whether any of these is going or surviving in a merge under way."""
    bound = {"kind": kind, "ids": json.dumps(list(ids))}
    return await database.fetch_one(_TOUCHING, bound) is not None


async def done(connection: Connection, kind: str, losing: str) -> None:
    """The one going has gone: its mark with it, in the write that removed it."""
    await connection.execute(_DONE, (kind, losing))


async def let_go(connection: Connection, kind: str, keeping: str) -> None:
    """The survivor is gone: every mark into it comes off, and the ones going stay as they are."""
    staying = await connection.execute_fetchall(_LET_GO, (kind, keeping))
    await gone_from_hidden.forget(connection, kind, *(str(row["losing_id"]) for row in staying))


async def survivors(database: Database, kind: str) -> list[str]:
    """The survivor of every merge of this kind under way."""
    rows = await database.fetch_all(_SURVIVORS, (kind,))
    return [str(row["keeping_id"]) for row in rows]


async def start(connection: Connection) -> None:
    """Catalog step 100: the table of merges under way."""
    await connection.execute(CREATE_MERGING)
