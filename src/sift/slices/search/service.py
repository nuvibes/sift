# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from starlette.datastructures import QueryParams

from sift.kernel.access import (
    ENTITY_FACETS,
    AssetFilter,
    Repository,
    Viewer,
)
from sift.kernel.access.media_filters import Field
from sift.kernel.audience import Audience
from sift.kernel.changes import About, telling
from sift.kernel.client import UNKNOWN, Client
from sift.kernel.db import Connection, Database
from sift.kernel.http import IN_WORDS
from sift.kernel.ids import is_id, new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.refused import Answered
from sift.kernel.use_history import register_clearing
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.kernel.wire import PastThe
from sift.kernel.wiring import Part
from sift.slices.search.filters import FilterCompiler
from sift.slices.search.jobs import catch_up_if_behind
from sift.slices.search.stored import (
    Noted,
    as_kept,
    as_shown,
    names_only_gone,
    wall_names_only_gone,
)
from sift.slices.search.suggestions import MAX_BAND as MAX_BAND
from sift.slices.search.suggestions import MAX_SUGGESTIONS as MAX_SUGGESTIONS
from sift.slices.search.suggestions import Suggestion as Suggestion
from sift.slices.search.suggestions import SuggestionsMixin


class NameTaken(Answered):
    status = 409
    headers = IN_WORDS

    def told(self) -> str:
        return f'You already have a saved filter called "{self}".'


class TooMany(Answered):
    status = 409
    headers = IN_WORDS


class NotToSave(Answered, ValueError):
    status = 422


MAX_HISTORY = 50

MAX_SAVED_SEARCHES = 200

_REMEMBER = """
INSERT INTO search_history (id, user_id, kind, subject, label, created_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(user_id, kind, subject) DO UPDATE SET id = excluded.id,
  label = excluded.label,
  created_at = excluded.created_at
"""

_RECORD_EVENT = """
INSERT INTO search_events
  (id, user_id, kind, subject, results, opened_id, at, device_id, client_kind)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_LATEST_EVENT = """
SELECT id FROM search_events
 WHERE user_id = ? AND kind = ? AND subject = ?
 ORDER BY id DESC
 LIMIT 1
"""

_RECORD_OPEN = """
INSERT INTO search_opens (id, user_id, event_id, subject, asset_id, at, device_id, client_kind)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""

_RECENT = """
SELECT kind, subject, label FROM search_history
 WHERE user_id = :viewer AND label LIKE :like ESCAPE '\\'
 ORDER BY id DESC
 LIMIT :limit
"""

_FORGET_ALL = "DELETE FROM search_history WHERE user_id = ?"

_FORGET_ONE = "DELETE FROM search_history WHERE user_id = ? AND subject = ?"

_FORGET_EVENTS_ALL = (
    "DELETE FROM search_opens WHERE user_id = ?",
    "DELETE FROM search_events WHERE user_id = ?",
)
_FORGET_EVENTS_ONE = (
    "DELETE FROM search_opens WHERE user_id = ? AND subject = ?",
    "DELETE FROM search_events WHERE user_id = ? AND subject = ?",
)

_SAVED_COUNT = """
SELECT COUNT(*) AS held,
       COALESCE(SUM(CASE WHEN kind = ? AND name = ? THEN 1 ELSE 0 END), 0) AS mine
  FROM saved_searches WHERE user_id = ?
"""

_SAVE_SEARCH = """
INSERT INTO saved_searches (id, user_id, kind, name, query, created_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(user_id, kind, name) DO UPDATE SET
  id = excluded.id,
  query = excluded.query,
  created_at = excluded.created_at
"""

_LIST_SAVED = """
SELECT id, kind, name, query, opens_wall FROM saved_searches
 WHERE user_id = :viewer
 ORDER BY id DESC
"""

_DELETE_SAVED = "DELETE FROM saved_searches WHERE user_id = ? AND id = ?"

_KIND_OF_SAVED = "SELECT kind FROM saved_searches WHERE user_id = ? AND id = ?"

_LET_GO_OF_WALL = (
    "UPDATE saved_searches SET opens_wall = NULL WHERE user_id = ? AND opens_wall = ? AND id <> ?"
)
_OPEN_WALL = "UPDATE saved_searches SET opens_wall = ? WHERE user_id = ? AND id = ?"

_HOLDING = (
    "SELECT id, user_id, kind, name, query FROM saved_searches"
    " WHERE EXISTS (SELECT 1 FROM json_each(?) WHERE instr(query, value) > 0)"
)

_DELETE_EMPTIED = "DELETE FROM saved_searches WHERE id = ? AND query = ? RETURNING id"

_RENAME_SAVED = """
UPDATE saved_searches SET name = ?
 WHERE user_id = ? AND id = ?
RETURNING id
"""

_NAME_IS_TAKEN = """
SELECT 1 FROM saved_searches
 WHERE user_id = ? AND name = ? AND id <> ?
   AND kind = (SELECT kind FROM saved_searches WHERE user_id = ? AND id = ?)
 LIMIT 1
"""

_TRIM = """
DELETE FROM search_history
 WHERE user_id = ?
   AND id NOT IN (
     SELECT id FROM search_history
      WHERE user_id = ?
      ORDER BY id DESC
      LIMIT ?
   )
"""


QUERY_KIND = "query"

_KINDS_THAT_ARE_NOT_FIELDS = frozenset({QUERY_KIND, "file"})

_NAMED_BY_ID: dict[str, Field] = {
    "people": Field.PEOPLE,
    "sites": Field.SITES,
    "platforms": Field.SITES,
    "collections": Field.COLLECTIONS,
    "photo_sets": Field.PHOTO_SETS,
    "songs": Field.SONGS,
}

_NAMED_BY_VALUE: dict[str, Field] = {"tags": Field.TAGS, "in": Field.IN}


ASSET_WALL = "asset"


FILE_WALLS = frozenset({"browse", "favorites", "hidden", "loops", "recent"})


def opens(kind: str, wall: str) -> bool:
    return wall in FILE_WALLS if kind == ASSET_WALL else wall == kind


def is_a_wall(kind: str) -> bool:
    return kind == ASSET_WALL or kind in ENTITY_FACETS


def is_rememberable(kind: str) -> bool:
    return kind in _KINDS_THAT_ARE_NOT_FIELDS or kind in set(Field)


@dataclass(frozen=True, slots=True)
class Remembered:
    kind: str
    subject: str
    label: str


@dataclass(frozen=True, slots=True)
class SavedSearch:
    id: str
    name: str
    query: str
    kind: str = "asset"
    noted: tuple[Noted, ...] = ()
    opens_wall: str | None = None


class SearchService(SuggestionsMixin):
    def __init__(
        self,
        database: Database,
        access: Repository,
        compiler: FilterCompiler,
        *,
        queue: JobQueue | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._queue = queue
        self._access = access
        self._compiler = compiler
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    async def remember_pick(
        self,
        viewer: Viewer,
        kind: str,
        subject: str,
        label: str,
        *,
        results: int | None = None,
        client: Client = UNKNOWN,
        keep_record: bool = True,
    ) -> None:
        cleaned_kind = kind.strip()
        cleaned_subject = subject.strip()
        cleaned_label = " ".join(label.split())
        if not cleaned_kind or not cleaned_subject or not cleaned_label:
            return
        spelled = _NAMED_BY_VALUE.get(cleaned_kind)
        if spelled is not None and not is_id(cleaned_subject):
            named = (await self._compiler.resolve(viewer, spelled, [cleaned_subject])).get(
                cleaned_subject, ()
            )
            if len(named) == 1:
                cleaned_subject = named[0]
        await self._keep(
            viewer,
            cleaned_kind,
            cleaned_subject,
            cleaned_label,
            results=results,
            opened_id=cleaned_subject,
            client=client,
            keep_record=keep_record,
        )

    async def _keep(
        self,
        viewer: Viewer,
        kind: str,
        subject: str,
        label: str,
        *,
        results: int | None = None,
        opened_id: str | None = None,
        client: Client = UNKNOWN,
        keep_record: bool = True,
    ) -> None:
        now = self._now()
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            await connection.execute(_REMEMBER, (new_id(), viewer.id, kind, subject, label, now))
            await connection.execute(_TRIM, (viewer.id, viewer.id, MAX_HISTORY))
            if keep_record:
                await connection.execute(
                    _RECORD_EVENT,
                    (
                        new_id(),
                        viewer.id,
                        kind,
                        subject,
                        results,
                        opened_id,
                        now,
                        client.device,
                        client.kind,
                    ),
                )

    async def remember(
        self,
        viewer: Viewer,
        query: str,
        *,
        results: int | None = None,
        client: Client = UNKNOWN,
        keep_record: bool = True,
    ) -> None:
        cleaned = " ".join(query.split())
        if not cleaned:
            return
        await self._keep(
            viewer,
            QUERY_KIND,
            cleaned,
            cleaned,
            results=results,
            client=client,
            keep_record=keep_record,
        )
        if self._queue is not None:
            await catch_up_if_behind(queue=self._queue, database=self._db)

    async def recent(
        self, viewer: Viewer, prefix: str = "", *, limit: int = MAX_HISTORY
    ) -> list[Remembered]:
        limit = max(1, min(limit, MAX_HISTORY))
        rows = await self._db.fetch_all(
            _RECENT, {"viewer": viewer.id, "like": _like(""), "limit": MAX_HISTORY}
        )
        named = await self._named_now(
            viewer,
            [
                Remembered(kind=row["kind"], subject=row["subject"], label=row["label"])
                for row in rows
            ],
        )
        folded = prefix.casefold()
        return [one for one in named if one.label.casefold().startswith(folded)][:limit]

    async def _named_now(self, viewer: Viewer, rows: list[Remembered]) -> list[Remembered]:
        wanted: dict[Field, set[str]] = {}
        for row in rows:
            spelled = _NAMED_BY_ID.get(row.kind) or _NAMED_BY_VALUE.get(row.kind)
            if spelled is not None and is_id(row.subject):
                wanted.setdefault(spelled, set()).add(row.subject)
        names = {
            spelled: await self._compiler.names_of(viewer, spelled, sorted(ids))
            for spelled, ids in wanted.items()
        }
        out: list[Remembered] = []
        for row in rows:
            spelled = _NAMED_BY_ID.get(row.kind) or _NAMED_BY_VALUE.get(row.kind)
            if spelled is None or not is_id(row.subject):
                out.append(row)
                continue
            name = names[spelled].get(row.subject)
            if name is None:
                continue
            subject = name if row.kind in _NAMED_BY_VALUE else row.subject
            out.append(Remembered(kind=row.kind, subject=subject, label=name))
        return out

    async def forget(self, viewer: Viewer, query: str | None = None) -> None:
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            if query is None:
                await clear_searches(connection, viewer.id)
                return
            subject = " ".join(query.split())
            await connection.execute(_FORGET_ONE, (viewer.id, subject))
            for statement in _FORGET_EVENTS_ONE:
                await connection.execute(statement, (viewer.id, subject))

    async def opened(
        self,
        viewer: Viewer,
        query: str,
        asset_id: str,
        *,
        client: Client = UNKNOWN,
        keep_record: bool = True,
    ) -> bool:
        cleaned = " ".join(query.split())
        if not cleaned or not keep_record or not await self._access.can_view(viewer, asset_id):
            return False
        async with self._db.write() as connection:
            found = list(
                await connection.execute_fetchall(_LATEST_EVENT, (viewer.id, QUERY_KIND, cleaned))
            )
            await connection.execute(
                _RECORD_OPEN,
                (
                    new_id(),
                    viewer.id,
                    str(found[0]["id"]) if found else None,
                    cleaned,
                    asset_id,
                    self._now(),
                    client.device,
                    client.kind,
                ),
            )
        return True

    async def save_search(
        self, viewer: Viewer, name: str, query: str, kind: str = ASSET_WALL
    ) -> None:
        cleaned_name = " ".join(name.split())
        cleaned_query = " ".join(query.split())
        cleaned_kind = kind.strip() or ASSET_WALL
        if not cleaned_name:
            raise NotToSave("a saved search needs a name")
        if cleaned_kind == ASSET_WALL:
            cleaned_query = await as_kept(self._compiler, viewer, cleaned_query)
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _SAVED_COUNT, (cleaned_kind, cleaned_name, viewer.id)
                )
            )
            held, mine = int(rows[0]["held"]), int(rows[0]["mine"])
            if not mine and held >= MAX_SAVED_SEARCHES:
                raise TooMany(
                    f"You can have up to {MAX_SAVED_SEARCHES} saved filters. Delete one to save"
                    " another."
                )
            await connection.execute(
                _SAVE_SEARCH,
                (new_id(), viewer.id, cleaned_kind, cleaned_name, cleaned_query, self._now()),
            )

    async def saved_filter(self, viewer: Viewer, saved_id: str) -> AssetFilter | None:
        for kept in await self.saved_searches(viewer):
            if kept.id == saved_id and kept.kind == ASSET_WALL:
                return await self._compiler.constrain(viewer, QueryParams(kept.query))
        return None

    async def past_the_most(self, viewer: Viewer, saved_id: str) -> tuple[str, PastThe, int] | None:
        for kept in await self.saved_searches(viewer):
            if kept.id == saved_id and kept.kind == ASSET_WALL:
                past = self._compiler.past_the_most(QueryParams(kept.query))
                return None if past is None else (kept.name, *past)
        return None

    async def saved_searches(self, viewer: Viewer) -> list[SavedSearch]:
        rows = await self._db.fetch_all(_LIST_SAVED, {"viewer": viewer.id})
        return [
            SavedSearch(
                id=row["id"],
                name=row["name"],
                query=row["query"],
                kind=str(row["kind"]),
                opens_wall=row["opens_wall"],
            )
            for row in rows
        ]

    async def names_now(self, viewer: Viewer, field_name: Field, ids: list[str]) -> dict[str, str]:
        return await self._compiler.names_of(viewer, field_name, ids)

    async def kept_filters(self, viewer: Viewer) -> list[SavedSearch]:
        shown: list[SavedSearch] = []
        for kept in await self.saved_searches(viewer):
            if kept.kind != ASSET_WALL:
                shown.append(kept)
                continue
            query, noted = await as_shown(self._compiler, viewer, kept.query)
            shown.append(
                SavedSearch(
                    id=kept.id,
                    name=kept.name,
                    query=query,
                    kind=kept.kind,
                    noted=noted,
                    opens_wall=kept.opens_wall,
                )
            )
        return shown

    async def rename_saved_search(self, viewer: Viewer, saved_id: str, name: str) -> bool:
        cleaned = " ".join(name.split())
        if not cleaned:
            raise NotToSave("a saved search needs a name")
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            taken = list(
                await connection.execute_fetchall(
                    _NAME_IS_TAKEN, (viewer.id, cleaned, saved_id, viewer.id, saved_id)
                )
            )
            if taken:
                raise NameTaken(cleaned)
            rows = list(
                await connection.execute_fetchall(_RENAME_SAVED, (cleaned, viewer.id, saved_id))
            )
        return bool(rows)

    async def open_wall_with(self, viewer: Viewer, saved_id: str, wall: str | None) -> bool:
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            rows = list(await connection.execute_fetchall(_KIND_OF_SAVED, (viewer.id, saved_id)))
            if not rows:
                return False
            if wall is not None:
                if not opens(str(rows[0]["kind"]), wall):
                    raise NotToSave(f"a saved filter of this kind can't open {wall!r}")
                await connection.execute(_LET_GO_OF_WALL, (viewer.id, wall, saved_id))
            await connection.execute(_OPEN_WALL, (wall, viewer.id, saved_id))
        return True

    async def delete_saved_search(self, viewer: Viewer, saved_id: str) -> None:
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            await connection.execute(_DELETE_SAVED, (viewer.id, saved_id))

    async def forget_gone(
        self,
        kind: SubjectKind,
        thing_id: str,
        *,
        name: str | None,
        by: Viewer,
        also: Sequence[str] = (),
    ) -> int:
        emptied: dict[str, list[tuple[str, str, str]]] = {}
        for row in await self._db.fetch_all(_HOLDING, (json.dumps([thing_id, *also]),)):
            owner = await self._access.load_viewer(str(row["user_id"]), show_hidden=True)
            if owner is None:
                continue
            wall, query = str(row["kind"]), str(row["query"])
            if not await (
                names_only_gone(self._compiler, owner, query)
                if wall == ASSET_WALL
                else wall_names_only_gone(self._compiler, owner, wall, query)
            ):
                continue
            emptied.setdefault(owner.id, []).append((str(row["id"]), str(row["name"]), query))
        went = 0
        for owner_id, rows in emptied.items():
            async with telling(self._db, Audience.of_user(owner_id), About.MINE) as connection:
                for saved_id, saved_name, query in rows:
                    if not list(
                        await connection.execute_fetchall(_DELETE_EMPTIED, (saved_id, query))
                    ):  # pragma: no cover
                        continue
                    await record_event(
                        connection,
                        actor=Actor.user(by.id),
                        verb="deleted",
                        subject=Subject(kind="saved_filter", id=saved_id),
                        object=Object(kind=kind, id=thing_id, name=name),
                        payload=json.dumps({"named": kind, "of": owner_id, "called": saved_name}),
                    )
                    went += 1
        return went


def _like(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


async def clear_searches(connection: Connection, user_id: str) -> int:
    gone = 0
    for statement in (_FORGET_ALL, *_FORGET_EVENTS_ALL):
        cursor = await connection.execute(statement, (user_id,))
        gone += int(cursor.rowcount)
    return gone


register_clearing("search", clear_searches)

SERVICE: Part[SearchService] = Part("search")
