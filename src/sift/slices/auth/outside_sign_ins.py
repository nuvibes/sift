# SPDX-License-Identifier: AGPL-3.0-or-later
"""An admin's sign-in from outside the local network, said in History with the device."""

from __future__ import annotations

from typing import Final

from sift.kernel.db import Connection
from sift.kernel.machine_acts import record_act_on
from sift.kernel.messages import SIGN_IN, Kind, Thing, post_message

VERB: Final = "signed_in_outside"

# Read off the session itself, so every way of signing in is covered by the one question.
_OUTSIDE_ADMIN = """
SELECT u.id AS id FROM sessions s JOIN users u ON u.id = s.user_id
 WHERE s.token_hash = ? AND s.outside = 1 AND u.role = 'admin'
"""


async def record_outside_sign_in(
    connection: Connection, token_hash: str, device: str | None
) -> bool:
    """Write the line where this session is an admin's, begun from outside; whether it was."""
    rows = list(await connection.execute_fetchall(_OUTSIDE_ADMIN, (token_hash,)))
    if not rows:
        return False
    line = await record_act_on(connection, str(rows[0]["id"]), VERB, device)
    await post_message(connection, str(rows[0]["id"]), Kind.OUTSIDE_SIGN_IN, Thing(SIGN_IN, line))
    return True
