# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which of the tables a write settles by a connection holds: one read of the schema, kept."""

from __future__ import annotations

import json
import weakref

from sift.kernel.db import Connection

#: The tables the work before a commit asks after. A database being made, or not yet at the step
#: that adds one, lacks it; another kind of database never has any.
SETTLED_BY = (
    "workbench_totals_owed",
    "workbench_held_owed",
    "workbench_seen_owed",
    "default_cover_owed",
    "visibility_owed",
    "visibility_owing",
    "visibility_undecided",
    "visibility_move",
    "viewer_arrivals",
)
_PRESENT = (
    "SELECT name FROM sqlite_master WHERE type = 'table'"
    " AND name IN (SELECT value FROM json_each(?))"
)
_NAMED = json.dumps(SETTLED_BY)

_HELD: weakref.WeakKeyDictionary[Connection, frozenset[str]] = weakref.WeakKeyDictionary()


async def holds(connection: Connection, table: str) -> bool:
    """Whether the connection holds `table`, one of `SETTLED_BY`. One found is remembered with the
    rest; one missing is asked for again, since a step may add it."""
    if table in _HELD.get(connection, ()):
        return True
    rows = await connection.execute_fetchall(_PRESENT, (_NAMED,))
    held = frozenset(str(row[0]) for row in rows)
    _HELD[connection] = held
    return table in held


def forget(connection: Connection) -> None:
    """A table held went: the next question reads the schema again."""
    _HELD.pop(connection, None)
