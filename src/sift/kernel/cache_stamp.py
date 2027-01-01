# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.audience import Audience
from sift.kernel.db import Connection

_BUMP_ONE = "UPDATE users SET cache_stamp = cache_stamp + 1 WHERE id = ? RETURNING id"

_BUMP_ALL = "UPDATE users SET cache_stamp = cache_stamp + 1 RETURNING id"


async def bump_cache_stamp(connection: Connection, user_id: str) -> Audience:
    return Audience.of(await connection.execute_fetchall(_BUMP_ONE, (user_id,)))


async def bump_every_cache_stamp(connection: Connection) -> Audience:
    return Audience.of(await connection.execute_fetchall(_BUMP_ALL))
