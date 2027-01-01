# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.db import Database

_HOUR = 3600
KEEP_SECONDS = 30 * 24 * _HOUR
SHOWN_SECONDS = 7 * 24 * _HOUR
STOPPED_SECONDS = 600

_COUNT = """
INSERT INTO failed_sign_ins (hour, outside, password_right, tries, last_at) VALUES (?, ?, ?, ?, ?)
ON CONFLICT(hour, outside, password_right) DO UPDATE
   SET tries = tries + excluded.tries, last_at = MAX(last_at, excluded.last_at)
"""
_DROP_OLD = "DELETE FROM failed_sign_ins WHERE hour < ?"
LATELY = """
SELECT hour,
       SUM(tries) AS tries,
       SUM(CASE WHEN outside THEN tries ELSE 0 END) AS outside,
       SUM(CASE WHEN password_right THEN tries ELSE 0 END) AS password_right,
       MAX(last_at) AS last_at
  FROM failed_sign_ins WHERE hour >= ? GROUP BY hour ORDER BY hour DESC
"""


@dataclass(frozen=True, slots=True)
class FailedHour:
    at: int
    tries: int


@dataclass(frozen=True, slots=True)
class FailedSignIns:
    tries: int
    outside: int
    password_right: int
    last_at: int | None
    outside_hours: tuple[FailedHour, ...]


async def note_failed(
    database: Database, *, outside: bool, password_right: bool, now: int, tries: int = 1
) -> None:
    hour = now // _HOUR
    async with database.write() as connection:
        await connection.execute(_DROP_OLD, (hour - KEEP_SECONDS // _HOUR,))
        await connection.execute(_COUNT, (hour, int(outside), int(password_right), tries, now))


class StoppedAtTheCode:
    def __init__(self) -> None:
        self._waiting: dict[str, tuple[int, int]] = {}

    def stopped(self, user_id: str, *, now: int) -> None:
        tries, _last = self._waiting.get(user_id, (0, now))
        self._waiting[user_id] = (tries + 1, now)

    def passed(self, user_id: str) -> None:
        self._waiting.pop(user_id, None)

    def overdue(self, *, now: int) -> list[tuple[int, int]]:
        late = [user for user, (_n, last) in self._waiting.items() if now - last > STOPPED_SECONDS]
        return [self._waiting.pop(user) for user in late]


async def failed_lately(database: Database, *, now: int) -> FailedSignIns:
    hours = await database.fetch_all(LATELY, ((now - SHOWN_SECONDS) // _HOUR,))
    return FailedSignIns(
        tries=sum(row["tries"] for row in hours),
        outside=sum(row["outside"] for row in hours),
        password_right=sum(row["password_right"] for row in hours),
        last_at=max((row["last_at"] for row in hours), default=None),
        outside_hours=tuple(
            FailedHour(row["hour"] * _HOUR, row["outside"]) for row in hours if row["outside"]
        ),
    )
