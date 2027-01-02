# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import weakref

from sift.kernel.db import Connection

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
    "SELECT n.value FROM json_each(?) n"
    " WHERE EXISTS (SELECT 1 FROM pragma_table_info(n.value, 'main'))"
)
_NAMED = json.dumps(SETTLED_BY)

_HELD: weakref.WeakKeyDictionary[Connection, frozenset[str]] = weakref.WeakKeyDictionary()


async def holds(connection: Connection, table: str) -> bool:
    if table in _HELD.get(connection, ()):
        return True
    rows = await connection.execute_fetchall(_PRESENT, (_NAMED,))
    held = frozenset(str(row[0]) for row in rows)
    _HELD[connection] = held
    return table in held


def forget(connection: Connection) -> None:
    _HELD.pop(connection, None)
