# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Loops a viewer is shown: the one rule every read of a Loop applies.

A Loop is somebody's own mark in a file. A viewer is shown a Loop when they may see its file AND
it is theirs, the machine's (no maker), or an admin's. An admin is shown every Loop. So one guest's
Loops never reach another guest: not on the wall, not as a count, not as a facet.

The fragment binds `:viewer` and `:is_admin`, which every statement over a wall already binds.
"""

from __future__ import annotations

from sift.kernel.db import Connection

_LOOP_SHOWN = (
    "(:is_admin = 1 OR {loop}.created_by IS NULL OR {loop}.created_by = :viewer"
    " OR EXISTS (SELECT 1 FROM users lsu WHERE lsu.id = {loop}.created_by AND lsu.role = 'admin'))"
)


def loop_shown(loop: str) -> str:
    """The rule for the Loop row aliased `loop`, as one parenthesised SQL condition."""
    if not loop.isidentifier():
        raise ValueError("a Loop alias is a bare name")
    return _LOOP_SHOWN.format(loop=loop)


def loop_id_shown(loop_id: str) -> str:
    """The rule for the Loop whose id is the column `loop_id`, read by its primary key."""
    if not loop_id.replace(".", "_").isidentifier():
        raise ValueError("a Loop id is a column")
    return _BY_ID.format(loop_id=loop_id, shown=loop_shown("lsl"))


_BY_ID = "(:is_admin = 1 OR EXISTS (SELECT 1 FROM loops lsl WHERE lsl.id = {loop_id} AND {shown}))"


_FORGET_MADE_BY = "DELETE FROM loops WHERE created_by = ?"


async def forget_loops_of(connection: Connection, user_id: str) -> None:
    """A User's Loops go with them. Left behind with no maker they would read as the machine's,
    which everybody is shown."""
    await connection.execute(_FORGET_MADE_BY, (user_id,))
