# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import weakref
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from sift.kernel.access import tables_held
from sift.kernel.access.viewer import LOGICAL_TYPES
from sift.kernel.db import Connection, after_commit

if TYPE_CHECKING:
    from sift.kernel.db import Database

KINDS: Final = tuple(sorted(one.value for one in LOGICAL_TYPES))

CREATE = """
CREATE TABLE IF NOT EXISTS viewer_arrivals (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind      TEXT NOT NULL,
  object_id TEXT NOT NULL,
  net       INTEGER NOT NULL DEFAULT 0,
  -- Whether the pass that tells it was asked for since this row last crossed.
  asked     INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, kind, object_id)
) WITHOUT ROWID
"""
CREATE_UNASKED = (
    "CREATE INDEX IF NOT EXISTS ix_viewer_arrivals_unasked ON viewer_arrivals(user_id)"
    " WHERE asked = 0"
)
CREATE_GRANTING = """
CREATE TABLE IF NOT EXISTS visibility_granting (
  user_id TEXT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
) WITHOUT ROWID
"""
TABLES: Final = (CREATE, CREATE_UNASKED, CREATE_GRANTING)

_GRANTING = (
    "INSERT INTO visibility_granting (user_id) SELECT u.id FROM users u WHERE u.id = <<USER>>"
    " AND NOT EXISTS (SELECT 1 FROM visibility_granting WHERE user_id = <<USER>>)"
)


def granting(user: str) -> str:
    return _GRANTING.replace("<<USER>>", user)


_CROSSED = (
    "INSERT INTO viewer_arrivals (user_id, kind, object_id, net)"
    " SELECT <<ROW>>.user_id, <<ROW>>.kind, <<ROW>>.object_id, <<BY>> WHERE 1 = 1"
    " ON CONFLICT (user_id, kind, object_id) DO UPDATE SET net = net + excluded.net, asked = 0"
)
_WHEN = (
    "<<ROW>>.kind IN (<<KINDS>>) AND <<CROSSES>>"
    " AND EXISTS (SELECT 1 FROM users u WHERE u.id = <<ROW>>.user_id AND u.role = 'guest')"
    " AND NOT EXISTS (SELECT 1 FROM visibility_granting g WHERE g.user_id = <<ROW>>.user_id)"
)


def triggers() -> list[tuple[str, str, str]]:
    from sift.kernel.access import visibility as v

    kinds = ", ".join("'" + kind + "'" for kind in KINDS)
    made = []
    for name, event, row, crosses, by in (
        ("insert", "INSERT", "NEW", "NEW.permitted > 0", "1"),
        ("delete", "DELETE", "OLD", "OLD.permitted > 0", "-1"),
        ("up", "UPDATE OF permitted", "NEW", "OLD.permitted <= 0 AND NEW.permitted > 0", "1"),
        ("down", "UPDATE OF permitted", "NEW", "OLD.permitted > 0 AND NEW.permitted <= 0", "-1"),
    ):
        when = _WHEN.replace("<<KINDS>>", kinds).replace("<<CROSSES>>", crosses)
        body = [_CROSSED.replace("<<BY>>", by).replace("<<ROW>>", row)]
        full = "vis_arrivals_" + name
        made.append(
            (
                full,
                "viewer_entity_counts",
                v._trigger(
                    full, event, "viewer_entity_counts", body, when=when.replace("<<ROW>>", row)
                ),
            )
        )
    for name, event, row in (
        ("insert", "INSERT", "NEW"),
        ("delete", "DELETE", "OLD"),
        ("update", "UPDATE", "NEW"),
        ("update_was", "UPDATE", "OLD"),
    ):
        full = "vis_granting_" + name
        body = [granting(row + ".subject_user_id")]
        made.append(
            (full, "acl_grants", v._trigger(full, event, "acl_grants", body, timing="BEFORE"))
        )
    return made


_ANY = (
    "SELECT (SELECT 1 FROM visibility_granting LIMIT 1),"
    " (SELECT 1 FROM viewer_arrivals WHERE asked = 0 LIMIT 1)"
)
ANY_WAITING = (
    "SELECT 1 FROM visibility_granting UNION ALL SELECT 1 FROM viewer_arrivals WHERE asked = 0"
)
_DECIDED = "DELETE FROM visibility_granting"
_ASKED = "UPDATE viewer_arrivals SET asked = 1 WHERE asked = 0"
_ASK_AGAIN = "UPDATE viewer_arrivals SET asked = 0 WHERE asked = 1"

_WAITING: weakref.WeakKeyDictionary[Database, Callable[[], None]] = weakref.WeakKeyDictionary()


def when_waiting(database: Database, told: Callable[[], None]) -> None:
    _WAITING[database] = told


async def settled(connection: Connection) -> None:
    from sift.kernel.access import visibility_refill

    if not await tables_held.holds(connection, "viewer_arrivals"):
        return
    rows = list(await connection.execute_fetchall(_ANY))
    granting_now, waiting = rows[0][0], rows[0][1]
    if granting_now and not await connection.execute_fetchall(visibility_refill.ANY_PAGE):
        await connection.execute(_DECIDED)
    database = visibility_refill.database_of(connection) if waiting else None
    told = None if database is None else _WAITING.get(database)
    if told is not None:
        await connection.execute(_ASKED)
        after_commit(told)


async def ask_again(connection: Connection) -> None:
    if await tables_held.holds(connection, "viewer_arrivals"):
        await connection.execute(_ASK_AGAIN)


_ARRIVED = (
    "SELECT a.user_id, a.kind, a.object_id FROM viewer_arrivals a"
    " JOIN users u ON u.id = a.user_id AND u.role = 'guest'"
    " JOIN viewer_entity_counts c ON c.user_id = a.user_id AND c.kind = a.kind"
    " AND c.object_id = a.object_id AND c.permitted > 0"
    " WHERE a.net > 0 ORDER BY a.user_id, a.kind, a.object_id"
)
_TAKEN = "DELETE FROM viewer_arrivals"


async def take(connection: Connection) -> list[tuple[str, str, str]] | None:
    from sift.kernel.access import visibility_refill

    if await connection.execute_fetchall(visibility_refill.ANY_PAGE):
        return None
    rows = list(await connection.execute_fetchall(_ARRIVED))
    await connection.execute(_TAKEN)
    return [(str(row[0]), str(row[1]), str(row[2])) for row in rows]
