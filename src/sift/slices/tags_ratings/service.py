# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access import (
    ENTITY_SORT_SEEN,
    NO_FILTER,
    NO_NARROWING,
    AssetFilter,
    EntityNarrowing,
    Made,
    ObjectType,
    Repository,
    TagPage,
    Viewer,
    bump_stamps_for_object,
    by_user,
    visibility_hiding,
)
from sift.kernel.access.made_person import PutOn, record_put_on
from sift.kernel.access.repository.walls import shown
from sift.kernel.access.stamps import restricted_for
from sift.kernel.access.tag_tree import TAGS_ABOVE
from sift.kernel.audience import EVERY_ADMIN, EVERY_VIEW, NOBODY, Audience
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import (
    About,
    announce,
    announce_taken,
    telling,
    who_may_see_this_thing,
    whoever_sees,
    whoever_sees_once_named,
)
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
from sift.kernel.ledger import (
    ACTOR_USER,
    Actor,
    Object,
    record_event,
    record_press,
    rename_to_take_back,
    taken_back,
)
from sift.kernel.log import get_logger
from sift.kernel.refused import Answered
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import Subject
from sift.kernel.wiring import Part

log = get_logger(__name__)

ASSIGN_FIRST_PAGE = PRESS_FIRST_PAGE
ASSIGN_MOST_PAGE = PRESS_MOST_PAGE


def _and_the_actor(told: Audience, actor: Actor) -> Audience:
    if actor.kind == ACTOR_USER and actor.id:
        return told | Audience.of_user(actor.id)
    return told


class TagLoop(Answered):
    status = 422
    says = "A Tag can't belong to itself, or to a Tag that belongs to it. Choose a different Tag."


class DuplicateTag(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Opinion:
    favorite: bool
    rating: int | None


def _opinion(row: Row) -> Opinion:
    return Opinion(
        favorite=bool(row["favorite"]),
        rating=None if row["rating"] is None else int(row["rating"]),
    )


@dataclass(frozen=True, slots=True)
class Tag:
    id: str
    name: str
    created_at: int
    vault: bool = False
    keep_local: bool = False
    keep_from_swaps: bool = False


def tag_from_row(row: Row) -> Tag:
    return Tag(
        id=row["id"],
        name=row["name"],
        created_at=int(row["created_at"]),
        vault=bool(row["vault"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
    )


def _unscoped_tag(row: Row) -> Tag:
    return Tag(
        id=row["id"],
        name=row["name"],
        created_at=int(row["created_at"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
    )


_INSERT_TAG = """
INSERT INTO tags
  (id, name, name_sort, created_at, created_by_kind, created_by_via, created_by_user_id)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT DO NOTHING
RETURNING *
"""

_UPDATE_TAG = "UPDATE OR IGNORE tags SET name = ?, name_sort = ? WHERE id = ? RETURNING *"

_CHOSEN_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM tags WHERE id = ?"
)

_SET_TAG_COVER = (
    "UPDATE tags SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL"
    " WHERE id = ? RETURNING id, name"
)

_SET_TAG_RECORD = "UPDATE tags SET description = ?, category = ? WHERE id = ?"
_INSERT_TAG_ALIAS = (
    "INSERT OR IGNORE INTO tag_aliases (id, tag_id, alias, alias_sort, added_at)"
    " VALUES (?, ?, ?, ?, ?)"
)
_CLEAR_TAG_ALIASES = "DELETE FROM tag_aliases WHERE tag_id = ?"

_TAG_ALIAS_MOMENTS = "SELECT alias, added_at FROM tag_aliases WHERE tag_id = ?"
_TAG_ALIASES = (
    "SELECT alias FROM tag_aliases WHERE tag_id = ? ORDER BY COALESCE(alias_sort, alias), id"
)
_TAG_RECORD = "SELECT description, category FROM tags WHERE id = ?"

_TAG_PARENT = splice(
    """
SELECT parent.id AS id, parent.name AS name
  FROM tags child JOIN tags parent ON parent.id = child.parent_id
 WHERE child.id = :tag AND {{SHOWN}}
""",
    SHOWN=shown("tag", "parent"),
)
_SET_TAG_PARENT = "UPDATE tags SET parent_id = ? WHERE id = ?"
_TAG_ID_NAMED = "SELECT id FROM tags WHERE name = ?"

_SET_TAG_VAULT = """
INSERT INTO tag_user_state (tag_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(tag_id, user_id) DO UPDATE SET
    hidden     = excluded.hidden,
    hidden_at  = excluded.hidden_at,
    updated_at = excluded.updated_at
"""

_SET_TAG_FAVORITE = """
INSERT INTO tag_user_state (tag_id, user_id, favorite, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(tag_id, user_id) DO UPDATE SET
    favorite   = excluded.favorite,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""

_SET_TAG_RATING = """
INSERT INTO tag_user_state (tag_id, user_id, rating, updated_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(tag_id, user_id) DO UPDATE SET
    rating     = excluded.rating,
    updated_at = excluded.updated_at
RETURNING favorite, rating
"""

_DELETE_TAG = "DELETE FROM tags WHERE id = ? RETURNING id"

_TAG_NAME = "SELECT name FROM tags WHERE id = ?"

_TAG_BY_ID = """
SELECT t.*, COALESCE(h.hidden, 0) AS vault
  FROM tags t
  LEFT JOIN tag_user_state h ON h.tag_id = t.id AND h.user_id = ?
 WHERE t.id = ?
"""

_ASSIGN = (
    "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id, source, decided_at, box_id)"
    " VALUES (?, ?, ?, ?, ?)"
)

_UNASSIGN = "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?"

_TAGS_OF_ASSET = """
SELECT t.*, COALESCE(h.hidden, 0) AS vault
  FROM tags t
  JOIN asset_tags at ON at.tag_id = t.id
  LEFT JOIN tag_user_state h ON h.tag_id = t.id AND h.user_id = ?
 WHERE at.asset_id = ?
 ORDER BY COALESCE(t.name_sort, t.name) ASC, t.id ASC
"""

_ASSETS_WITH_TAG = "SELECT asset_id FROM asset_tags WHERE tag_id = ?"


class TagService:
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

    @property
    def database(self) -> Database:
        return self._db

    def _now(self) -> int:
        return int(self._clock())

    async def list_tags(
        self,
        viewer: Viewer,
        prefix: str = "",
        *,
        limit: int = 50,
        offset: int = 0,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> TagPage:
        return await self._access.list_tags(
            viewer,
            prefix,
            limit=limit,
            offset=offset,
            anywhere=anywhere,
            sort=sort,
            asset_filter=asset_filter,
            narrowing=narrowing,
            count_narrowed=count_narrowed,
        )

    async def create(self, name: str, *, made: Made) -> Tag:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT_TAG,
                    (
                        new_id(),
                        name,
                        sort_key(name),
                        self._now(),
                        made.kind,
                        made.via,
                        made.user_id,
                    ),
                )
            )
        if not rows:
            raise DuplicateTag(name)
        return _unscoped_tag(rows[0])

    async def tag_for_a_press(
        self, viewer: Viewer, name: str, *, make: bool
    ) -> tuple[Tag | None, bool]:
        found = await self._db.fetch_one(_TAG_ID_NAMED, (name,))
        if found is not None and (tag := await self.get(viewer, str(found["id"]))) is not None:
            return tag, False
        if not make:
            return None, False
        return await self.create(name, made=by_user(viewer.id)), True

    async def update(self, viewer: Viewer, tag_id: str, name: str) -> Tag | None:
        was = await self.get(viewer, tag_id)
        async with telling(self._db, whoever_sees("tag", tag_id), About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(_UPDATE_TAG, (name, sort_key(name), tag_id))
            )
            if rows and was is not None and was.name != name:
                await record_event(
                    connection,
                    actor=Actor.user(viewer.id),
                    verb="renamed",
                    subject=Subject(kind="tag", id=tag_id, name=name),
                    payload=json.dumps({"before": was.name}),
                )
        if rows:
            return await self.get(viewer, tag_id)
        if await self.get(viewer, tag_id) is None:
            return None
        raise DuplicateTag(name)

    async def rename_back(self, event_id: str) -> str | None:
        named: list[str] = []
        async with telling(
            self._db, whoever_sees_once_named("tag", named), About.LIBRARY
        ) as connection:
            renamed = await rename_to_take_back(connection, "tag", event_id)
            if renamed is None:
                return None
            named.append(renamed.subject_id)
            rows = list(
                await connection.execute_fetchall(
                    _UPDATE_TAG, (renamed.before, sort_key(renamed.before), renamed.subject_id)
                )
            )
            if not rows:
                raise DuplicateTag(renamed.before)
            await taken_back(connection, event_id)
        return renamed.subject_id

    async def record_of(self, tag_id: str, viewer: Viewer | None = None) -> dict[str, object]:
        row = await self._db.fetch_one(_TAG_RECORD, (tag_id,))
        if row is None:
            return {}
        record: dict[str, object] = {}
        if row["description"]:
            record["description"] = str(row["description"])
        if row["category"]:
            record["category"] = str(row["category"])
        aliases = [str(one["alias"]) for one in await self._db.fetch_all(_TAG_ALIASES, (tag_id,))]
        if aliases:
            record["aliases"] = aliases
        admin = viewer is None or viewer.is_admin
        parent = await self._db.fetch_one(
            _TAG_PARENT,
            {
                "tag": tag_id,
                "is_admin": int(admin),
                "viewer": None if viewer is None else viewer.id,
            },
        )
        if parent is not None:
            record["parent"] = str(parent["name"])
            record["parent_id"] = str(parent["id"])
        return record

    async def set_record(
        self,
        tag_id: str,
        *,
        description: str | None,
        category: str | None,
        aliases: Sequence[str],
        parent: str | None,
        actor: Actor,
    ) -> None:
        name = await self._name_of(tag_id)
        before = await self.record_of(tag_id)
        wanted = (parent or "").strip()
        parent_id = await self._parent_named(tag_id, wanted, actor=actor) if wanted else None
        held = await self._alias_moments(tag_id)
        words = [one for one in dict.fromkeys(one.strip() for one in aliases) if one]
        held_words = before.get("aliases")
        after: dict[str, object] = {
            "description": (description or "").strip() or None,
            "category": (category or "").strip() or None,
            "aliases": words,
            "parent": wanted or None,
        }
        moved = {
            "description": after["description"] != before.get("description"),
            "category": after["category"] != before.get("category"),
            "aliases": sorted(words) != sorted(held_words if isinstance(held_words, list) else []),
            "parent": parent_id != before.get("parent_id"),
        }
        changed = {key: value for key, value in after.items() if moved[key]}
        if "description" in changed:
            changed["description"] = 1
        told = EVERY_VIEW if moved["parent"] else whoever_sees("tag", tag_id)
        async with telling(self._db, told, About.LIBRARY) as connection:
            await self._write_record(
                connection, tag_id, description, category, aliases, held=held, now=self._now()
            )
            await connection.execute(_SET_TAG_PARENT, (parent_id, tag_id))
            if changed:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="tag", id=tag_id, name=name),
                    payload=json.dumps(changed),
                )

    async def _parent_named(self, tag_id: str, wanted: str, *, actor: Actor) -> str:
        found = await self._db.fetch_one(_TAG_ID_NAMED, (wanted,))
        if found is None:
            try:
                made = await self.create(
                    wanted, made=by_user(actor.id if actor.kind == ACTOR_USER else None)
                )
            except DuplicateTag:
                found = await self._db.fetch_one(_TAG_ID_NAMED, (wanted,))
                if found is None:  # pragma: no cover
                    raise
            else:
                return made.id
        parent_id = str(found["id"])
        if parent_id == tag_id or await self.is_under(parent_id, tag_id):
            raise TagLoop(wanted)
        return parent_id

    async def refuse_a_loop(self, tag_id: str, wanted: str) -> None:
        found = await self._db.fetch_one(_TAG_ID_NAMED, (wanted.strip(),))
        if found is None:
            return
        parent_id = str(found["id"])
        if parent_id == tag_id or await self.is_under(parent_id, tag_id):
            raise TagLoop(wanted)

    async def is_under(self, tag_id: str, ancestor_id: str) -> bool:
        above = await self._db.fetch_all(TAGS_ABOVE, (tag_id,))
        return any(str(row["id"]) == ancestor_id for row in above)

    async def merge_enriched_record(
        self,
        tag_id: str,
        *,
        description: str | None,
        category: str | None,
        aliases: Sequence[str],
    ) -> None:
        held = await self._alias_moments(tag_id)
        async with telling(self._db, whoever_sees("tag", tag_id), About.LIBRARY) as connection:
            await self._write_record(
                connection, tag_id, description, category, aliases, held=held, now=self._now()
            )

    async def _alias_moments(self, tag_id: str) -> dict[str, object]:
        return {
            str(row["alias"]).casefold(): row["added_at"]
            for row in await self._db.fetch_all(_TAG_ALIAS_MOMENTS, (tag_id,))
        }

    @staticmethod
    async def _write_record(
        connection: Connection,
        tag_id: str,
        description: str | None,
        category: str | None,
        aliases: Sequence[str],
        *,
        held: Mapping[str, object],
        now: int,
    ) -> None:
        await connection.execute(
            _SET_TAG_RECORD,
            ((description or "").strip() or None, (category or "").strip() or None, tag_id),
        )
        await connection.execute(_CLEAR_TAG_ALIASES, (tag_id,))
        for alias in dict.fromkeys(one.strip() for one in aliases):
            if alias:
                await connection.execute(
                    _INSERT_TAG_ALIAS,
                    (
                        new_id(),
                        tag_id,
                        alias,
                        sort_key(alias),
                        held.get(alias.casefold(), now) or now,
                    ),
                )

    async def chosen_cover(self, tag_id: str) -> ChosenCover:
        row = await self._db.fetch_one(_CHOSEN_COVER, (tag_id,))
        if row is None:  # pragma: no cover
            return ChosenCover()
        return chosen_from_row(row)

    async def set_cover(
        self,
        tag_id: str,
        asset_id: str | None,
        at_ms: int | None = None,
        upload_id: str | None = None,
        *,
        actor: Actor,
        frame: CoverFrame | None = None,
        box: Object | None = None,
    ) -> bool:
        async with telling(self._db, whoever_sees("tag", tag_id), About.LIBRARY) as connection:
            was = list(await connection.execute_fetchall(_CHOSEN_COVER, (tag_id,)))
            change = cover_change(
                chosen_from_row(was[0]) if was else ChosenCover(),
                asset_id=asset_id,
                at_ms=at_ms,
                upload_id=upload_id,
                frame=frame,
                box=box,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_TAG_COVER,
                    (asset_id, at_ms, upload_id, change.frame, change.cleared_at, tag_id),
                )
            )
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="tag", id=tag_id, name=str(rows[0]["name"])),
                    object=change.object,
                    payload=change.payload,
                )
        return bool(rows)

    async def set_vault(self, viewer: Viewer, tag_id: str, *, vault: bool) -> Tag | None:
        existing = await self.get(viewer, tag_id)
        if existing is None:
            return None
        now = self._now()
        async with visibility_hiding.pressed(
            self._db, viewer.id, "tag", tag_id, hidden=vault
        ) as connection:
            before = await opinion_before(
                connection,
                subject_kind="tag",
                subject_id=tag_id,
                user_id=viewer.id,
                kind=OpinionKind.HIDE,
            )
            await connection.execute(
                _SET_TAG_VAULT, (tag_id, viewer.id, int(vault), now if vault else None, now)
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="tag",
                subject_id=tag_id,
                kind=OpinionKind.HIDE,
                before=before,
                after=int(vault),
                at=now,
            )
            announce(await bump_cache_stamp(connection, viewer.id), About.LIBRARY)
        return replace(existing, vault=vault)

    async def set_favorite(self, viewer: Viewer, tag_id: str, *, favorite: bool) -> Opinion | None:
        if not await self.shown(viewer, tag_id):
            return None
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind="tag",
                subject_id=tag_id,
                user_id=viewer.id,
                kind=OpinionKind.FAVORITE,
            )
            rows = list(
                await connection.execute_fetchall(
                    _SET_TAG_FAVORITE, (tag_id, viewer.id, int(favorite), now)
                )
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="tag",
                subject_id=tag_id,
                kind=OpinionKind.FAVORITE,
                before=before,
                after=int(favorite),
                at=now,
            )
        return _opinion(rows[0])

    async def set_rating(
        self, viewer: Viewer, tag_id: str, *, rating: int | None
    ) -> Opinion | None:
        if not await self.shown(viewer, tag_id):
            return None
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind="tag",
                subject_id=tag_id,
                user_id=viewer.id,
                kind=OpinionKind.RATING,
            )
            rows = list(
                await connection.execute_fetchall(_SET_TAG_RATING, (tag_id, viewer.id, rating, now))
            )
            await record_opinion(
                connection,
                user_id=viewer.id,
                subject_kind="tag",
                subject_id=tag_id,
                kind=OpinionKind.RATING,
                before=before,
                after=rating,
                at=now,
            )
        return _opinion(rows[0])

    async def delete(self, tag_id: str, *, actor: Actor) -> bool:
        await self._access.forget_object(ObjectType.TAG, tag_id)
        was_called = await self._name_of(tag_id)
        async with self._db.write() as connection:
            rows = list(await connection.execute_fetchall(_DELETE_TAG, (tag_id,)))
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="deleted",
                    subject=Subject(kind="tag", id=tag_id, name=was_called),
                )
                announce(await who_may_see_this_thing(connection, "tag", tag_id), About.LIBRARY)
        deleted = bool(rows)
        if deleted:
            log.info("tags.deleted", tag_id=tag_id)
        return deleted

    async def _name_of(self, tag_id: str) -> str | None:
        row = await self._db.fetch_one(_TAG_NAME, (tag_id,))
        return None if row is None else str(row["name"])

    async def _names_of(self, tag_ids: Sequence[str]) -> dict[str, str]:
        found: dict[str, str] = {}
        for tag_id in dict.fromkeys(tag_ids):
            name = await self._name_of(tag_id)
            if name is not None:
                found[tag_id] = name
        return found

    async def shown(self, viewer: Viewer, tag_id: str) -> bool:
        return await self._access.visible_tag(viewer, tag_id) is not None

    async def get(self, viewer: Viewer, tag_id: str) -> Tag | None:
        if not await self.shown(viewer, tag_id):
            return None
        row = await self._db.fetch_one(_TAG_BY_ID, (viewer.id, tag_id))
        return tag_from_row(row) if row else None

    async def tags_of(self, viewer: Viewer, asset_id: str) -> list[Tag]:
        rows = await self._db.fetch_all(_TAGS_OF_ASSET, (viewer.id, asset_id))
        return [tag_from_row(row) for row in rows]

    async def assets_with(self, tag_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ASSETS_WITH_TAG, (tag_id,))
        return [str(row["asset_id"]) for row in rows]

    async def assign(
        self,
        asset_ids: Sequence[str],
        tag_ids: Sequence[str],
        *,
        add: bool,
        source: str | None = None,
        box_id: str | None = None,
        actor: Actor,
        landed: list[str] | None = None,
        acts: dict[str, str] | None = None,
        press: PutOn | None = None,
    ) -> int:
        decided_at = self._now() if press is None else press.at
        named = await self._names_of(tag_ids)
        acts = {} if acts is None else acts
        written = 0
        wanted = list(asset_ids)
        pacer = PagePacer(ASSIGN_FIRST_PAGE, most=ASSIGN_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            async with self._db.write() as connection:
                began = time.monotonic()
                changed, told, kept = await _assign_page(
                    connection,
                    page,
                    tag_ids,
                    add=add,
                    source=source,
                    box_id=box_id,
                    decided_at=decided_at,
                    named=named,
                    actor=actor,
                    acts=acts,
                    press=press,
                )
                if add and source is not None:
                    announce(told, About.LIBRARY)
                    if kept:
                        announce_taken(kept)
                else:
                    announce_taken(told)
            written += len(changed)
            if landed is not None:
                landed.extend(changed)
            pacer.held((time.monotonic() - began) * 1000)
            if start < len(wanted):
                await asyncio.sleep(pacer.pause)
        return written


async def _assign_page(
    connection: Connection,
    asset_ids: Sequence[str],
    tag_ids: Sequence[str],
    *,
    add: bool,
    source: str | None,
    box_id: str | None,
    decided_at: int,
    named: Mapping[str, str],
    actor: Actor,
    acts: dict[str, str],
    press: PutOn | None = None,
) -> tuple[list[str], Audience, Audience]:
    statement = _ASSIGN if add else _UNASSIGN
    moved: set[str] = set()
    pairs: list[tuple[str, str]] = []
    for asset_id in asset_ids:
        for tag_id in tag_ids:
            bound = (asset_id, tag_id, source, decided_at, box_id) if add else (asset_id, tag_id)
            cursor = await connection.execute(statement, bound)
            if cursor.rowcount > 0:
                moved.add(tag_id)
                pairs.append((asset_id, tag_id))
    for tag_id in tag_ids:
        files = [asset_id for asset_id, moved_tag in pairs if moved_tag == tag_id]
        tag = Object(kind="tag", id=tag_id, name=named.get(tag_id))
        if files and press is not None:
            await record_put_on(connection, press, actor=actor, thing=tag, files=files)
        elif files:
            acts[tag_id] = await record_press(
                connection,
                actor=actor,
                verb="linked" if add else "unlinked",
                files=files,
                object=tag,
                into=acts.get(tag_id),
            )
    told = kept = NOBODY
    for tag_id in sorted(moved):
        told |= await bump_stamps_for_object(connection, ObjectType.TAG, tag_id)
        if add:
            kept |= await restricted_for(connection, ObjectType.TAG, tag_id)
    return [asset_id for asset_id, _tag in pairs], _and_the_actor(told, actor), kept


SERVICE: Part[TagService] = Part("tags")
