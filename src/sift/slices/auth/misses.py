# SPDX-License-Identifier: AGPL-3.0-or-later
"""Failed sign-ins, counted by the hour for the admin to see, and kept a month.

No username and no address is kept: what is typed as a username is sometimes a password.
"""

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.db import Database

_HOUR = 3600
KEEP_SECONDS = 30 * 24 * _HOUR
#: How far back the admin is told.
SHOWN_SECONDS = 7 * 24 * _HOUR

_COUNT = """
INSERT INTO failed_sign_ins (hour, outside, password_right, tries, last_at) VALUES (?, ?, ?, 1, ?)
ON CONFLICT(hour, outside, password_right) DO UPDATE SET tries = tries + 1, last_at = excluded.last_at
"""
_DROP_OLD = "DELETE FROM failed_sign_ins WHERE hour < ?"
_READ = """
SELECT COALESCE(SUM(tries), 0) AS tries,
       COALESCE(SUM(CASE WHEN outside THEN tries END), 0) AS outside,
       COALESCE(SUM(CASE WHEN password_right THEN tries END), 0) AS password_right,
       MAX(last_at) AS last_at
  FROM failed_sign_ins WHERE hour >= ?
"""


@dataclass(frozen=True, slots=True)
class FailedSignIns:
    tries: int
    outside: int
    #: The password was right and the code was not, or there was no code to give.
    password_right: int
    last_at: int | None


async def note_failed(database: Database, *, outside: bool, password_right: bool, now: int) -> None:
    hour = now // _HOUR
    async with database.write() as connection:
        await connection.execute(_DROP_OLD, (hour - KEEP_SECONDS // _HOUR,))
        await connection.execute(_COUNT, (hour, int(outside), int(password_right), now))


async def failed_lately(database: Database, *, now: int) -> FailedSignIns:
    row = await database.fetch_one(_READ, ((now - SHOWN_SECONDS) // _HOUR,))
    if row is None:
        return FailedSignIns(0, 0, 0, None)
    return FailedSignIns(
        int(row["tries"]), int(row["outside"]), int(row["password_right"]), row["last_at"]
    )
