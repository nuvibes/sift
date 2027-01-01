# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel import changes
from sift.kernel.access.kept_counts import with_any_file_now
from sift.kernel.audience import Audience
from sift.kernel.db import Connection
from sift.kernel.sql_splice import splice

_OF_FILES = """
SELECT u.id FROM users u
 WHERE u.role != 'admin'
   AND EXISTS (SELECT 1 FROM viewer_assets v
                WHERE v.user_id = u.id AND v.asset_id IN (SELECT value FROM json_each(:files)))
"""

_OF_THINGS = splice(
    """
SELECT u.id FROM users u
 WHERE u.role != 'admin'
   AND EXISTS (SELECT 1 FROM {{KEPT}} c
                WHERE c.user_id = u.id AND c.kind = :kind AND c.permitted > 0
                  AND c.object_id IN (SELECT value FROM json_each(:things)))
""",
    KEPT=with_any_file_now(":things", reader="u.id", kind=":kind"),
)

MOVED = """
SELECT DISTINCT o.user_id FROM visibility_owed o
 WHERE o.owed = 0
   AND (o.concealed IS NOT NULL
        OR EXISTS (SELECT 1 FROM viewer_assets v
                    WHERE v.user_id = o.user_id AND v.asset_id = o.asset_id))
"""


async def files_shown_to(connection: Connection, files: Sequence[str]) -> Audience:
    if not files:
        return Audience(frozenset())
    rows = await connection.execute_fetchall(_OF_FILES, {"files": json.dumps(list(files))})
    return Audience.of(rows)


async def things_shown_to(
    connection: Connection, kind: str, things: Sequence[str]
) -> Audience | None:
    from sift.kernel.access.visibility_kinds import counted

    if kind not in {one.kind for one in counted()}:
        return None
    if not things:
        return Audience(frozenset())
    rows = await connection.execute_fetchall(
        _OF_THINGS, {"kind": kind, "things": json.dumps(list(things))}
    )
    return Audience.of(rows)


async def moved_so_far(connection: Connection) -> Audience:
    return Audience.of(await connection.execute_fetchall(MOVED))


changes.resolves(files_shown_to, things_shown_to)
