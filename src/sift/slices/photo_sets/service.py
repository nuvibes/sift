# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo-set writes, unscoped, ordered, and possibly derived, and the reads they check against."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.access.entity_facets import tag_seen, tag_seen_binds
from sift.kernel.access.stamps import bump_stamps_for_object
from sift.kernel.audience import EVERY_ADMIN, NOBODY, Audience
from sift.kernel.changes import About, announce, telling
from sift.kernel.content.entity_state import opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover, chosen_from_row, cover_change
from sift.kernel.db import Connection, Database, IntegrityError, Row
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ids import new_id
from sift.kernel.ledger import (
    BEFORE_KEPT,
    Actor,
    Object,
    record_event,
    record_press,
    rename_to_take_back,
    taken_back,
    taken_back_sort,
)
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import (
    LEDGER_QUEUE,
    VIA_ARCHIVE,
    VIA_FOLDER,
    VIA_STASH_LIBRARY,
    Subject,
)
from sift.kernel.wiring import Part


class UnknownItem(ValueError):
    """An asset id that names nothing, or nothing this viewer may put in a set."""


class CannotTakeBack(ValueError):
    """An act History offered to take back that the set as it is now refuses; the words say why."""


@dataclass(frozen=True, slots=True)
class TakenBack:
    """What one Undo from a set's History put back: which sort of act, and how much of it.

    `cover_was` is the cover the Undo replaced, so the route drops an upload nothing names now."""

    photo_set_id: str
    sort: str
    put_back: int = 0
    of: int = 0
    cover_was: ChosenCover | None = None
    still: tuple[str, int] | None = None
    #: For files: "linked" where the act put them in, "unlinked" where it took them out.
    verb: str | None = None


@dataclass(frozen=True, slots=True)
class PhotoSet:
    """A set as the table holds it, unscoped. What a screen is shown is `PhotoSetView`."""

    id: str
    name: str
    cover_asset_id: str | None
    origin: str
    origin_url: str | None
    folder_id: str | None
    #: The archive it was derived from, so a rescan finds the set it made last time.
    archive_root_id: str | None
    archive_rel_path: str | None
    notes: str | None
    created_at: int


def photo_set_from_row(row) -> PhotoSet:  # type: ignore[no-untyped-def]
    return PhotoSet(
        id=str(row["id"]),
        name=str(row["name"]),
        cover_asset_id=row["cover_asset_id"],
        origin=str(row["origin"]),
        origin_url=row["origin_url"],
        folder_id=row["folder_id"],
        archive_root_id=row["archive_root_id"],
        archive_rel_path=row["archive_rel_path"],
        notes=row["notes"],
        created_at=int(row["created_at"]),
    )


#: Pictures put in per write, the page sized by what the last one held the writer for.
ADD_FIRST_PAGE = 50
ADD_MOST_PAGE = 2000
#: A removal is a press: pages sized for a press's hold, not a background add's.
REMOVE_FIRST_PAGE = PRESS_FIRST_PAGE
REMOVE_MOST_PAGE = PRESS_MOST_PAGE

#: Who made it and which pass are both read off `origin`, so no second answer can disagree.
_INSERT = """
INSERT INTO photo_sets
  (id, name, name_sort, cover_asset_id, origin, origin_url, folder_id,
   archive_root_id, archive_rel_path, created_at, created_by_kind, created_by_via,
   created_by_user_id)
VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
RETURNING *
"""

# Names are not unique: two shoots can both be called "beach".
_RENAME = "UPDATE photo_sets SET name = ?, name_sort = ? WHERE id = ? RETURNING *"
_SET_NOTES = "UPDATE photo_sets SET notes = ? WHERE id = ? RETURNING *"
# The moment is written with the file, always: one write, both columns, or neither.
#: The file a cover names and which moment of it; visibility is settled either side of this.
_CHOSEN_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM photo_sets WHERE id = ?"
)

#: One statement writes every cover pointer, so an entity can only ever have one cover.
_SET_COVER = (
    "UPDATE photo_sets SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL WHERE id = ? RETURNING *"
)
_DELETE = "DELETE FROM photo_sets WHERE id = ?"

# What Undo reads and writes (`schema`): the details or cover an edit replaced, the places of the
# files a press took out.
_NOTES_NOW = "SELECT notes FROM photo_sets WHERE id = ?"
_COVER_NOW = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame, cover_cleared_at,"
    " cover_by_default FROM photo_sets WHERE id = ?"
)
_KEEP_BEFORE = (
    "INSERT INTO photo_set_before (event_id, photo_set_id, field, held) VALUES (?, ?, ?, ?)"
    " ON CONFLICT(event_id) DO NOTHING"
)
_BEFORE = "SELECT field, held FROM photo_set_before WHERE event_id = ?"
_PUT_COVER_BACK = (
    "UPDATE photo_sets SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = NULL,"
    " cover_frame = ?, cover_cleared_at = ?, cover_by_default = ? WHERE id = ? RETURNING *"
)
_TAKE_OUT = "DELETE FROM photo_set_items WHERE photo_set_id = ? AND asset_id = ? RETURNING position"
_KEEP_PLACE = (
    "INSERT INTO photo_set_places (event_id, photo_set_id, asset_id, position) VALUES (?, ?, ?, ?)"
    " ON CONFLICT(event_id, asset_id) DO NOTHING"
)
_PLACES = "SELECT asset_id, position FROM photo_set_places WHERE event_id = ?"
_IN_SET = "SELECT 1 FROM photo_set_items WHERE photo_set_id = ? AND asset_id = ?"
_PRESS_FILES = (
    "SELECT subject_id FROM workbench_decision_subjects WHERE decision_id = ? AND kind = 'asset'"
)
#: One act of the ledger not taken back, and the set it is about, as object or as subject.
_ACT = """
SELECT d.verb AS verb, d.payload AS payload, d.object_kind AS object_kind, d.decided_at AS at,
       CASE WHEN d.object_kind = 'photo_set' THEN d.object_id
            ELSE (SELECT s.subject_id FROM workbench_decision_subjects s
                   WHERE s.decision_id = d.id AND s.kind = 'photo_set' LIMIT 1) END AS photo_set_id
  FROM workbench_decisions d
 WHERE d.id = ? AND d.queue = ? AND d.reversed_at IS NULL
"""
#: Every standing act on the set from that moment on, to find whether it is still its sort's newest.
_SINCE = """
SELECT d.id AS id, d.verb AS verb, d.payload AS payload, d.object_kind AS object_kind,
       d.decided_at AS at
  FROM workbench_decisions d
 WHERE d.queue = :ledger AND d.reversed_at IS NULL AND d.decided_at >= :at
   AND d.verb IN ('renamed', 'edited', 'linked', 'unlinked')
   AND ((d.object_kind = 'photo_set' AND d.object_id = :set)
        OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                    WHERE s.decision_id = d.id AND s.kind = 'photo_set' AND s.subject_id = :set))
"""
_CLAIM = "UPDATE workbench_decisions SET reversed_at = ? WHERE id = ? AND reversed_at IS NULL"
#: Files an Undo puts back or takes out per write.
_UNDO_PAGE = 500


def _with_kept(payload: str | None) -> str:
    """An edit's payload, flagged as having kept what it replaced."""
    held = json.loads(payload) if payload else {}
    held[BEFORE_KEPT] = 1
    return json.dumps(held)


# Correlated, not grouped: a set whose files have all gone has no row to group yet must answer.
_UNDER_FLOOR = (
    "SELECT ps.id AS id FROM photo_sets ps WHERE ps.origin != 'manual'"
    " AND (SELECT COUNT(*) FROM photo_set_items psi WHERE psi.photo_set_id = ps.id) < ?"
    " ORDER BY ps.id"
)

_NAME = "SELECT name FROM photo_sets WHERE id = ?"
_ONE = "SELECT * FROM photo_sets WHERE id = ?"

#: `MAX + 1`, not a count: a removal leaves a gap a count would hand out twice.
_NEXT_POSITION = (
    "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM photo_set_items WHERE photo_set_id = ?"
)

#: `added_at` is bound, never defaulted: a NULL would read as a row from before the column.
_ADD_ITEM = """
INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(photo_set_id, asset_id) DO NOTHING
"""
_REMOVE_ITEM = "DELETE FROM photo_set_items WHERE photo_set_id = ? AND asset_id = ?"
_SET_POSITION = "UPDATE photo_set_items SET position = ? WHERE photo_set_id = ? AND asset_id = ?"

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

#: What makes a second pass over a folder idempotent.
_BY_FOLDER = "SELECT * FROM photo_sets WHERE folder_id = ? LIMIT 1"

# Library and path together: two libraries can hold the same archive path.
_BY_ARCHIVE = """
SELECT * FROM photo_sets
 WHERE archive_root_id = ? AND archive_rel_path = ?
 LIMIT 1
"""

#: An unlinked set holding most of these pictures: a library taken out and added back.
_ORPHAN_HOLDING = """
SELECT ps.*,
       COUNT(*) AS shared,
       (SELECT COUNT(*) FROM photo_set_items every WHERE every.photo_set_id = ps.id) AS held
  FROM photo_sets ps
  JOIN photo_set_items psi ON psi.photo_set_id = ps.id
 WHERE ps.origin = ?
   AND ps.folder_id IS NULL
   AND ps.archive_root_id IS NULL
   AND psi.asset_id IN (SELECT value FROM json_each(?))
 GROUP BY ps.id
 ORDER BY shared DESC, ps.id
 LIMIT 1
"""

#: The set holding every one of these pictures where they are most of it, fullest then oldest.
_HOLDING = """
SELECT ps.id AS id,
       COUNT(*) AS shared,
       (SELECT COUNT(*) FROM photo_set_items every WHERE every.photo_set_id = ps.id) AS held
  FROM photo_sets ps
  JOIN photo_set_items psi ON psi.photo_set_id = ps.id
 WHERE psi.asset_id IN (SELECT value FROM json_each(?))
 GROUP BY ps.id
HAVING shared = ? AND shared * 2 > held
 ORDER BY shared DESC, ps.id
 LIMIT 1
"""

#: Guarded on still being an orphan, so a racing pass cannot move a set just tied.
_TIE_TO_FOLDER = (
    "UPDATE photo_sets SET folder_id = ? WHERE id = ? AND folder_id IS NULL RETURNING *"
)
_TIE_TO_ARCHIVE = (
    "UPDATE photo_sets SET archive_root_id = ?, archive_rel_path = ?"
    " WHERE id = ? AND archive_root_id IS NULL RETURNING *"
)


def _opinion_of(row) -> tuple[bool, int | None]:  # type: ignore[no-untyped-def]
    return bool(row["favorite"]), None if row["rating"] is None else int(row["rating"])


class PhotoSetService:
    """Photo-set writes, given the access layer for grants on delete and the stamp on hide."""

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

    async def create(
        self,
        name: str,
        *,
        origin: str = "manual",
        origin_url: str | None = None,
        folder_id: str | None = None,
        archive_root_id: str | None = None,
        archive_rel_path: str | None = None,
        by_user: str | None = None,
    ) -> PhotoSet:
        """A new, empty set; the database refuses a second set over the same folder or archive."""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT,
                    (
                        new_id(),
                        name,
                        sort_key(name),
                        origin,
                        origin_url,
                        folder_id,
                        archive_root_id,
                        archive_rel_path,
                        self._now(),
                        # See `_INSERT`: the origin is the answer, so nothing else is asked.
                        "user" if origin == "manual" else "sift",
                        None if origin == "manual" else origin,
                        by_user if origin == "manual" else None,
                    ),
                )
            )
        return photo_set_from_row(rows[0])

    async def rename(self, photo_set_id: str, name: str, *, actor: Actor) -> PhotoSet | None:
        """Rename, recording the old name; None when there is no such grouping."""
        was_called = await self._name_of(photo_set_id)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(_RENAME, (name, sort_key(name), photo_set_id))
            )
            if rows and was_called != name:
                await record_event(
                    connection,
                    actor=actor,
                    verb="renamed",
                    subject=Subject(kind="photo_set", id=photo_set_id, name=name),
                    payload=json.dumps({"before": was_called}),
                )
        return photo_set_from_row(rows[0]) if rows else None

    async def rename_back(self, event_id: str) -> PhotoSet | None:
        """Take a rename back from History; None where that rename cannot be taken back."""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            renamed = await rename_to_take_back(connection, "photo_set", event_id)
            if renamed is None:
                return None
            rows = list(
                await connection.execute_fetchall(
                    _RENAME, (renamed.before, sort_key(renamed.before), renamed.subject_id)
                )
            )
            if not rows:
                return None
            await taken_back(connection, event_id)
        return photo_set_from_row(rows[0])

    async def take_back(self, event_id: str) -> TakenBack | None:
        """Undo one act from the set's History, the newest standing one of its sort only.

        None where there is no such act, it was taken back already, or one of its sort came since.
        Raises `CannotTakeBack` where the set as it is now refuses it."""
        act = await self._db.fetch_one(_ACT, (event_id, LEDGER_QUEUE))
        if act is None or act["photo_set_id"] is None:
            return None
        photo_set_id = str(act["photo_set_id"])
        sort = taken_back_sort(
            "photo_set", act["verb"], str(act["payload"] or ""), act["object_kind"]
        )
        if sort is None or not await self._newest(event_id, sort, photo_set_id, int(act["at"])):
            return None
        if sort == "renamed":
            renamed = await self.rename_back(event_id)
            return None if renamed is None else TakenBack(photo_set_id, sort, 1, 1)
        if sort == "files":
            return await self._files_back(event_id, photo_set_id, str(act["verb"]))
        return await self._edit_back(event_id, photo_set_id, sort)

    async def _newest(self, event_id: str, sort: str, photo_set_id: str, at: int) -> bool:
        since = await self._db.fetch_all(
            _SINCE, {"ledger": LEDGER_QUEUE, "at": at, "set": photo_set_id}
        )
        mine = [
            (int(row["at"]), str(row["id"]))
            for row in since
            if taken_back_sort(
                "photo_set", row["verb"], str(row["payload"] or ""), row["object_kind"]
            )
            == sort
        ]
        return bool(mine) and max(mine)[1] == event_id

    async def _files_back(self, event_id: str, photo_set_id: str, verb: str) -> TakenBack | None:
        """Files put in come out where still there; files taken out go back to their places, where
        still in the library. A page per write; the act is claimed in the first, so twice is once."""
        files = [
            str(row["subject_id"]) for row in await self._db.fetch_all(_PRESS_FILES, (event_id,))
        ]
        places = {
            str(row["asset_id"]): row["position"]
            for row in await self._db.fetch_all(_PLACES, (event_id,))
        }
        now = self._now()
        done = 0
        for start in range(0, max(len(files), 1), _UNDO_PAGE):
            page = files[start : start + _UNDO_PAGE]
            async with self._db.write() as connection:
                if start == 0:
                    claimed = await connection.execute(_CLAIM, (now, event_id))
                    if not claimed.rowcount:
                        return None
                landed = (
                    await self._out_again(connection, photo_set_id, page)
                    if verb == "linked"
                    else await self._in_again(connection, photo_set_id, page, places, now)
                )
                done += landed
                if landed:
                    announce(
                        await bump_stamps_for_object(
                            connection, ObjectType.PHOTO_SET, photo_set_id
                        ),
                        About.LIBRARY,
                    )
        return TakenBack(photo_set_id, "files", done, len(files), verb=verb)

    @staticmethod
    async def _out_again(connection: Connection, photo_set_id: str, page: Sequence[str]) -> int:
        out = 0
        for asset_id in page:
            out += (await connection.execute(_REMOVE_ITEM, (photo_set_id, asset_id))).rowcount
        return out

    @staticmethod
    async def _in_again(
        connection: Connection,
        photo_set_id: str,
        page: Sequence[str],
        places: dict[str, int | None],
        now: int,
    ) -> int:
        # A file with no place kept (taken out before places were kept) goes at the end.
        row = await (await connection.execute(_NEXT_POSITION, (photo_set_id,))).fetchone()
        end = int(row["next"]) if row else 0
        back = 0
        for asset_id in page:
            at = places.get(asset_id)
            if at is None:
                at, end = end, end + 1
            try:
                back += (
                    await connection.execute(_ADD_ITEM, (photo_set_id, asset_id, at, now))
                ).rowcount
            except IntegrityError:
                # Deleted since: no file left for the row to name, so it stays out.
                continue
        return back

    async def _edit_back(self, event_id: str, photo_set_id: str, sort: str) -> TakenBack | None:
        """The details or the cover an edit replaced, put back from where they were kept."""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            kept = list(await connection.execute_fetchall(_BEFORE, (event_id,)))
            if not kept or kept[0]["field"] != sort:
                return None
            held = kept[0]["held"]
            if sort == "notes":
                await connection.execute_fetchall(_SET_NOTES, (held, photo_set_id))
                await taken_back(connection, event_id)
                return TakenBack(photo_set_id, sort, 1, 1)
            cover = json.loads(str(held))
            asset_id = cover.get("cover_asset_id")
            if asset_id is not None and not list(
                await connection.execute_fetchall(_IN_SET, (photo_set_id, asset_id))
            ):
                raise CannotTakeBack("That picture is no longer in the set.")
            was = list(await connection.execute_fetchall(_CHOSEN_COVER, (photo_set_id,)))
            await connection.execute_fetchall(
                _PUT_COVER_BACK,
                (
                    asset_id,
                    cover.get("cover_at_ms"),
                    cover.get("cover_frame"),
                    cover.get("cover_cleared_at"),
                    cover.get("cover_by_default"),
                    photo_set_id,
                ),
            )
            await taken_back(connection, event_id)
        at_ms = cover.get("cover_at_ms")
        return TakenBack(
            photo_set_id,
            sort,
            1,
            1,
            cover_was=chosen_from_row(was[0]) if was else None,
            still=(asset_id, int(at_ms)) if asset_id is not None and at_ms is not None else None,
        )

    async def set_notes(
        self, photo_set_id: str, notes: str | None, *, actor: Actor
    ) -> PhotoSet | None:
        """Write the note somebody typed on it. None when there is no such grouping."""
        named = await self._name_of(photo_set_id)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            was = list(await connection.execute_fetchall(_NOTES_NOW, (photo_set_id,)))
            rows = list(await connection.execute_fetchall(_SET_NOTES, (notes, photo_set_id)))
            if rows:
                event_id = await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="photo_set", id=photo_set_id, name=named),
                    payload=_with_kept(json.dumps({"field": "notes"})),
                )
                # Kept apart from the line, which a guest may read; Undo puts it back.
                await connection.execute(
                    _KEEP_BEFORE,
                    (event_id, photo_set_id, "notes", was[0]["notes"] if was else None),
                )
        return photo_set_from_row(rows[0]) if rows else None

    async def _name_of(self, photo_set_id: str) -> str | None:
        """What this grouping is called, or None when there is no such row."""
        row = await self._db.fetch_one(_NAME, (photo_set_id,))
        return None if row is None else str(row["name"])

    async def chosen_cover(self, photo_set_id: str) -> ChosenCover:
        """What this set is drawn as: an uploaded picture, or a file and a moment of it."""
        row = await self._db.fetch_one(_CHOSEN_COVER, (photo_set_id,))
        if row is None:  # pragma: no cover (the route resolved the set a line ago)
            return ChosenCover()
        return chosen_from_row(row)

    async def set_cover(
        self,
        photo_set_id: str,
        asset_id: str | None,
        at_ms: int | None = None,
        upload_id: str | None = None,
        *,
        actor: Actor,
        frame: CoverFrame | None = None,
    ) -> PhotoSet | None:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            # The cover as it was, so a new window on the same picture reads as a reframe.
            was = list(await connection.execute_fetchall(_CHOSEN_COVER, (photo_set_id,)))
            columns = list(await connection.execute_fetchall(_COVER_NOW, (photo_set_id,)))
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
                    (asset_id, at_ms, upload_id, change.frame, change.cleared_at, photo_set_id),
                )
            )
            if rows:
                # An uploaded picture is dropped once replaced, so only a file or none comes back.
                kept = bool(columns) and columns[0]["cover_upload_id"] is None
                # The still is the object, so a chosen cover shows on the file's own pane too.
                event_id = await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="photo_set", id=photo_set_id, name=str(rows[0]["name"])),
                    object=change.object,
                    payload=_with_kept(change.payload) if kept else change.payload,
                )
                if kept:
                    await connection.execute(
                        _KEEP_BEFORE,
                        (event_id, photo_set_id, "cover", json.dumps(dict(columns[0]))),
                    )
        return photo_set_from_row(rows[0]) if rows else None

    async def under_floor(self, floor: int) -> list[str]:
        """The sets Sift made under the floor, oldest first; never one a person assembled."""
        rows = await self._db.fetch_all(_UNDER_FLOOR, (floor,))
        return [str(row["id"]) for row in rows]

    async def delete(
        self, photo_set_id: str, *, actor: Actor, under_floor: int | None = None
    ) -> None:
        """Delete the set and the grants naming it; pictures untouched. `under_floor` says why."""
        # Read before the row goes: afterwards there is no name left anywhere to write down.
        was_called = await self._name_of(photo_set_id)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            cursor = await connection.execute(_DELETE, (photo_set_id,))
            if cursor.rowcount:
                await record_event(
                    connection,
                    actor=actor,
                    verb="deleted",
                    subject=Subject(kind="photo_set", id=photo_set_id, name=was_called),
                    payload=(
                        None if under_floor is None else json.dumps({"under_floor": under_floor})
                    ),
                )
        await self._access.forget_object(ObjectType.PHOTO_SET, photo_set_id)

    async def add(self, photo_set_id: str, asset_ids: Sequence[str], *, actor: Actor) -> int:
        """Put pictures in, at the end, in order; returns how many rows were new. A paced page per
        write: an archive or a folder can bring thousands, and each picture is an act too."""
        added = 0
        named = await self._name_of(photo_set_id)
        wanted = list(asset_ids)
        # One moment for the whole add.
        now = self._now()
        pacer = PagePacer(ADD_FIRST_PAGE, most=ADD_MOST_PAGE)
        # One act for the whole add, each page adding the files it wrote.
        acts: dict[str, str] = {}
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            landed, held_ms = await self._add_page(photo_set_id, page, now, actor, named, acts)
            added += landed
            pacer.held(held_ms)
            await asyncio.sleep(pacer.pause)
        return added

    async def _add_page(
        self,
        photo_set_id: str,
        asset_ids: Sequence[str],
        now: int,
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[int, float]:
        """One write of `add`: the rows, the files that landed added to the add's one act, the
        stamps. Answers how many landed and how long it held the writer."""
        async with self._db.write() as connection:
            began = time.monotonic()
            landed = await self._add_rows(
                connection, photo_set_id, asset_ids, now, actor, named, acts
            )
            if landed:
                moved = await bump_stamps_for_object(connection, ObjectType.PHOTO_SET, photo_set_id)
                announce(moved, About.LIBRARY)
        return landed, (time.monotonic() - began) * 1000

    async def _add_rows(
        self,
        connection: Connection,
        photo_set_id: str,
        asset_ids: Sequence[str],
        now: int,
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> int:
        landed: list[str] = []
        row = await (await connection.execute(_NEXT_POSITION, (photo_set_id,))).fetchone()
        position = int(row["next"]) if row else 0
        for asset_id in asset_ids:
            cursor = await connection.execute(_ADD_ITEM, (photo_set_id, asset_id, position, now))
            if cursor.rowcount:
                position += 1
                landed.append(asset_id)
        # Only a row that landed is an act; this one act is the only record of when.
        if landed:
            acts[photo_set_id] = await record_press(
                connection,
                actor=actor,
                verb="linked",
                files=landed,
                object=Object(kind="photo_set", id=photo_set_id, name=named),
                into=acts.get(photo_set_id),
            )
        return len(landed)

    async def remove(self, photo_set_id: str, asset_ids: Sequence[str], *, actor: Actor) -> int:
        """Take pictures out, recording each removal, a paced page per write. Returns how many
        rows went."""
        removed = 0
        named = await self._name_of(photo_set_id)
        wanted = list(asset_ids)
        pacer = PagePacer(REMOVE_FIRST_PAGE, most=REMOVE_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        acts: dict[str, str] = {}
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            async with self._db.write() as connection:
                began = time.monotonic()
                gone, told = await self._remove_rows(
                    connection, photo_set_id, page, actor, named, acts
                )
                announce(told, About.LIBRARY)
            removed += gone
            pacer.held((time.monotonic() - began) * 1000)
            if start < len(wanted):
                await asyncio.sleep(pacer.pause)
        return removed

    async def _remove_rows(
        self,
        connection: Connection,
        photo_set_id: str,
        asset_ids: Sequence[str],
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
    ) -> tuple[int, Audience]:
        """One page of `remove`: the rows, the files that went added to the press's one act
        (`acts`), the stamps; how many went and who to tell."""
        gone: dict[str, int | None] = {}
        for asset_id in asset_ids:
            took = list(await connection.execute_fetchall(_TAKE_OUT, (photo_set_id, asset_id)))
            if took:
                gone[asset_id] = took[0]["position"]
        removed = len(gone)
        if not removed:
            return 0, NOBODY
        acts[photo_set_id] = await record_press(
            connection,
            actor=actor,
            verb="unlinked",
            files=list(gone),
            object=Object(kind="photo_set", id=photo_set_id, name=named),
            into=acts.get(photo_set_id),
        )
        # Where each stood, so Undo puts it back in its place.
        await connection.executemany(
            _KEEP_PLACE,
            [(acts[photo_set_id], photo_set_id, one, at) for one, at in gone.items()],
        )
        return removed, await bump_stamps_for_object(connection, ObjectType.PHOTO_SET, photo_set_id)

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
        async with self._db.write() as connection:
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
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            if on:
                await connection.execute(_SET_TAG, (photo_set_id, tag_id, self._now()))
            else:
                await connection.execute(_UNSET_TAG, (photo_set_id, tag_id))

    async def tags_on(self, photo_set_id: str, viewer: Viewer | None = None) -> list[Row]:
        """The tags on one this viewer is shown, by name."""
        return await self._db.fetch_all(
            _TAGS_ON, {"subject": photo_set_id} | tag_seen_binds(viewer)
        )

    async def from_folder(
        self, folder_id: str, name: str, asset_ids: Sequence[str]
    ) -> tuple[PhotoSet, int]:
        """Make or fill in the set over one folder's pictures, handed in scoped and ordered."""
        existing = await self._db.fetch_one(_BY_FOLDER, (folder_id,))
        photo_set = (
            photo_set_from_row(existing)
            if existing
            else await self._tie_orphan("folder", asset_ids, _TIE_TO_FOLDER, (folder_id,))
            or await self._tie_orphan(VIA_STASH_LIBRARY, asset_ids, _TIE_TO_FOLDER, (folder_id,))
            or await self._made_once(
                lambda: self.create(name, origin="folder", folder_id=folder_id),
                _BY_FOLDER,
                (folder_id,),
            )
        )
        return await self._fill(photo_set, asset_ids, via=VIA_FOLDER)

    async def from_archive(
        self, root_id: str, rel_path: str, name: str, asset_ids: Sequence[str]
    ) -> tuple[PhotoSet, int]:
        """Make or fill in the set over one archive's pictures, keyed on library and path."""
        existing = await self._db.fetch_one(_BY_ARCHIVE, (root_id, rel_path))
        photo_set = (
            photo_set_from_row(existing)
            if existing
            else await self._tie_orphan("archive", asset_ids, _TIE_TO_ARCHIVE, (root_id, rel_path))
            or await self._tie_orphan(
                VIA_STASH_LIBRARY, asset_ids, _TIE_TO_ARCHIVE, (root_id, rel_path)
            )
            or await self._made_once(
                lambda: self.create(
                    name, origin="archive", archive_root_id=root_id, archive_rel_path=rel_path
                ),
                _BY_ARCHIVE,
                (root_id, rel_path),
            )
        )
        return await self._fill(photo_set, asset_ids, via=VIA_ARCHIVE)

    async def _made_once(
        self,
        create: Callable[[], Awaitable[PhotoSet]],
        found_by: str,
        key: tuple[str, ...],
    ) -> PhotoSet:
        """Create the set, or take the one a racing grouping made first."""
        try:
            return await create()
        except IntegrityError:
            existing = await self._db.fetch_one(found_by, key)
            if existing is None:
                raise
            return photo_set_from_row(existing)

    async def holding(self, asset_ids: Sequence[str]) -> str | None:
        """The set that already holds every one of these pictures, where they are most of it."""
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return None
        found = await self._db.fetch_one(_HOLDING, (json.dumps(wanted), len(wanted)))
        return None if found is None else str(found["id"])

    async def _tie_orphan(
        self, origin: str, asset_ids: Sequence[str], tie: str, to: tuple[str, ...]
    ) -> PhotoSet | None:
        """The set this rule made before its folder or library went, tied to where it is now."""
        found = await self._db.fetch_one(_ORPHAN_HOLDING, (origin, json.dumps(list(asset_ids))))
        if found is None:
            return None
        shared, held = int(found["shared"]), int(found["held"])
        if shared * 2 <= len(asset_ids) or shared * 2 <= held:
            return None
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = list(await connection.execute_fetchall(tie, (*to, str(found["id"]))))
        if not rows:  # pragma: no cover (another pass tied it between the read and the write)
            return None
        return photo_set_from_row(rows[0])

    async def _fill(
        self, photo_set: PhotoSet, asset_ids: Sequence[str], *, via: str
    ) -> tuple[PhotoSet, int]:
        """Put the pictures in and give a coverless set its first one, for both derived rules."""
        added = await self.add(photo_set.id, list(asset_ids), actor=Actor.sift(via))
        if added and photo_set.cover_asset_id is None and asset_ids:
            # Only when there is no cover: a chosen one is a decision and this is a default.
            updated = await self.set_cover(photo_set.id, asset_ids[0], actor=Actor.sift(via))
            if updated is not None:  # pragma: no cover (the set was written a moment ago)
                photo_set = updated
        return photo_set, added


#: Held as a part so nothing imports this slice to reach it.
SERVICE: Part[PhotoSetService] = Part("photo_sets")
