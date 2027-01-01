# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.db import Database, Row
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.slices.faces.store_records import now_ms

_LIST = """
SELECT s.id AS id, s.name AS name, s.host AS host, s.secret_id AS secret_id,
       s.pack_id AS pack_id, s.paused AS paused, s.etag AS etag, s.modified AS modified,
       s.checked_at AS checked_at, s.outcome AS outcome, s.said AS said, s.fresh AS fresh,
       s.created_at AS created_at,
       (SELECT COUNT(*) FROM pack_entries e WHERE e.pack_id = s.pack_id) AS people
  FROM face_subscriptions s {{WHERE}}
 ORDER BY s.id DESC
"""
_ALL = splice(_LIST, WHERE="")
_ONE = splice(_LIST, WHERE="WHERE s.id = ?")
_DUE = splice(_LIST, WHERE="WHERE s.paused = 0")

_ADD = (
    "INSERT INTO face_subscriptions (id, name, host, secret_id, created_at) VALUES (?, ?, ?, ?, ?)"
)
_PAUSE = "UPDATE face_subscriptions SET paused = ? WHERE id = ? RETURNING id"
_DROP = "DELETE FROM face_subscriptions WHERE id = ? RETURNING secret_id, pack_id"
_READ = (
    "UPDATE face_subscriptions SET pack_id = ?, etag = ?, modified = ?, checked_at = ?,"
    " outcome = ?, said = NULL, fresh = ? WHERE id = ?"
)
_CHECKED = "UPDATE face_subscriptions SET checked_at = ?, outcome = ?, said = ? WHERE id = ?"


Outcome = Literal["unchanged", "updated", "refused"]


@dataclass(frozen=True, slots=True)
class Subscription:
    id: str
    name: str
    host: str
    secret_id: str
    pack_id: str | None
    paused: bool
    etag: str | None
    modified: str | None
    checked_at: int | None
    outcome: Outcome | None
    said: str | None
    fresh: int
    people: int
    created_at: int


def _of(row: Row) -> Subscription:
    return Subscription(
        id=str(row["id"]),
        name=str(row["name"]),
        host=str(row["host"]),
        secret_id=str(row["secret_id"]),
        pack_id=None if row["pack_id"] is None else str(row["pack_id"]),
        paused=bool(row["paused"]),
        etag=None if row["etag"] is None else str(row["etag"]),
        modified=None if row["modified"] is None else str(row["modified"]),
        checked_at=None if row["checked_at"] is None else int(row["checked_at"]),
        outcome=None if row["outcome"] is None else cast(Outcome, str(row["outcome"])),
        said=None if row["said"] is None else str(row["said"]),
        fresh=int(row["fresh"]),
        people=int(row["people"]),
        created_at=int(row["created_at"]),
    )


class SubscriptionsStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def all(self) -> list[Subscription]:
        """Every subscription, newest first."""
        return [_of(row) for row in await self._db.fetch_all(_ALL, ())]

    async def due(self) -> list[Subscription]:
        return [_of(row) for row in await self._db.fetch_all(_DUE, ())]

    async def one(self, subscription_id: str) -> Subscription | None:
        row = await self._db.fetch_one(_ONE, (subscription_id,))
        return None if row is None else _of(row)

    async def add(self, *, name: str, host: str, secret_id: str) -> str:
        subscription_id = new_id()
        await self._db.execute(_ADD, (subscription_id, name, host, secret_id, now_ms()))
        announce_now(EVERY_ADMIN, About.SETTINGS)
        return subscription_id

    async def pause(self, subscription_id: str, *, paused: bool) -> bool:
        async with self._db.write() as connection:
            rows = await connection.execute_fetchall(_PAUSE, (int(paused), subscription_id))
        announce_now(EVERY_ADMIN, About.SETTINGS)
        return bool(list(rows))

    async def drop(self, subscription_id: str) -> tuple[str, str | None] | None:
        async with self._db.write() as connection:
            rows = list(await connection.execute_fetchall(_DROP, (subscription_id,)))
        if not rows:
            return None
        announce_now(EVERY_ADMIN, About.SETTINGS)
        pack_id = rows[0]["pack_id"]
        return str(rows[0]["secret_id"]), None if pack_id is None else str(pack_id)

    async def read(
        self,
        subscription_id: str,
        *,
        pack_id: str,
        etag: str | None,
        modified: str | None,
        fresh: int,
        updated: bool,
    ) -> None:
        outcome = "updated" if updated else "unchanged"
        await self._db.execute(
            _READ, (pack_id, etag, modified, now_ms(), outcome, fresh, subscription_id)
        )
        announce_now(EVERY_ADMIN, About.SETTINGS)

    async def checked(self, subscription_id: str, *, outcome: Outcome, said: str | None) -> None:
        await self._db.execute(_CHECKED, (now_ms(), outcome, said, subscription_id))
        announce_now(EVERY_ADMIN, About.SETTINGS)
