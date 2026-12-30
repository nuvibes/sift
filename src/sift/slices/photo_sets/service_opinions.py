# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each person says of a photo set (a heart, stars, hidden from them), and the tags on it."""

from __future__ import annotations

from sift.kernel.access import ObjectType, Viewer, visibility_hiding
from sift.kernel.access.entity_facets import tag_seen, tag_seen_binds
from sift.kernel.access.stamps import bump_stamps_for_object
from sift.kernel.audience import Audience
from sift.kernel.changes import About, announce, telling, whoever_sees
from sift.kernel.content.entity_state import opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.db import Row
from sift.kernel.sql_splice import splice
from sift.slices.photo_sets.service_base import PhotoSetServiceBase

_SET_FAVORITE = """
INSERT INTO photo_set_user_state (photo_set_id, user_id, favorite, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(photo_set_id, user_id) DO UPDATE SET
  favorite = excluded.favorite, updated_at = excluded.updated_at
RETURNING favorite, rating
"""

_SET_RATING = """
INSERT INTO photo_set_user_state (photo_set_id, user_id, rating, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(photo_set_id, user_id) DO UPDATE SET
  rating = excluded.rating, updated_at = excluded.updated_at
RETURNING favorite, rating
"""

_SET_VAULT = """
INSERT INTO photo_set_user_state (photo_set_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(photo_set_id, user_id) DO UPDATE SET
  hidden = excluded.hidden, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
"""

_SET_TAG = """
INSERT INTO photo_set_tags (photo_set_id, tag_id, added_at) VALUES (?, ?, ?)
ON CONFLICT(photo_set_id, tag_id) DO NOTHING
"""
_UNSET_TAG = "DELETE FROM photo_set_tags WHERE photo_set_id = ? AND tag_id = ?"
_TAGS_ON = splice(
    """
SELECT t.id, t.name
  FROM tags t JOIN photo_set_tags pst ON pst.tag_id = t.id
 WHERE pst.photo_set_id = :subject AND {{SEEN}}
 ORDER BY COALESCE(t.name_sort, t.name), t.id
""",
    SEEN=tag_seen("t.id", "ts"),
)


def _opinion_of(row) -> tuple[bool, int | None]:  # type: ignore[no-untyped-def]
    return bool(row["favorite"]), None if row["rating"] is None else int(row["rating"])


class OpinionsMixin(PhotoSetServiceBase):
    """A person's heart, stars and hiding on a set, and its tags (`PhotoSetService`)."""

    async def set_favorite(
        self, viewer: Viewer, photo_set_id: str, *, favorite: bool
    ) -> tuple[bool, int | None]:
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            # Read before the upsert, which is the statement that destroys it.
            before = await opinion_before(
                connection,
                subject_kind="photo_set",
                subject_id=photo_set_id,
                user_id=viewer.id,
                kind=OpinionKind.FAVORITE,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_FAVORITE, (photo_set_id, viewer.id, int(favorite), now)
                )
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="photo_set",
                subject_id=photo_set_id,
                kind=OpinionKind.FAVORITE,
                before=before,
                after=int(favorite),
                at=now,
            )
        return _opinion_of(rows[0])

    async def set_rating(
        self, viewer: Viewer, photo_set_id: str, *, rating: int | None
    ) -> tuple[bool, int | None]:
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind="photo_set",
                subject_id=photo_set_id,
                user_id=viewer.id,
                kind=OpinionKind.RATING,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_RATING, (photo_set_id, viewer.id, rating, now)
                )
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="photo_set",
                subject_id=photo_set_id,
                kind=OpinionKind.RATING,
                before=before,
                after=rating,
                at=now,
            )
        return _opinion_of(rows[0])

    async def set_vault(self, viewer: Viewer, photo_set_id: str, *, vault: bool) -> None:
        """Hide the set and its pictures from this user, or stop; the revocation stamp moves too."""
        now = self._now()
        async with visibility_hiding.pressed(
            self._db, viewer.id, "photo_set", photo_set_id, hidden=vault
        ) as connection:
            before = await opinion_before(
                connection,
                subject_kind="photo_set",
                subject_id=photo_set_id,
                user_id=viewer.id,
                kind=OpinionKind.HIDE,
            )
            await connection.execute(
                _SET_VAULT, (photo_set_id, viewer.id, int(vault), now if vault else None, now)
            )
            # `hidden_at` is cleared on bringing back; this is what remembers it was ever hidden.
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="photo_set",
                subject_id=photo_set_id,
                kind=OpinionKind.HIDE,
                before=before,
                after=int(vault),
                at=now,
            )
            moved = await bump_stamps_for_object(connection, ObjectType.PHOTO_SET, photo_set_id)
            announce(moved, About.LIBRARY)

    async def set_tag(self, photo_set_id: str, tag_id: str, *, on: bool) -> None:
        async with telling(
            self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
        ) as connection:
            if on:
                await connection.execute(_SET_TAG, (photo_set_id, tag_id, self._now()))
            else:
                await connection.execute(_UNSET_TAG, (photo_set_id, tag_id))

    async def tags_on(self, photo_set_id: str, viewer: Viewer | None = None) -> list[Row]:
        """The tags on one this viewer is shown, by name."""
        return await self._db.fetch_all(
            _TAGS_ON, {"subject": photo_set_id} | tag_seen_binds(viewer)
        )
