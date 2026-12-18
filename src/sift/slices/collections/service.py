# SPDX-License-Identifier: AGPL-3.0-or-later
"""The writes behind a manual collection; nothing on disk moves, and scoped reads live elsewhere."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access import ObjectType, Repository, Viewer, bump_stamps_for_object
from sift.kernel.access.entity_facets import tag_seen, tag_seen_binds
from sift.kernel.access.filter_parts import guest_shelf
from sift.kernel.audience import NOBODY, Audience
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce, telling
from sift.kernel.content.entity_state import opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover, chosen_from_row, cover_change
from sift.kernel.db import Connection, Database, Row, in_clause
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ids import new_id
from sift.kernel.ledger import ACTOR_USER, Actor, Object, record_event, record_press
from sift.kernel.log import get_logger
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import Subject
from sift.kernel.wiring import Part

log = get_logger(__name__)

#: Items the first write of an add or a removal carries; later writes are sized by `PagePacer`.
PAGE_FIRST = PRESS_FIRST_PAGE
PAGE_MOST = PRESS_MOST_PAGE


def _and_the_actor(told: Audience, actor: Actor) -> Audience:
    """The audience of a membership write, plus whoever made it, who is otherwise never told."""
    if actor.kind == ACTOR_USER and actor.id:
        return told | Audience.of_user(actor.id)
    return told


# The same `tags` table every other kind of thing uses: one vocabulary.
#: `added_at` is bound, never defaulted: a NULL would read as a row from before the column.
_TAG = "INSERT OR IGNORE INTO collection_tags (collection_id, tag_id, added_at) VALUES (?, ?, ?)"
_UNTAG = "DELETE FROM collection_tags WHERE collection_id = ? AND tag_id = ?"

_TAGS_OF_COLLECTION = splice(
    """
SELECT t.* FROM tags t
  JOIN collection_tags ct ON ct.tag_id = t.id
 WHERE ct.collection_id = :subject AND {{SEEN}}
 ORDER BY COALESCE(t.name_sort, t.name) ASC, t.id ASC
""",
    SEEN=tag_seen("t.id", "ts"),
)


@dataclass(frozen=True, slots=True)
class Collection:
    """A collection as the row holds it, unscoped, for a write to check itself; never sent out."""

    id: str
    name: str
    cover_asset_id: str | None
    owner_id: str | None
    created_at: int


def collection_from_row(row: Row) -> Collection:
    return Collection(
        id=row["id"],
        name=row["name"],
        cover_asset_id=row["cover_asset_id"],
        owner_id=row["owner_id"],
        created_at=int(row["created_at"]),
    )


#: `owner_id` is whose shelf it is, `created_by_user_id` who made it: equal today, not for ever.
_INSERT_COLLECTION = """
INSERT INTO collections
  (id, name, name_sort, cover_asset_id, owner_id, created_at, created_by_kind,
   created_by_user_id)
VALUES (?, ?, ?, NULL, ?, ?, 'user', ?)
RETURNING *
"""

# Names are not unique: two shortlists can both be "best of".
_RENAME_COLLECTION = "UPDATE collections SET name = ?, name_sort = ? WHERE id = ? RETURNING *"

# An upsert: nothing writes a state row until somebody hides the collection.
_SET_VAULT = """
INSERT INTO collection_user_state (collection_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(collection_id, user_id) DO UPDATE SET
    hidden     = excluded.hidden,
    hidden_at  = excluded.hidden_at,
    updated_at = excluded.updated_at
"""

# Upserts, as the vault write is: most of these rows do not exist yet.
_SET_FAVORITE = """
INSERT INTO collection_user_state (collection_id, user_id, favorite, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(collection_id, user_id) DO UPDATE SET
    favorite   = excluded.favorite,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""

_SET_RATING = """
INSERT INTO collection_user_state (collection_id, user_id, rating, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(collection_id, user_id) DO UPDATE SET
    rating     = excluded.rating,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""

# The moment is written with the file, always: one write, both columns, or neither.
#: The file a cover names and which moment of it; visibility is settled either side of this.
_CHOSEN_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM collections WHERE id = ?"
)

#: One statement writes every cover pointer, so an entity can only ever have one cover.
_SET_COVER = (
    "UPDATE collections SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL WHERE id = ? RETURNING *"
)

_DELETE_COLLECTION = "DELETE FROM collections WHERE id = ? RETURNING id"

#: What one collection is called, for the snapshot an event carries.
_COLLECTION_NAME = "SELECT name FROM collections WHERE id = ?"


def _opinion_of(row: Row) -> tuple[bool, int | None]:
    """The heart and the stars off a row the two writes above hand back."""
    return bool(row["favorite"]), (None if row["rating"] is None else int(row["rating"]))


# `DO NOTHING` rather than a lookup first: the insert is the check.
_ADD_ITEM = """
INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, ?)
ON CONFLICT DO NOTHING
"""

_REMOVE_ITEM = "DELETE FROM collection_items WHERE collection_id = ? AND asset_id = ?"

# The cover cannot outlive its item: cleared whenever it is no longer held.
_DROP_STALE_COVER = """
UPDATE collections SET cover_asset_id = NULL
 WHERE id = ?
   AND cover_asset_id IS NOT NULL
   AND cover_asset_id NOT IN (SELECT asset_id FROM collection_items WHERE collection_id = ?)
"""

_ITEMS = "SELECT asset_id FROM collection_items WHERE collection_id = ? ORDER BY asset_id"

_HOLDS_ITEM = "SELECT 1 FROM collection_items WHERE collection_id = ? AND asset_id = ?"

#: Everybody but an admin who is shown one collection: its maker, and anybody with a file in it they
#: may see, unless it is a guest's own, which nobody else is told of. A seek per user, of whom there
#: are few.
_SHOWN_TO = splice(
    """
SELECT u.id FROM users u
 WHERE u.role <> 'admin'
   AND (u.id = (SELECT c.owner_id FROM collections c WHERE c.id = :collection)
        OR (NOT {{GUEST_SHELF}}
            AND EXISTS (SELECT 1 FROM viewer_entity_counts e
                         WHERE e.user_id = u.id AND e.kind = 'collection'
                           AND e.object_id = :collection AND e.permitted > 0)))
""",
    GUEST_SHELF=guest_shelf(":collection"),
)

#: How many collections one User owns, for a guest's cap.
_OWNED_BY = "SELECT COUNT(*) AS made FROM collections WHERE owner_id = ?"

#: How many files a collection holds, and how many of some named files it does not hold yet.
_HELD_COUNT = "SELECT COUNT(*) AS held FROM collection_items WHERE collection_id = ?"
_ALREADY_HELD = (
    "SELECT COUNT(*) AS held FROM collection_items WHERE collection_id = ? AND asset_id IN (?*)"
)


def shown_to(collection_id: str) -> Callable[[Connection], Awaitable[Audience]]:
    """Who a change to one collection is told to: every admin and whoever is shown it."""

    async def resolve(connection: Connection) -> Audience:
        rows = await connection.execute_fetchall(_SHOWN_TO, {"collection": collection_id})
        return Audience.of(rows).widened_to_admins()

    return resolve


class CollectionService:
    """Collection writes, and the unscoped reads they check themselves against."""

    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._access = access
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    async def create(self, name: str, *, owner_id: str, actor: Actor) -> Collection:
        """A new, empty collection: flat, with no cover, and out of the vault."""
        async with telling(
            self._db, Audience.of_user(owner_id).widened_to_admins(), About.LIBRARY
        ) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT_COLLECTION,
                    (new_id(), name, sort_key(name), owner_id, self._now(), owner_id),
                )
            )
            await record_event(
                connection,
                actor=actor,
                verb="added",
                subject=Subject(kind="collection", id=str(rows[0]["id"]), name=name),
            )
        return collection_from_row(rows[0])

    async def rename(self, collection_id: str, name: str, *, actor: Actor) -> Collection | None:
        """Rename, recording the old name; None when there is no such collection."""
        was_called = await self._name_of(collection_id)
        async with telling(self._db, shown_to(collection_id), About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _RENAME_COLLECTION, (name, sort_key(name), collection_id)
                )
            )
            if rows and was_called != name:
                await record_event(
                    connection,
                    actor=actor,
                    verb="renamed",
                    subject=Subject(kind="collection", id=collection_id, name=name),
                    payload=json.dumps({"before": was_called}),
                )
        return collection_from_row(rows[0]) if rows else None

    async def set_favorite(
        self, viewer: Viewer, collection_id: str, *, favorite: bool
    ) -> tuple[bool, int | None]:
        """Heart a collection, or take the heart off, for this viewer; the route resolves it."""
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            # Read before the upsert, which is the statement that destroys it.
            before = await opinion_before(
                connection,
                subject_kind="collection",
                subject_id=collection_id,
                user_id=viewer.id,
                kind=OpinionKind.FAVORITE,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_FAVORITE, (collection_id, viewer.id, int(favorite), now)
                )
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="collection",
                subject_id=collection_id,
                kind=OpinionKind.FAVORITE,
                before=before,
                after=int(favorite),
                at=now,
            )
        return _opinion_of(rows[0])

    async def set_rating(
        self, viewer: Viewer, collection_id: str, *, rating: int | None
    ) -> tuple[bool, int | None]:
        """Set the stars, or clear them with None."""
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind="collection",
                subject_id=collection_id,
                user_id=viewer.id,
                kind=OpinionKind.RATING,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_RATING, (collection_id, viewer.id, rating, now)
                )
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="collection",
                subject_id=collection_id,
                kind=OpinionKind.RATING,
                before=before,
                after=rating,
                at=now,
            )
        return _opinion_of(rows[0])

    async def set_vault(self, viewer: Viewer, collection_id: str, *, vault: bool) -> None:
        """Hide a collection, or bring it back, for this user; the caller resolves it."""
        now = self._now()
        # The hide and the note that makes cached pictures unreachable go together.
        async with self._db.write() as connection:
            before = await opinion_before(
                connection,
                subject_kind="collection",
                subject_id=collection_id,
                user_id=viewer.id,
                kind=OpinionKind.HIDE,
            )
            await connection.execute(
                _SET_VAULT, (collection_id, viewer.id, int(vault), now if vault else None, now)
            )
            # `hidden_at` is cleared on bringing back; this is what remembers it was ever hidden.
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="collection",
                subject_id=collection_id,
                kind=OpinionKind.HIDE,
                before=before,
                after=int(vault),
                at=now,
            )
            announce(await bump_cache_stamp(connection, viewer.id), About.LIBRARY)

    # --- tags on a collection ------------------------------------------------------------

    async def tags_of(self, collection_id: str, viewer: Viewer | None = None) -> list[Row]:
        """The tags on one collection this viewer is shown, by name."""
        return await self._db.fetch_all(
            _TAGS_OF_COLLECTION, {"subject": collection_id} | tag_seen_binds(viewer)
        )

    async def tag(self, collection_id: str, tag_id: str, *, add: bool = True) -> None:
        async with telling(self._db, shown_to(collection_id), About.LIBRARY) as connection:
            if add:
                await connection.execute(_TAG, (collection_id, tag_id, int(time.time())))
            else:
                await connection.execute(_UNTAG, (collection_id, tag_id))

    async def holds(self, collection_id: str, asset_id: str) -> bool:
        """Whether the collection holds this item. Unscoped: the caller resolves the asset first."""
        return await self._db.fetch_one(_HOLDS_ITEM, (collection_id, asset_id)) is not None

    async def chosen_cover(self, collection_id: str) -> ChosenCover:
        """What this collection is drawn as: an uploaded picture, or a file and a moment of it."""
        row = await self._db.fetch_one(_CHOSEN_COVER, (collection_id,))
        if row is None:  # pragma: no cover (the route resolved the collection a line ago)
            return ChosenCover()
        return chosen_from_row(row)

    async def set_cover(
        self,
        collection_id: str,
        asset_id: str | None,
        at_ms: int | None = None,
        upload_id: str | None = None,
        *,
        actor: Actor,
        frame: CoverFrame | None = None,
    ) -> Collection | None:
        """Set or clear the cover; the caller checks the asset. None when there is no such one."""
        async with telling(self._db, shown_to(collection_id), About.LIBRARY) as connection:
            # The cover as it was, so a new window on the same picture reads as a reframe.
            was = list(await connection.execute_fetchall(_CHOSEN_COVER, (collection_id,)))
            change = cover_change(
                chosen_from_row(was[0]) if was else ChosenCover(),
                asset_id=asset_id,
                at_ms=at_ms,
                upload_id=upload_id,
                frame=frame,
                box=None,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_COVER,
                    (asset_id, at_ms, upload_id, change.frame, change.cleared_at, collection_id),
                )
            )
            if rows:
                # The still is the object, so a chosen cover shows on the file's own pane too.
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="collection", id=collection_id, name=str(rows[0]["name"])),
                    object=change.object,
                    payload=change.payload,
                )
        return collection_from_row(rows[0]) if rows else None

    async def delete(self, collection_id: str, *, actor: Actor) -> list[str] | None:
        """Delete a collection, its rows and its grants (grants first); returns its assets."""
        await self._access.forget_object(ObjectType.COLLECTION, collection_id)
        # Read before the cascade: afterwards there is nothing left to name.
        was_called = await self._name_of(collection_id)
        async with self._db.write() as connection:
            told = await shown_to(collection_id)(connection)
            held = [
                str(row["asset_id"])
                for row in await connection.execute_fetchall(_ITEMS, (collection_id,))
            ]
            rows = list(await connection.execute_fetchall(_DELETE_COLLECTION, (collection_id,)))
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="deleted",
                    subject=Subject(kind="collection", id=collection_id, name=was_called),
                )
                announce(told, About.LIBRARY)
        if not rows:
            return None
        # No name in the log: what somebody collects says a great deal about a library.
        log.info("collections.deleted", collection_id=collection_id)
        return held

    async def _name_of(self, collection_id: str) -> str | None:
        """What this collection is called, or None when there is no such collection."""
        row = await self._db.fetch_one(_COLLECTION_NAME, (collection_id,))
        return None if row is None else str(row["name"])

    async def owned_by(self, owner_id: str) -> int:
        """How many collections this User owns."""
        row = await self._db.fetch_one(_OWNED_BY, (owner_id,))
        return 0 if row is None else int(row["made"])

    async def size_after_adding(self, collection_id: str, asset_ids: Sequence[str]) -> int:
        """How many files the collection would hold with these added. Unscoped: the caller resolves
        every asset first."""
        wanted = list(dict.fromkeys(asset_ids))
        held = await self._db.fetch_one(_HELD_COUNT, (collection_id,))
        sql, values = in_clause(_ALREADY_HELD, wanted)
        already = await self._db.fetch_one(sql, [collection_id, *values])
        before = 0 if held is None else int(held["held"])
        return before + len(wanted) - (0 if already is None else int(already["held"]))

    async def members(self, collection_id: str) -> list[str]:
        """The assets a collection holds: what a rename reindexes."""
        rows = await self._db.fetch_all(_ITEMS, (collection_id,))
        return [str(row["asset_id"]) for row in rows]

    async def add(self, collection_id: str, asset_ids: Sequence[str], *, actor: Actor) -> int:
        """Put items in, and touch no file on disk; the caller resolves every asset first. A paced
        page per write: a dropped link or a Stash migration can bring thousands."""
        named = await self._name_of(collection_id)
        # One moment for the whole drop.
        now = int(time.time())
        # One act for the whole drop, each page adding the files it wrote.
        acts: dict[str, str] = {}
        written = 0
        wanted = list(asset_ids)
        pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            landed, held_ms = await self._add_page(collection_id, page, now, actor, named, acts)
            written += landed
            pacer.held(held_ms)
            if start < len(wanted):
                await asyncio.sleep(pacer.pause)
        return written

    async def _add_page(
        self,
        collection_id: str,
        asset_ids: Sequence[str],
        now: int,
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[int, float]:
        """One write of `add`: the rows, the files that landed added to the drop's one act, the
        stamps. Answers how many landed and how long it held the writer."""
        async with self._db.write() as connection:
            began = time.monotonic()
            landed, told = await self._add_rows(
                connection, collection_id, asset_ids, now, actor, named, acts
            )
            announce(told, About.LIBRARY)
        return landed, (time.monotonic() - began) * 1000

    async def _add_rows(
        self,
        connection: Connection,
        collection_id: str,
        asset_ids: Sequence[str],
        now: int,
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[int, Audience]:
        """The rows of one page, the files that landed added to the drop's one act (`acts`), the
        stamps; how many landed and who to tell."""
        landed: list[str] = []
        for asset_id in asset_ids:
            cursor = await connection.execute(_ADD_ITEM, (collection_id, asset_id, now))
            if cursor.rowcount > 0:
                # Only a row that landed is an act; this event is the only record of when.
                landed.append(asset_id)
        if not landed:
            return 0, NOBODY
        acts[collection_id] = await _pressed(
            connection, actor, "linked", landed, collection_id, named, acts
        )
        # What it holds decides what somebody may see, so a change rings visibility.
        moved = await bump_stamps_for_object(connection, ObjectType.COLLECTION, collection_id)
        return len(landed), _and_the_actor(moved, actor)

    async def remove(self, collection_id: str, asset_ids: Sequence[str], *, actor: Actor) -> int:
        """Take items out, and drop the cover if it went with them; a paced page per write."""
        named = await self._name_of(collection_id)
        acts: dict[str, str] = {}
        removed = 0
        wanted = list(asset_ids)
        pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            gone, held_ms = await self._remove_page(collection_id, page, actor, named, acts)
            removed += gone
            pacer.held(held_ms)
            if start < len(wanted):
                await asyncio.sleep(pacer.pause)
        return removed

    async def _remove_page(
        self,
        collection_id: str,
        asset_ids: Sequence[str],
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[int, float]:
        """One write of `remove`: the rows, the files that went added to the press's one act, the
        cover, the stamps. Answers how many went and how long it held the writer."""
        async with self._db.write() as connection:
            began = time.monotonic()
            gone, told = await self._remove_rows(
                connection, collection_id, asset_ids, actor, named, acts
            )
            announce(told, About.LIBRARY)
        return gone, (time.monotonic() - began) * 1000

    async def _remove_rows(
        self,
        connection: Connection,
        collection_id: str,
        asset_ids: Sequence[str],
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[int, Audience]:
        """The rows of one page, the files that went added to the press's one act (`acts`), the
        cover, the stamps; how many went and who to tell."""
        removed = 0
        gone: list[str] = []
        for asset_id in asset_ids:
            cursor = await connection.execute(_REMOVE_ITEM, (collection_id, asset_id))
            if not cursor.rowcount or cursor.rowcount <= 0:
                continue
            removed += cursor.rowcount
            gone.append(asset_id)
        if not removed:
            return 0, NOBODY
        # The membership rows are deleted, so this act is what remembers they were there.
        acts[collection_id] = await _pressed(
            connection, actor, "unlinked", gone, collection_id, named, acts
        )
        await connection.execute(_DROP_STALE_COVER, (collection_id, collection_id))
        # Taking a file out of a shared collection ends a user's access to it.
        moved = await bump_stamps_for_object(connection, ObjectType.COLLECTION, collection_id)
        return removed, _and_the_actor(moved, actor)


async def _pressed(
    connection: Connection,
    actor: Actor,
    verb: str,
    files: Sequence[str],
    collection_id: str,
    named: str | None,
    acts: Mapping[str, str],
) -> str:
    """The press's one act with this page's files on it, by its id."""
    return await record_press(
        connection,
        actor=actor,
        verb=verb,
        files=files,
        object=Object(kind="collection", id=collection_id, name=named),
        into=acts.get(collection_id),
    )


SERVICE: Part[CollectionService] = Part("collections")
