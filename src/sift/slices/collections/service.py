# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access import (
    ObjectType,
    Repository,
    Viewer,
    bump_stamps_for_object,
    visibility_hiding,
)
from sift.kernel.access.entity_facets import tag_seen, tag_seen_binds
from sift.kernel.access.filter_parts import guest_shelf
from sift.kernel.access.kept_counts import CountsOf, kept_counts
from sift.kernel.access.stamps import restricted_for
from sift.kernel.audience import NOBODY, Audience
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce, announce_taken, telling
from sift.kernel.content.entity_state import opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover, chosen_from_row, cover_change
from sift.kernel.db import Connection, Database, Row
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

PAGE_FIRST = PRESS_FIRST_PAGE
PAGE_MOST = PRESS_MOST_PAGE


def _and_the_actor(told: Audience, actor: Actor) -> Audience:
    if actor.kind == ACTOR_USER and actor.id:
        return told | Audience.of_user(actor.id)
    return told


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


_INSERT_COLLECTION = """
INSERT INTO collections
  (id, name, name_sort, cover_asset_id, owner_id, created_at, created_by_kind,
   created_by_user_id)
VALUES (?, ?, ?, NULL, ?, ?, 'user', ?)
RETURNING *
"""

_RENAME_COLLECTION = "UPDATE collections SET name = ?, name_sort = ? WHERE id = ? RETURNING *"

_SET_VAULT = """
INSERT INTO collection_user_state (collection_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(collection_id, user_id) DO UPDATE SET
    hidden     = excluded.hidden,
    hidden_at  = excluded.hidden_at,
    updated_at = excluded.updated_at
"""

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

_CHOSEN_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM collections WHERE id = ?"
)

_SET_COVER = (
    "UPDATE collections SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL WHERE id = ? RETURNING *"
)

_DELETE_COLLECTION = "DELETE FROM collections WHERE id = ? RETURNING id"

_COLLECTION_NAME = "SELECT name FROM collections WHERE id = ?"


def _opinion_of(row: Row) -> tuple[bool, int | None]:
    return bool(row["favorite"]), (None if row["rating"] is None else int(row["rating"]))


_ADD_ITEM = """
INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, ?)
ON CONFLICT DO NOTHING
"""

_REMOVE_ITEM = "DELETE FROM collection_items WHERE collection_id = ? AND asset_id = ?"

_DROP_STALE_COVER = """
UPDATE collections SET cover_asset_id = NULL
 WHERE id = ?
   AND cover_asset_id IS NOT NULL
   AND cover_asset_id NOT IN (SELECT asset_id FROM collection_items WHERE collection_id = ?)
"""

_ITEMS = "SELECT asset_id FROM collection_items WHERE collection_id = ? ORDER BY asset_id"

_HOLDS_ITEM = "SELECT 1 FROM collection_items WHERE collection_id = ? AND asset_id = ?"

_SHOWN_TO = splice(
    """
SELECT u.id FROM users u
 WHERE u.role <> 'admin'
   AND (u.id = (SELECT c.owner_id FROM collections c WHERE c.id = :collection)
        OR (NOT {{GUEST_SHELF}}
            AND EXISTS (SELECT 1 FROM {{KEPT}} e
                         WHERE e.user_id = u.id AND e.kind = 'collection'
                           AND e.object_id = :collection AND e.permitted > 0)))
""",
    GUEST_SHELF=guest_shelf(":collection"),
    KEPT=kept_counts(
        CountsOf.THING, "permitted", reader="u.id", kind="'collection'", object_id=":collection"
    ),
)


def shown_to(collection_id: str) -> Callable[[Connection], Awaitable[Audience]]:

    async def resolve(connection: Connection) -> Audience:
        rows = await connection.execute_fetchall(_SHOWN_TO, {"collection": collection_id})
        return Audience.of(rows).widened_to_admins()

    return resolve


class CollectionService:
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
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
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
        now = self._now()
        async with visibility_hiding.pressed(
            self._db, viewer.id, "collection", collection_id, hidden=vault
        ) as connection:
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

    async def tags_of(self, collection_id: str, viewer: Viewer | None = None) -> list[Row]:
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
        return await self._db.fetch_one(_HOLDS_ITEM, (collection_id, asset_id)) is not None

    async def chosen_cover(self, collection_id: str) -> ChosenCover:
        row = await self._db.fetch_one(_CHOSEN_COVER, (collection_id,))
        if row is None:  # pragma: no cover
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
        async with telling(self._db, shown_to(collection_id), About.LIBRARY) as connection:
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
        await self._access.forget_object(ObjectType.COLLECTION, collection_id)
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
        log.info("collections.deleted", collection_id=collection_id)
        return held

    async def _name_of(self, collection_id: str) -> str | None:
        row = await self._db.fetch_one(_COLLECTION_NAME, (collection_id,))
        return None if row is None else str(row["name"])

    async def members(self, collection_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ITEMS, (collection_id,))
        return [str(row["asset_id"]) for row in rows]

    async def add(
        self,
        collection_id: str,
        asset_ids: Sequence[str],
        *,
        actor: Actor,
        landed: list[str] | None = None,
        acts: dict[str, str] | None = None,
    ) -> int:
        named = await self._name_of(collection_id)
        now = int(time.time())
        acts = {} if acts is None else acts
        written = 0
        wanted = list(asset_ids)
        pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            new, held_ms = await self._add_page(collection_id, page, now, actor, named, acts)
            written += len(new)
            if landed is not None:
                landed.extend(new)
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
    ) -> tuple[list[str], float]:
        async with self._db.write() as connection:
            began = time.monotonic()
            landed, told = await self._add_rows(
                connection, collection_id, asset_ids, now, actor, named, acts
            )
            announce(told, About.LIBRARY)
            if landed and (
                kept := await restricted_for(connection, ObjectType.COLLECTION, collection_id)
            ):
                announce_taken(kept)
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
    ) -> tuple[list[str], Audience]:
        landed: list[str] = []
        for asset_id in asset_ids:
            cursor = await connection.execute(_ADD_ITEM, (collection_id, asset_id, now))
            if cursor.rowcount > 0:
                landed.append(asset_id)
        if not landed:
            return [], NOBODY
        acts[collection_id] = await _pressed(
            connection, actor, "linked", landed, collection_id, named, acts
        )
        moved = await bump_stamps_for_object(connection, ObjectType.COLLECTION, collection_id)
        return landed, _and_the_actor(moved, actor)

    async def remove(
        self,
        collection_id: str,
        asset_ids: Sequence[str],
        *,
        actor: Actor,
        gone: list[str] | None = None,
        acts: dict[str, str] | None = None,
    ) -> int:
        named = await self._name_of(collection_id)
        acts = {} if acts is None else acts
        removed = 0
        wanted = list(asset_ids)
        pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            went, held_ms = await self._remove_page(collection_id, page, actor, named, acts)
            removed += len(went)
            if gone is not None:
                gone.extend(went)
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
    ) -> tuple[list[str], float]:
        async with self._db.write() as connection:
            began = time.monotonic()
            gone, told = await self._remove_rows(
                connection, collection_id, asset_ids, actor, named, acts
            )
            announce_taken(told)
        return gone, (time.monotonic() - began) * 1000

    async def _remove_rows(
        self,
        connection: Connection,
        collection_id: str,
        asset_ids: Sequence[str],
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[list[str], Audience]:
        gone: list[str] = []
        for asset_id in asset_ids:
            cursor = await connection.execute(_REMOVE_ITEM, (collection_id, asset_id))
            if cursor.rowcount > 0:
                gone.append(asset_id)
        if not gone:
            return [], NOBODY
        acts[collection_id] = await _pressed(
            connection, actor, "unlinked", gone, collection_id, named, acts
        )
        await connection.execute(_DROP_STALE_COVER, (collection_id, collection_id))
        moved = await bump_stamps_for_object(connection, ObjectType.COLLECTION, collection_id)
        return gone, _and_the_actor(moved, actor)


async def _pressed(
    connection: Connection,
    actor: Actor,
    verb: str,
    files: Sequence[str],
    collection_id: str,
    named: str | None,
    acts: Mapping[str, str],
) -> str:
    return await record_press(
        connection,
        actor=actor,
        verb=verb,
        files=files,
        object=Object(kind="collection", id=collection_id, name=named),
        into=acts.get(collection_id),
    )


SERVICE: Part[CollectionService] = Part("collections")
