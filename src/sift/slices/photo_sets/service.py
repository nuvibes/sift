# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sift.kernel.access import ObjectType
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.stamps import bump_stamps_for_object
from sift.kernel.audience import EVERY_ADMIN, NOBODY, Audience
from sift.kernel.changes import About, announce, telling, whoever_sees, whoever_sees_once_named
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover, chosen_from_row, cover_change
from sift.kernel.db import Connection, IntegrityError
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
    VIA_STASH_LIBRARY,
    Subject,
)
from sift.kernel.wiring import Part
from sift.slices.photo_sets.kept_out import kept_out_on
from sift.slices.photo_sets.service_deleting import DeletingMixin
from sift.slices.photo_sets.service_opinions import OpinionsMixin


class UnknownItem(ValueError):
    pass


class CannotTakeBack(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TakenBack:
    photo_set_id: str
    sort: str
    put_back: int = 0
    of: int = 0
    cover_was: ChosenCover | None = None
    still: tuple[str, int] | None = None
    verb: str | None = None


@dataclass(frozen=True, slots=True)
class PhotoSet:
    id: str
    name: str
    cover_asset_id: str | None
    origin: str
    origin_url: str | None
    folder_id: str | None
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


ADD_FIRST_PAGE = 50
ADD_MOST_PAGE = 2000
REMOVE_FIRST_PAGE = PRESS_FIRST_PAGE
REMOVE_MOST_PAGE = PRESS_MOST_PAGE

_INSERT = """
INSERT INTO photo_sets
  (id, name, name_sort, cover_asset_id, origin, origin_url, folder_id,
   archive_root_id, archive_rel_path, created_at, created_by_kind, created_by_via,
   created_by_user_id)
VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
RETURNING *
"""

_RENAME = "UPDATE photo_sets SET name = ?, name_sort = ? WHERE id = ? RETURNING *"
_SET_NOTES = "UPDATE photo_sets SET notes = ? WHERE id = ? RETURNING *"
_CHOSEN_COVER = (
    "SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM photo_sets WHERE id = ?"
)

_SET_COVER = (
    "UPDATE photo_sets SET cover_asset_id = ?, cover_at_ms = ?, cover_upload_id = ?, cover_frame = ?,"
    " cover_cleared_at = ?, cover_by_default = NULL WHERE id = ? RETURNING *"
)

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
_ACT = """
SELECT d.verb AS verb, d.payload AS payload, d.object_kind AS object_kind, d.decided_at AS at,
       CASE WHEN d.object_kind = 'photo_set' THEN d.object_id
            ELSE (SELECT s.subject_id FROM workbench_decision_subjects s
                   WHERE s.decision_id = d.id AND s.kind = 'photo_set' LIMIT 1) END AS photo_set_id
  FROM workbench_decisions d
 WHERE d.id = ? AND d.queue = ? AND d.reversed_at IS NULL
"""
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
_UNDO_PAGE = 500


def _with_kept(payload: str | None) -> str:
    held = json.loads(payload) if payload else {}
    held[BEFORE_KEPT] = 1
    return json.dumps(held)


_UNDER_FLOOR = (
    "SELECT ps.id AS id FROM photo_sets ps WHERE ps.origin != 'manual'"
    " AND ps.created_by_kind IS NOT 'user'"
    " AND (SELECT COUNT(*) FROM photo_set_items psi WHERE psi.photo_set_id = ps.id) < ?"
    " AND COALESCE(ps.notes, '') = ''"
    " AND ps.cover_upload_id IS NULL AND ps.cover_cleared_at IS NULL"
    " AND (ps.cover_asset_id IS NULL OR ps.cover_by_default IS ps.cover_asset_id)"
    " AND NOT EXISTS (SELECT 1 FROM photo_set_tags t WHERE t.photo_set_id = ps.id)"
    " AND NOT EXISTS (SELECT 1 FROM photo_set_user_state s WHERE s.photo_set_id = ps.id"
    "  AND (s.favorite = 1 OR s.pinned = 1 OR s.hidden = 1 OR s.rating IS NOT NULL))"
    " AND NOT EXISTS (SELECT 1 FROM workbench_decisions d WHERE d.object_kind = 'photo_set'"
    "  AND d.object_id = ps.id AND d.actor_kind = 'user')"
    " AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects w"
    "  JOIN workbench_decisions d ON d.id = w.decision_id"
    "  WHERE w.kind = 'photo_set' AND w.subject_id = ps.id AND d.actor_kind = 'user')"
    " ORDER BY ps.id"
)

_ONE = "SELECT * FROM photo_sets WHERE id = ?"

_NEXT_POSITION = (
    "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM photo_set_items WHERE photo_set_id = ?"
)

_ADD_ITEM = """
INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(photo_set_id, asset_id) DO NOTHING
"""
_REMOVE_ITEM = "DELETE FROM photo_set_items WHERE photo_set_id = ? AND asset_id = ?"
_SET_POSITION = "UPDATE photo_set_items SET position = ? WHERE photo_set_id = ? AND asset_id = ?"

_BY_ARCHIVE = """
SELECT * FROM photo_sets
 WHERE archive_root_id = ? AND archive_rel_path = ?
 LIMIT 1
"""

_ORPHAN_HOLDING = splice(
    """
SELECT ps.*,
       COUNT(*) AS shared,
       (SELECT COUNT(*) FROM photo_set_items every WHERE every.photo_set_id = ps.id) AS held
  FROM photo_sets ps
  JOIN photo_set_items psi ON psi.photo_set_id = ps.id
 WHERE ps.origin = ?
   AND ps.folder_id IS NULL
   AND ps.archive_root_id IS NULL
   AND {{STANDS}}
   AND psi.asset_id IN (SELECT value FROM json_each(?))
 GROUP BY ps.id
 ORDER BY shared DESC, ps.id
 LIMIT 1
""",
    STANDS=not_being_deleted("ps.id"),
)

_HOLDING = splice(
    """
SELECT ps.id AS id,
       COUNT(*) AS shared,
       (SELECT COUNT(*) FROM photo_set_items every WHERE every.photo_set_id = ps.id) AS held
  FROM photo_sets ps
  JOIN photo_set_items psi ON psi.photo_set_id = ps.id
 WHERE psi.asset_id IN (SELECT value FROM json_each(?))
   AND {{STANDS}}
 GROUP BY ps.id
HAVING shared = ? AND shared * 2 > held
 ORDER BY shared DESC, ps.id
 LIMIT 1
""",
    STANDS=not_being_deleted("ps.id"),
)

_TIE_TO_ARCHIVE = (
    "UPDATE photo_sets SET archive_root_id = ?, archive_rel_path = ?"
    " WHERE id = ? AND archive_root_id IS NULL RETURNING *"
)


class PhotoSetService(OpinionsMixin, DeletingMixin):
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
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return await self.create_on(
                connection,
                name,
                origin=origin,
                origin_url=origin_url,
                folder_id=folder_id,
                archive_root_id=archive_root_id,
                archive_rel_path=archive_rel_path,
                by_user=by_user,
            )

    async def create_on(
        self,
        connection: Connection,
        name: str,
        *,
        origin: str = "manual",
        origin_url: str | None = None,
        folder_id: str | None = None,
        archive_root_id: str | None = None,
        archive_rel_path: str | None = None,
        by_user: str | None = None,
    ) -> PhotoSet:
        by_hand = origin == "manual" or by_user is not None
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
                    "user" if by_hand else "sift",
                    None if by_hand else origin,
                    by_user if by_hand else None,
                ),
            )
        )
        return photo_set_from_row(rows[0])

    async def rename(self, photo_set_id: str, name: str, *, actor: Actor) -> PhotoSet | None:
        was_called = await self._name_of(photo_set_id)
        async with telling(
            self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
        ) as connection:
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
        named: list[str] = []
        told = whoever_sees_once_named("photo_set", named)
        async with telling(self._db, told, About.LIBRARY) as connection:
            renamed = await rename_to_take_back(connection, "photo_set", event_id)
            if renamed is None:
                return None
            named.append(renamed.subject_id)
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
        act = await self._db.fetch_one(_ACT, (event_id, LEDGER_QUEUE))
        if act is None or act["photo_set_id"] is None:
            return None
        photo_set_id = str(act["photo_set_id"])
        if await self.being_deleted(photo_set_id):
            return None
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
                continue
        return back

    async def _edit_back(self, event_id: str, photo_set_id: str, sort: str) -> TakenBack | None:
        async with telling(
            self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
        ) as connection:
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
                raise CannotTakeBack(
                    "That photo isn't in the Photo Set anymore, so you can't use it as the cover."
                )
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
        named = await self._name_of(photo_set_id)
        async with telling(
            self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
        ) as connection:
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
                await connection.execute(
                    _KEEP_BEFORE,
                    (event_id, photo_set_id, "notes", was[0]["notes"] if was else None),
                )
        return photo_set_from_row(rows[0]) if rows else None

    async def chosen_cover(self, photo_set_id: str) -> ChosenCover:
        row = await self._db.fetch_one(_CHOSEN_COVER, (photo_set_id,))
        if row is None:  # pragma: no cover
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
        async with telling(
            self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
        ) as connection:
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
                kept = bool(columns) and columns[0]["cover_upload_id"] is None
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
        rows = await self._db.fetch_all(_UNDER_FLOOR, (floor,))
        small = [str(row["id"]) for row in rows]
        shared = await self._access.granted_among(ObjectType.PHOTO_SET, small)
        return [one for one in small if one not in shared]

    async def add(
        self,
        photo_set_id: str,
        asset_ids: Sequence[str],
        *,
        actor: Actor,
        landed: list[str] | None = None,
        acts: dict[str, str] | None = None,
    ) -> int:
        added = 0
        named = await self._name_of(photo_set_id)
        wanted = list(asset_ids)
        now = self._now()
        pacer = PagePacer(ADD_FIRST_PAGE, most=ADD_MOST_PAGE)
        acts = {} if acts is None else acts
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            count, held_ms = await self._add_page(
                photo_set_id, page, now, actor, named, acts, landed
            )
            added += count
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
        which: list[str] | None,
    ) -> tuple[int, float]:
        async with self._db.write() as connection:
            began = time.monotonic()
            landed = await self.add_on(
                connection,
                photo_set_id,
                asset_ids,
                now=now,
                actor=actor,
                named=named,
                acts=acts,
                which=which,
            )
        return landed, (time.monotonic() - began) * 1000

    async def add_on(
        self,
        connection: Connection,
        photo_set_id: str,
        asset_ids: Sequence[str],
        *,
        now: int,
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
        under: str | None = None,
        which: list[str] | None = None,
    ) -> int:
        landed = await self._add_rows(
            connection, photo_set_id, asset_ids, now, actor, named, acts, under
        )
        if landed:
            moved = await bump_stamps_for_object(connection, ObjectType.PHOTO_SET, photo_set_id)
            announce(moved, About.LIBRARY)
        if which is not None:
            which.extend(landed)
        return len(landed)

    async def _add_rows(
        self,
        connection: Connection,
        photo_set_id: str,
        asset_ids: Sequence[str],
        now: int,
        actor: Actor,
        named: str | None,
        acts: dict[str, str],
        under: str | None = None,
    ) -> list[str]:
        landed: list[str] = []
        row = await (await connection.execute(_NEXT_POSITION, (photo_set_id,))).fetchone()
        position = int(row["next"]) if row else 0
        for asset_id in asset_ids:
            cursor = await connection.execute(_ADD_ITEM, (photo_set_id, asset_id, position, now))
            if cursor.rowcount:
                position += 1
                landed.append(asset_id)
        if landed:
            acts[photo_set_id] = await record_press(
                connection,
                actor=actor,
                verb="linked",
                files=landed,
                object=Object(kind="photo_set", id=photo_set_id, name=named),
                into=acts.get(photo_set_id),
                under=under,
            )
        return landed

    async def remove(
        self,
        photo_set_id: str,
        asset_ids: Sequence[str],
        *,
        actor: Actor,
        gone: list[str] | None = None,
        acts: dict[str, str] | None = None,
    ) -> int:
        removed = 0
        named = await self._name_of(photo_set_id)
        wanted = list(asset_ids)
        pacer = PagePacer(REMOVE_FIRST_PAGE, most=REMOVE_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        acts = {} if acts is None else acts
        start = 0
        while start < len(wanted):
            page = wanted[start : start + pacer.size]
            start += len(page)
            async with self._db.write() as connection:
                began = time.monotonic()
                went, told = await self._remove_rows(
                    connection, photo_set_id, page, actor, named, acts
                )
                announce(told, About.LIBRARY)
            removed += len(went)
            if gone is not None:
                gone.extend(went)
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
    ) -> tuple[list[str], Audience]:
        gone: dict[str, int | None] = {}
        for asset_id in asset_ids:
            took = list(await connection.execute_fetchall(_TAKE_OUT, (photo_set_id, asset_id)))
            if took:
                gone[asset_id] = took[0]["position"]
        if not gone:
            return [], NOBODY
        acts[photo_set_id] = await record_press(
            connection,
            actor=actor,
            verb="unlinked",
            files=list(gone),
            object=Object(kind="photo_set", id=photo_set_id, name=named),
            into=acts.get(photo_set_id),
        )
        await connection.executemany(
            _KEEP_PLACE,
            [(acts[photo_set_id], photo_set_id, one, at) for one, at in gone.items()],
        )
        told = await bump_stamps_for_object(connection, ObjectType.PHOTO_SET, photo_set_id)
        return list(gone), told

    async def from_archive(
        self,
        root_id: str,
        rel_path: str,
        name: str,
        asset_ids: Sequence[str],
        folders: Callable[[], Awaitable[Sequence[str]]],
    ) -> tuple[PhotoSet, int] | None:
        existing = await self._db.fetch_one(_BY_ARCHIVE, (root_id, rel_path))
        if existing is not None:
            photo_set = photo_set_from_row(existing)
        else:
            made = await self._made_once(root_id, rel_path, name, asset_ids, await folders())
            if made is None:
                return None
            photo_set = made
        return await self._fill(photo_set, asset_ids, via=VIA_ARCHIVE)

    async def _made_once(
        self,
        root_id: str,
        rel_path: str,
        name: str,
        asset_ids: Sequence[str],
        folder_ids: Sequence[str],
    ) -> PhotoSet | None:
        orphans = [
            await self._orphan(origin, asset_ids) for origin in ("archive", VIA_STASH_LIBRARY)
        ]
        try:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                if await kept_out_on(connection, rel_path, folder_ids):
                    return None
                for orphan in filter(None, orphans):
                    tie = (root_id, rel_path, orphan)
                    rows = list(await connection.execute_fetchall(_TIE_TO_ARCHIVE, tie))
                    if rows:  # pragma: no branch
                        return photo_set_from_row(rows[0])
                return await self.create_on(
                    connection,
                    name,
                    origin="archive",
                    archive_root_id=root_id,
                    archive_rel_path=rel_path,
                )
        except IntegrityError:
            existing = await self._db.fetch_one(_BY_ARCHIVE, (root_id, rel_path))
            if existing is None:
                raise
            return photo_set_from_row(existing)

    async def holding(self, asset_ids: Sequence[str]) -> str | None:
        wanted = list(dict.fromkeys(asset_ids))
        if not wanted:
            return None
        found = await self._db.fetch_one(_HOLDING, (json.dumps(wanted), len(wanted)))
        return None if found is None else str(found["id"])

    async def _orphan(self, origin: str, asset_ids: Sequence[str]) -> str | None:
        found = await self._db.fetch_one(_ORPHAN_HOLDING, (origin, json.dumps(list(asset_ids))))
        if found is None:
            return None
        shared, held = int(found["shared"]), int(found["held"])
        if shared * 2 <= len(asset_ids) or shared * 2 <= held:
            return None
        return str(found["id"])

    async def _fill(
        self, photo_set: PhotoSet, asset_ids: Sequence[str], *, via: str
    ) -> tuple[PhotoSet, int]:
        added = await self.add(photo_set.id, list(asset_ids), actor=Actor.sift(via))
        if added and photo_set.cover_asset_id is None and asset_ids:
            updated = await self.set_cover(photo_set.id, asset_ids[0], actor=Actor.sift(via))
            if updated is not None:  # pragma: no cover
                photo_set = updated
        return photo_set, added


SERVICE: Part[PhotoSetService] = Part("photo_sets")
