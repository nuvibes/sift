# SPDX-License-Identifier: AGPL-3.0-or-later
"""What newly reached a guest through a share above it: a person, tag, collection, photo set,
Site or song whose first file they may see came by a file, a name or a move, not by a share press.

A kept count crossing nought is the moment (`viewer_entity_counts`); a row here is how far a
thing has crossed for one guest since the rows were last taken, up less down, so a count taken and
given back in one fold says nothing. A guest whose share, restrict or role is being decided is
named in `visibility_granting` and crosses nothing here until every page that left is done: a
share says itself.

`visibility` calls in here while it loads, so its names are imported where they are used.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from sift.kernel.access import tables_held
from sift.kernel.access.viewer import LOGICAL_TYPES
from sift.kernel.db import Connection, after_commit

if TYPE_CHECKING:
    from sift.kernel.db import Database

#: The kinds that can arrive: exactly the things a share names that are not a place on disk.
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
# Partial: a write asks only whether a row is new since the pass was last asked for.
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

#: Names `<<USER>>` as being decided: before any trigger a grant fires, and the first statement of
#: the ones a role fires. Not a User going, whose grants go with them.
_GRANTING = (
    "INSERT INTO visibility_granting (user_id) SELECT u.id FROM users u WHERE u.id = <<USER>>"
    " AND NOT EXISTS (SELECT 1 FROM visibility_granting WHERE user_id = <<USER>>)"
)


def granting(user: str) -> str:
    """The statement naming `user`, a column of a trigger's row, as being decided."""
    return _GRANTING.replace("<<USER>>", user)


_CROSSED = (
    "INSERT INTO viewer_arrivals (user_id, kind, object_id, net)"
    " SELECT <<ROW>>.user_id, <<ROW>>.kind, <<ROW>>.object_id, <<BY>> WHERE 1 = 1"
    " ON CONFLICT (user_id, kind, object_id) DO UPDATE SET net = net + excluded.net, asked = 0"
)
# A guest, and not one being decided: the cheap tests first, since every count that moves asks.
_WHEN = (
    "<<ROW>>.kind IN (<<KINDS>>) AND <<CROSSES>>"
    " AND EXISTS (SELECT 1 FROM users u WHERE u.id = <<ROW>>.user_id AND u.role = 'guest')"
    " AND NOT EXISTS (SELECT 1 FROM visibility_granting g WHERE g.user_id = <<ROW>>.user_id)"
)


def triggers() -> list[tuple[str, str, str]]:
    """The triggers on the kept counts, one per event and direction, and the ones naming a guest
    before a grant's own triggers run, as (name, table, DDL)."""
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


# --- as a write ends -----------------------------------------------------------------------------

_ANY = (
    "SELECT (SELECT 1 FROM visibility_granting LIMIT 1),"
    " (SELECT 1 FROM viewer_arrivals WHERE asked = 0 LIMIT 1)"
)
_DECIDED = "DELETE FROM visibility_granting"
_ASKED = "UPDATE viewer_arrivals SET asked = 1 WHERE asked = 0"
_ASK_AGAIN = "UPDATE viewer_arrivals SET asked = 0 WHERE asked = 1"

#: Who is told, once a write to a library that left arrivals has committed: bound where the
#: feature is wired.
_WAITING: weakref.WeakKeyDictionary[Database, Callable[[], None]] = weakref.WeakKeyDictionary()


def when_waiting(database: Database, told: Callable[[], None]) -> None:
    """Call `told` after every write to `database` that brings an arrival."""
    _WAITING[database] = told


async def settled(connection: Connection) -> None:
    """After a write's counts have moved: nobody is being decided once no page is left, and whoever
    folds arrivals is told of the ones this write brought. One read where there is neither."""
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
        # Once for what this write brought: asked by every write, the pass would be put off for
        # as long as the library wrote anything.
        await connection.execute(_ASKED)
        after_commit(told)


async def ask_again(connection: Connection) -> None:
    """At a start: what still waits is asked for by the next write, as the asking may have been
    lost with the stop."""
    if await tables_held.holds(connection, "viewer_arrivals"):
        await connection.execute(_ASK_AGAIN)


# --- taking them ---------------------------------------------------------------------------------

#: What arrived and is still theirs, for the guests nobody is deciding. A thing counted again by a
#: page still to come has not finished crossing, so nothing is taken while a page is left.
_ARRIVED = (
    "SELECT a.user_id, a.kind, a.object_id FROM viewer_arrivals a"
    " JOIN users u ON u.id = a.user_id AND u.role = 'guest'"
    " JOIN viewer_entity_counts c ON c.user_id = a.user_id AND c.kind = a.kind"
    " AND c.object_id = a.object_id AND c.permitted > 0"
    " WHERE a.net > 0 ORDER BY a.user_id, a.kind, a.object_id"
)
_TAKEN = "DELETE FROM viewer_arrivals"


async def take(connection: Connection) -> list[tuple[str, str, str]] | None:
    """Every (guest, kind, thing) that arrived, and the rows let go; None while a page is left,
    with every row kept."""
    from sift.kernel.access import visibility_refill

    if await connection.execute_fetchall(visibility_refill.ANY_PAGE):
        return None
    rows = list(await connection.execute_fetchall(_ARRIVED))
    await connection.execute(_TAKEN)
    return [(str(row[0]), str(row[1]), str(row[2])) for row in rows]
