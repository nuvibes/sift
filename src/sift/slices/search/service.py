# SPDX-License-Identifier: AGPL-3.0-or-later
"""Running a search, offering suggestions, and remembering what somebody asked for."""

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
from sift.kernel.audience import Audience
from sift.kernel.changes import About, telling
from sift.kernel.client import UNKNOWN, Client
from sift.kernel.db import Connection, Database
from sift.kernel.ids import is_id, new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.use_history import register_clearing
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.kernel.wiring import Part
from sift.slices.search.filter_fields import MAX_TERMS
from sift.slices.search.filters import Field, FilterCompiler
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


class NameTaken(Exception):
    """This user already has a saved search under that name."""


class TooMany(Exception):
    """This user is holding as many saved searches as they may."""


#: The most searches one user's dropdown remembers. A memory that grew without bound would stop
#: being a convenience and start being the query log this deliberately is not.
MAX_HISTORY = 50

#: The most saved searches one user may keep.
MAX_SAVED_SEARCHES = 200

# Re-running a search moves the row it already has rather than adding a second one, so the dropdown
# shows a query once however many times it was typed.
_REMEMBER = """
INSERT INTO search_history (id, user_id, kind, subject, label, created_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(user_id, kind, subject) DO UPDATE SET id = excluded.id,
  label = excluded.label,
  created_at = excluded.created_at
"""

# The same search, kept as a fact rather than as a row in a list. See `_CREATE_SEARCH_EVENTS`.
_RECORD_EVENT = """
INSERT INTO search_events
  (id, user_id, kind, subject, results, opened_id, at, device_id, client_kind)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

# A file opened from the wall a typed search narrowed, linked to the latest record of that search
# by this User, where there is one. See `_CREATE_SEARCH_OPENS`.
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

# By the id, not `created_at`: a corrected wall clock runs backwards, and `new_id` never does.
_RECENT = """
SELECT kind, subject, label FROM search_history
 WHERE user_id = :viewer AND label LIKE :like ESCAPE '\\'
 ORDER BY id DESC
 LIMIT :limit
"""

_FORGET_ALL = "DELETE FROM search_history WHERE user_id = ?"

# By the SUBJECT, which for a search that was typed is the query itself, so what this route
# forgets is named the way the box names it.
_FORGET_ONE = "DELETE FROM search_history WHERE user_id = ? AND subject = ?"

# FORGET TAKES THE RECORD TOO. A search forgotten from the box and still counted in Insights would
# be a Forget that forgot only the half somebody can see. The opens go with their records (the key
# cascades), and an open written where there was no record goes by its words.
_FORGET_EVENTS_ALL = (
    "DELETE FROM search_opens WHERE user_id = ?",
    "DELETE FROM search_events WHERE user_id = ?",
)
_FORGET_EVENTS_ONE = (
    "DELETE FROM search_opens WHERE user_id = ? AND subject = ?",
    "DELETE FROM search_events WHERE user_id = ? AND subject = ?",
)

#: How many this user keeps in all (the cap), and whether this wall already holds the name (a save
#: over it replaces a row rather than adding one).
_SAVED_COUNT = """
SELECT COUNT(*) AS held,
       COALESCE(SUM(CASE WHEN kind = ? AND name = ? THEN 1 ELSE 0 END), 0) AS mine
  FROM saved_searches WHERE user_id = ?
"""

# A save under a name already held replaces its query, id and time, so an edit sorts as new.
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

# One opening search per wall: the wall's other search lets go before this one takes it.
_LET_GO_OF_WALL = (
    "UPDATE saved_searches SET opens_wall = NULL WHERE user_id = ? AND opens_wall = ? AND id <> ?"
)
_OPEN_WALL = "UPDATE saved_searches SET opens_wall = ? WHERE user_id = ? AND id = ?"

# Ids are whole words no other id or name contains, as a merge relies on (`access/merged.py`).
_HOLDING = (
    "SELECT id, user_id, kind, name, query FROM saved_searches"
    " WHERE EXISTS (SELECT 1 FROM json_each(?) WHERE instr(query, value) > 0)"
)

# Only while it still says what was judged: an edit in between keeps it.
_DELETE_EMPTIED = "DELETE FROM saved_searches WHERE id = ? AND query = ? RETURNING id"

# Change a saved search's NAME and leave its query alone, which is the half saving cannot do.
# Saving under an existing name already replaces that name's query, so "update the query" is a
# save, and "keep the query, call it something else" is this.
_RENAME_SAVED = """
UPDATE saved_searches SET name = ?
 WHERE user_id = ? AND id = ?
RETURNING id
"""

# Whether this user already keeps a DIFFERENT search under the wanted name.
_NAME_IS_TAKEN = """
SELECT 1 FROM saved_searches
 WHERE user_id = ? AND name = ? AND id <> ?
   AND kind = (SELECT kind FROM saved_searches WHERE user_id = ? AND id = ?)
 LIMIT 1
"""

# Everything past the cap, for this user only. Written as "keep the newest N" rather than
# "delete the oldest one" so that a history which somehow grew past the cap (a restored database,
# a changed constant) comes back down to it in one pass instead of one row per search.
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


#: What a row of the memory is called when it is a search somebody typed, rather than a thing they
#: picked. One name, used by the service, the route's vocabulary check and the client.
QUERY_KIND = "query"

#: The kinds of row that are not one of the query language's fields.
_KINDS_THAT_ARE_NOT_FIELDS = frozenset({QUERY_KIND, "file"})

#: The kinds of row the box remembers by the thing's ID, whose words are read live (see
#: `SearchService._named_now`). `platforms` is the older spelling of `sites`, kept for rows
#: remembered under it.
_NAMED_BY_ID: dict[str, Field] = {
    "people": Field.PEOPLE,
    "sites": Field.SITES,
    "platforms": Field.SITES,
    "collections": Field.COLLECTIONS,
    "photo_sets": Field.PHOTO_SETS,
    "songs": Field.SONGS,
}

#: The kinds the box is handed by NAME, because they are re-run as a filter written in names. Kept
#: by the id of what the name named, and given back under the name it has today.
_NAMED_BY_VALUE: dict[str, Field] = {"tags": Field.TAGS, "in": Field.IN}


#: What a kept filter's wall is called when it is the library itself.
ASSET_WALL = "asset"


#: The walls of files, by the word each goes by. They share one kind of saved search.
FILE_WALLS = frozenset({"browse", "favorites", "hidden", "loops", "recent"})


def opens(kind: str, wall: str) -> bool:
    """Whether a saved search of this kind can open this wall: a wall of things is its kind."""
    return wall in FILE_WALLS if kind == ASSET_WALL else wall == kind


def is_a_wall(kind: str) -> bool:
    """Whether a kept filter may say it is about this wall."""
    return kind == ASSET_WALL or kind in ENTITY_FACETS


def is_rememberable(kind: str) -> bool:
    """Whether a row of this kind may be written into somebody's memory."""
    return kind in _KINDS_THAT_ARE_NOT_FIELDS or kind in set(Field)


@dataclass(frozen=True, slots=True)
class Remembered:
    """One row of the box's memory: what kind of thing it is, which one, and what it says."""

    kind: str
    subject: str
    label: str


@dataclass(frozen=True, slots=True)
class SavedSearch:
    """One kept search: its id, the wall it is about, the name given to it, and the query."""

    id: str
    name: str
    query: str
    #: WHICH WALL this filter is a question about: `asset` for the library, otherwise the noun of
    #: the wall it was kept on. A filter is spelled in the vocabulary of its wall, so this is what
    #: lets the panel offer somebody their People filters on People and nothing else there.
    kind: str = "asset"
    #: What the chips need that the address cannot say: a name kept beside an id, or a thing gone.
    #: Empty on the stored form; filled only when the list is read to be SHOWN (see `stored`).
    noted: tuple[Noted, ...] = ()
    #: The wall that opens with it, applied on arrival; one search per wall at most.
    opens_wall: str | None = None


class SearchService(SuggestionsMixin):
    """Search, suggestions and history, for whoever is asking."""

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
        # Held so a submitted search can notice the index is behind and ask for a catch-up. Optional
        # because nothing else here needs one, and a test building this by hand should not have to
        # invent a queue in order to record a search.
        self._queue = queue
        self._access = access
        # The one engine. Held rather than constructed per call, and shared with the grid through
        # `app.state.filter_engine`, so the two cannot come to hold different opinions about what a
        # query means.
        self._compiler = compiler
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    # --- history -----------------------------------------------------------------------------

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
        """Note that this user picked this thing straight out of the dropdown."""
        cleaned_kind = kind.strip()
        cleaned_subject = subject.strip()
        cleaned_label = " ".join(label.split())
        if not cleaned_kind or not cleaned_subject or not cleaned_label:
            return
        # A tag or a folder is picked by its NAME (it is re-run as a filter, and a filter is
        # written in names), and a name goes stale the day the thing is renamed. So the row keeps
        # the id of the one thing the name named, and `recent` gives it back under today's name.
        # A name that names several things, or nothing, is kept as it came.
        spelled = _NAMED_BY_VALUE.get(cleaned_kind)
        if spelled is not None and not is_id(cleaned_subject):
            named = (await self._compiler.resolve(viewer, spelled, [cleaned_subject])).get(
                cleaned_subject, ()
            )
            if len(named) == 1:
                cleaned_subject = named[0]
        # A pick IS the opening: the thing picked is the thing gone to, so the id that was opened
        # and the subject are one value. Said explicitly rather than left for a reader to work out
        # from the kind, because "what was opened" is the question the column is there to answer.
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
        """Put one row at the top of this user's memory, and write down that it happened."""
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
        """Note that this user made this search. Theirs, and only ever shown back to them."""
        cleaned = " ".join(query.split())
        if not cleaned:
            return
        # A typed search is its own subject and its own label: the words are what identifies it and
        # the words are what the row shows.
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
        """What this user's box remembers, newest first."""
        limit = max(1, min(limit, MAX_HISTORY))
        # The whole memory (it is capped at fifty) and then the words: a row's words are the name
        # the thing has NOW, so they are known only after the names are read, and matching the
        # stored words would find a renamed tag by the name it no longer has.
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
        """The memory under the names things have today."""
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
        """Empty this user's history, or drop one entry from it, with the record of it."""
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
        """Write down that this user opened this file from the wall this typed search narrowed."""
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

    # --- saved searches ----------------------------------------------------------------------

    async def save_search(
        self, viewer: Viewer, name: str, query: str, kind: str = ASSET_WALL
    ) -> None:
        """Keep a query under a name, for this user and for one wall."""
        cleaned_name = " ".join(name.split())
        cleaned_query = " ".join(query.split())
        cleaned_kind = kind.strip() or ASSET_WALL
        if not cleaned_name:
            raise ValueError("a saved search needs a name")
        # Kept by id: a filter over files names each tag, person, Site, collection, Photo Set and
        # folder by the id of the one thing it names, so a rename cannot leave it asking for a name
        # nobody has (see `stored`). Resolved BEFORE the write opens, because a lookup is a read
        # and a read inside the write would hold the lock while it runs. The other walls are
        # already spelled in ids: their facets write one.
        if cleaned_kind == ASSET_WALL:
            cleaned_query = await as_kept(self._compiler, viewer, cleaned_query)
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            # Counted and written in one transaction, so two saves arriving together cannot both
            # read a count under the cap and both add a row.
            rows = list(
                await connection.execute_fetchall(
                    _SAVED_COUNT, (cleaned_kind, cleaned_name, viewer.id)
                )
            )
            held, mine = int(rows[0]["held"]), int(rows[0]["mine"])
            # Replacing one of their own is always allowed: it adds nothing.
            if not mine and held >= MAX_SAVED_SEARCHES:
                raise TooMany(
                    f"You already have {MAX_SAVED_SEARCHES} saved filters. Delete one to save "
                    "another."
                )
            await connection.execute(
                _SAVE_SEARCH,
                (new_id(), viewer.id, cleaned_kind, cleaned_name, cleaned_query, self._now()),
            )

    async def saved_filter(self, viewer: Viewer, saved_id: str) -> AssetFilter | None:
        """One of this user's saved searches as the bound filter its words compile to, or None
        where no saved search of theirs has that id or it is not one over files."""
        for kept in await self.saved_searches(viewer):
            if kept.id == saved_id and kept.kind == ASSET_WALL:
                return await self._compiler.constrain(viewer, QueryParams(kept.query))
        return None

    async def past_the_most(self, viewer: Viewer, saved_id: str) -> tuple[str, int] | None:
        """A saved search with more filters than a search may hold, by name, and that most."""
        for kept in await self.saved_searches(viewer):
            if kept.id == saved_id and kept.kind == ASSET_WALL:
                found = self._compiler.problems(QueryParams(kept.query))
                return (kept.name, MAX_TERMS) if any(p.kind == "too_many" for p in found) else None
        return None

    async def saved_searches(self, viewer: Viewer) -> list[SavedSearch]:
        """This user's saved searches, newest first. Filtered by `user_id` in the statement, so
        there is no path here that reads another user's row and then declines to return it."""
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
        """What each of these ids of one kind is called NOW, for the ones this viewer may be shown."""
        return await self._compiler.names_of(viewer, field_name, ids)

    async def kept_filters(self, viewer: Viewer) -> list[SavedSearch]:
        """This user's saved searches as they READ today: each id put back as the name it goes by
        now, with a note for whatever the address cannot say (see `stored.as_shown`)."""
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
        """Give a saved search a different name, keeping the query it points at."""
        cleaned = " ".join(name.split())
        if not cleaned:
            raise ValueError("a saved search needs a name")
        # A write connection: `fetch_all` refuses a statement that writes.
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            taken = list(
                await connection.execute_fetchall(
                    _NAME_IS_TAKEN, (viewer.id, cleaned, saved_id, viewer.id, saved_id)
                )
            )
            if taken:
                # Nothing has been written yet, so leaving here changes nothing.
                raise NameTaken(cleaned)
            rows = list(
                await connection.execute_fetchall(_RENAME_SAVED, (cleaned, viewer.id, saved_id))
            )
        return bool(rows)

    async def open_wall_with(self, viewer: Viewer, saved_id: str, wall: str | None) -> bool:
        """Open this wall with this saved search, or with none of this user's for `None`; False
        for no search of theirs by that id. A wall its kind cannot open is a `ValueError`."""
        async with telling(self._db, Audience.of_user(viewer.id), About.MINE) as connection:
            rows = list(await connection.execute_fetchall(_KIND_OF_SAVED, (viewer.id, saved_id)))
            if not rows:
                return False
            if wall is not None:
                if not opens(str(rows[0]["kind"]), wall):
                    raise ValueError(f"a saved filter of this kind can't open {wall!r}")
                await connection.execute(_LET_GO_OF_WALL, (viewer.id, wall, saved_id))
            await connection.execute(_OPEN_WALL, (wall, viewer.id, saved_id))
        return True

    async def delete_saved_search(self, viewer: Viewer, saved_id: str) -> None:
        """Drop one saved search. Scoped to the asker in the statement: an id belonging to another
        user names no row this deletes, so it is a no-op rather than a way to reach across."""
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
        """Delete each saved filter left naming only gone things, as its owner reads it."""
        emptied: dict[str, list[tuple[str, str, str]]] = {}
        for row in await self._db.fetch_all(_HOLDING, (json.dumps([thing_id, *also]),)):
            # The vault open: a thing Hidden from its owner is still there.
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
                    ):  # pragma: no cover - edited or deleted between the read and this write
                        continue
                    await record_event(
                        connection,
                        actor=Actor.user(by.id),
                        verb="deleted",
                        # Its name only here, which History reads back for its owner alone.
                        subject=Subject(kind="saved_filter", id=saved_id),
                        object=Object(kind=kind, id=thing_id, name=name),
                        payload=json.dumps({"named": kind, "of": owner_id, "called": saved_name}),
                    )
                    went += 1
        return went


def _like(prefix: str) -> str:
    """A LIKE pattern matching this prefix literally."""
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


async def clear_searches(connection: Connection, user_id: str) -> int:
    """Empty one User's search history: the box's Recent list, the record of every search and what
    was opened from one. Their saved searches are kept: each is something they chose to keep."""
    gone = 0
    for statement in (_FORGET_ALL, *_FORGET_EVENTS_ALL):
        cursor = await connection.execute(statement, (user_id,))
        gone += int(cursor.rowcount)
    return gone


register_clearing("search", clear_searches)

#: Searching.
SERVICE: Part[SearchService] = Part("search")
