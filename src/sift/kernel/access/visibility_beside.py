# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import weakref

from sift.kernel.access import tables_held
from sift.kernel.access.visibility_deferred import DEFER_FROM, FILES_DONE
from sift.kernel.db import Connection
from sift.kernel.migrations import column_exists
from sift.kernel.sql_splice import splice

_UNDER_WAY = splice("object_type <> 'global' AND after <> '{{DONE}}'", DONE=FILES_DONE)
_MOVED_ELSEWHERE = splice(
    "SELECT 1 FROM visibility_move m CROSS JOIN visibility_filing f"
    " ON f.object_type = CASE m.kind WHEN 'folder' THEN 'folder' WHEN 'site' THEN 'site'"
    " WHEN 'username' THEN 'site' END"
    " WHERE f.after <> '{{DONE}}' AND f.object_id IS NOT CASE m.kind"
    " WHEN 'username' THEN (SELECT site_id FROM usernames WHERE id = m.object_id)"
    " ELSE m.object_id END",
    DONE=FILES_DONE,
)
_MAY_HAVE_LEFT = (
    "SELECT DISTINCT o.asset_id FROM visibility_owed o WHERE o.owed = 0"
    " AND EXISTS (SELECT 1 FROM visibility_members m WHERE m.asset_id = o.asset_id)"
)
_AND_WAITS = " AND m.waits = 1"
WRITTEN_BESIDE = splice(
    "SELECT total_changes() FROM visibility_filing WHERE {{UNDER_WAY}} LIMIT 1",
    UNDER_WAY=_UNDER_WAY,
)
ANY_BESIDE = splice("SELECT 1 FROM visibility_filing WHERE {{UNDER_WAY}}", UNDER_WAY=_UNDER_WAY)
ANY_UNDECIDED = "SELECT 1 FROM visibility_undecided LIMIT 1"
ANY_TO_DECIDE = "SELECT 1 WHERE EXISTS (" + ANY_UNDECIDED + ") OR EXISTS (" + ANY_BESIDE + ")"
MANY_MAY_HAVE_LEFT = splice(
    "SELECT 1 WHERE EXISTS ({{MOVED_ELSEWHERE}}{{AND_WAITS}})"
    " OR (EXISTS (SELECT 1 FROM visibility_members) AND NOT EXISTS (SELECT 1 FROM users"
    " WHERE id NOT IN (SELECT user_id FROM visibility_refill)))"
    " OR (SELECT COUNT(*) FROM ({{MAY_HAVE_LEFT}} LIMIT :most))"
    " * (SELECT COUNT(*) FROM users) >= :most",
    MOVED_ELSEWHERE=_MOVED_ELSEWHERE,
    AND_WAITS=_AND_WAITS,
    MAY_HAVE_LEFT=_MAY_HAVE_LEFT,
)
_BEFORE_NUMBERS = MANY_MAY_HAVE_LEFT.replace(_AND_WAITS, "")
DECIDE_WHAT_MAY_HAVE_LEFT = splice(
    "INSERT INTO visibility_undecided (asset_id) {{MAY_HAVE_LEFT}}", MAY_HAVE_LEFT=_MAY_HAVE_LEFT
)
FILE_THE_REST = (
    splice(
        "INSERT INTO visibility_filing (user_id, object_type, object_id, after)"
        " SELECT user_id, 'global', '', MIN(after) FROM visibility_filing WHERE {{UNDER_WAY}}"
        " GROUP BY user_id ON CONFLICT (user_id, object_type, object_id) DO UPDATE"
        " SET after = MIN(after, excluded.after)",
        UNDER_WAY=_UNDER_WAY,
    ),
    splice("DELETE FROM visibility_filing WHERE {{UNDER_WAY}}", UNDER_WAY=_UNDER_WAY),
)

_DECIDED_AT: weakref.WeakKeyDictionary[Connection, int] = weakref.WeakKeyDictionary()


async def decided(connection: Connection) -> None:
    for row in await connection.execute_fetchall(WRITTEN_BESIDE):
        _DECIDED_AT[connection] = int(row[0])


async def keep_filings_whole(connection: Connection) -> bool:
    if not await tables_held.holds(connection, "visibility_move"):
        return False
    written = next(iter(await connection.execute_fetchall(WRITTEN_BESIDE)), None)
    if written is None or _DECIDED_AT.get(connection) == int(written[0]):
        return False
    numbered = await column_exists(connection, "visibility_move", "waits")
    many = MANY_MAY_HAVE_LEFT if numbered else _BEFORE_NUMBERS
    # nosemgrep: sift-no-string-built-sql
    if not await connection.execute_fetchall(many, {"most": DEFER_FROM}):
        await connection.execute(DECIDE_WHAT_MAY_HAVE_LEFT)
        return True
    for statement in FILE_THE_REST:
        await connection.execute(statement)
    return False
