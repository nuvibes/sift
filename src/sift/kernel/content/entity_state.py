# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from sift.kernel.audience import Audience
from sift.kernel.changes import About, telling
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.db import Connection, Database
from sift.kernel.wire import Wire

__all__ = [
    "EntityStateStore",
    "OpinionSubject",
    "OpinionWrite",
    "PinView",
    "PinWrite",
    "PinnableKind",
    "opinion_before",
]


class PinWrite(Wire):
    """Pin this, or take the pin off; one shape for every kind, as slices cannot share one."""

    pinned: bool


class PinView(Wire):
    """What the server ended up holding, so an optimistic control can settle onto the truth."""

    pinned: bool = False


class PinnableKind(StrEnum):
    PERSON = "person"
    SITE = "site"
    COLLECTION = "collection"
    TAG = "tag"
    PHOTO_SET = "photo_set"
    SONG = "song"


_SET_PINNED: dict[PinnableKind, str] = {
    PinnableKind.PERSON: """
INSERT INTO person_user_state (person_id, user_id, pinned, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(person_id, user_id) DO UPDATE SET
    pinned     = excluded.pinned,
    updated_at = excluded.updated_at
RETURNING pinned
""",
    PinnableKind.SITE: """
INSERT INTO site_user_state (site_id, user_id, pinned, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(site_id, user_id) DO UPDATE SET
    pinned     = excluded.pinned,
    updated_at = excluded.updated_at
RETURNING pinned
""",
    PinnableKind.COLLECTION: """
INSERT INTO collection_user_state (collection_id, user_id, pinned, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(collection_id, user_id) DO UPDATE SET
    pinned     = excluded.pinned,
    updated_at = excluded.updated_at
RETURNING pinned
""",
    PinnableKind.TAG: """
INSERT INTO tag_user_state (tag_id, user_id, pinned, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(tag_id, user_id) DO UPDATE SET
    pinned     = excluded.pinned,
    updated_at = excluded.updated_at
RETURNING pinned
""",
    PinnableKind.PHOTO_SET: """
INSERT INTO photo_set_user_state (photo_set_id, user_id, pinned, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(photo_set_id, user_id) DO UPDATE SET
    pinned     = excluded.pinned,
    updated_at = excluded.updated_at
RETURNING pinned
""",
    PinnableKind.SONG: """
INSERT INTO song_user_state (song_id, user_id, pinned, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(song_id, user_id) DO UPDATE SET
    pinned     = excluded.pinned,
    updated_at = excluded.updated_at
RETURNING pinned
""",
}


OpinionSubject = Literal["person", "site", "folder", "collection", "tag", "photo_set", "song"]

_OPINION_BEFORE: dict[str, str] = {
    "person": (
        "SELECT favorite, rating, pinned, hidden FROM person_user_state"
        " WHERE person_id = ? AND user_id = ?"
    ),
    "site": (
        "SELECT favorite, rating, pinned, hidden FROM site_user_state"
        " WHERE site_id = ? AND user_id = ?"
    ),
    "collection": (
        "SELECT favorite, rating, pinned, hidden FROM collection_user_state"
        " WHERE collection_id = ? AND user_id = ?"
    ),
    "tag": (
        "SELECT favorite, rating, pinned, hidden FROM tag_user_state"
        " WHERE tag_id = ? AND user_id = ?"
    ),
    "photo_set": (
        "SELECT favorite, rating, pinned, hidden FROM photo_set_user_state"
        " WHERE photo_set_id = ? AND user_id = ?"
    ),
    "song": (
        "SELECT favorite, rating, pinned, hidden FROM song_user_state"
        " WHERE song_id = ? AND user_id = ?"
    ),
    "folder": "SELECT hidden FROM folder_user_state WHERE folder_id = ? AND user_id = ?",
}

_OPINION_COLUMN: dict[OpinionKind, str] = {
    OpinionKind.FAVORITE: "favorite",
    OpinionKind.RATING: "rating",
    OpinionKind.PIN: "pinned",
    OpinionKind.HIDE: "hidden",
}


async def opinion_before(
    connection: Connection,
    *,
    subject_kind: OpinionSubject,
    subject_id: str,
    user_id: str,
    kind: OpinionKind,
) -> int | None:
    rows = list(
        await connection.execute_fetchall(_OPINION_BEFORE[subject_kind], (subject_id, user_id))
    )
    if not rows:
        return None
    value = rows[0][_OPINION_COLUMN[kind]]
    return None if value is None else int(value)


@dataclass(frozen=True, slots=True)
class OpinionWrite:
    user_id: str
    subject_kind: OpinionSubject
    subject_id: str
    kind: OpinionKind
    after: int | None


class EntityStateStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def set_pinned(
        self, kind: PinnableKind, entity_id: str, user_id: str, *, pinned: bool
    ) -> bool:
        now = int(time.time())
        async with telling(self._db, Audience.of_user(user_id), About.MINE) as connection:
            about: OpinionSubject = kind.value
            before = await opinion_before(
                connection,
                subject_kind=about,
                subject_id=entity_id,
                user_id=user_id,
                kind=OpinionKind.PIN,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_PINNED[kind],
                    (entity_id, user_id, int(pinned), now),
                )
            )
            await record_opinion(
                connection,
                user_id=user_id,
                subject_kind=about,
                subject_id=entity_id,
                kind=OpinionKind.PIN,
                before=before,
                after=int(pinned),
                at=now,
            )
        return bool(rows[0]["pinned"]) if rows else pinned
