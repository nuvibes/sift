# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deleting a photo set: begun in one write that takes it off the walls, its pictures let go a page
per write, and the set itself last."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Sequence

from sift.kernel.access import ObjectType, gone_from_hidden
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.db import Connection, Row
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS, PRESS_MOST_PAGE, PagePacer
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.photo_sets.kept_out import ZipFile, keep_out_on
from sift.slices.photo_sets.service_base import PhotoSetServiceBase

#: The pictures a delete's first write lets go of. Nothing is timed yet, and on a busy machine one
#: picture can hold the writer 13 ms, so it is small; each page that fills doubles it at most.
DELETE_FIRST_PAGE = 5

_DELETE = "DELETE FROM photo_sets WHERE id = ?"
_STOP_FILLING = "DELETE FROM photo_set_filling WHERE photo_set_id = ?"
#: Kept until the set goes, by cascade (`kernel/access/photo_sets_deleting`); a delete taken up again
#: keeps what was first asked.
_KEEP_DELETING = (
    "INSERT INTO photo_set_deleting"
    " (photo_set_id, actor_kind, actor_id, recorded, under_floor, started_at)"
    " SELECT id, ?, ?, ?, ?, ? FROM photo_sets WHERE id = ?"
    " ON CONFLICT(photo_set_id) DO NOTHING"
)
_DELETING_LEFT = (
    "SELECT photo_set_id, actor_kind, actor_id, recorded, under_floor FROM photo_set_deleting"
    " ORDER BY started_at, photo_set_id"
)
#: Its folder or ZIP file is free from the first write, so a set can be created over it again.
_LET_GO_OF_SOURCE = (
    "UPDATE photo_sets SET folder_id = NULL, archive_root_id = NULL, archive_rel_path = NULL"
    " WHERE id = ?"
)
_BEING_DELETED = "SELECT 1 FROM photo_set_deleting WHERE photo_set_id = ?"
_PICTURES_IN = (
    "SELECT COUNT(*) AS n FROM photo_set_items"
    " WHERE photo_set_id IN (SELECT value FROM json_each(?))"
)
_PICTURES_LEFT = (
    "SELECT COUNT(*) AS n FROM photo_set_items"
    " WHERE photo_set_id IN (SELECT photo_set_id FROM photo_set_deleting)"
)
_EMPTY_PAGE = (
    "DELETE FROM photo_set_items WHERE photo_set_id = ? AND asset_id IN"
    " (SELECT asset_id FROM photo_set_items WHERE photo_set_id = ? LIMIT ?)"
)


def delete_pacer() -> PagePacer:
    """The pace of a delete's pages. Sets deleted together share one, so each set's pages are
    sized by what the sets before it held the writer for."""
    return PagePacer(DELETE_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)


class DeletingMixin(PhotoSetServiceBase):
    """The delete, and what is left of the ones begun."""

    async def delete(
        self,
        photo_set_id: str,
        *,
        actor: Actor,
        under_floor: int | None = None,
        recorded: bool = True,
        kept_out: ZipFile | None = None,
        pacer: PagePacer | None = None,
    ) -> None:
        """Delete the set and the grants naming it; pictures untouched. `under_floor` says why;
        `recorded=False` where the caller's own receipt is the line, as an Undo's is; `kept_out`
        is the ZIP file no scan creates a set from again; `pacer` is the one the sets deleted
        together share (`delete_pacer`)."""
        # Read before the row goes: afterwards there is no name left anywhere to write down.
        was_called = await self._name_of(photo_set_id)
        # First, so no page lands while the set empties, and a stop part way is finished later.
        async with self._db.write() as connection:
            await self.begin_delete_on(
                connection,
                photo_set_id,
                actor=actor,
                under_floor=under_floor,
                recorded=recorded,
                kept_out=kept_out,
            )
        await self._empty(photo_set_id, pacer or delete_pacer())
        async with telling(
            self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
        ) as connection:
            cursor = await connection.execute(_DELETE, (photo_set_id,))
            if cursor.rowcount and recorded:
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

    async def begin_delete_on(
        self,
        connection: Connection,
        photo_set_id: str,
        *,
        actor: Actor,
        under_floor: int | None = None,
        recorded: bool = True,
        kept_out: ZipFile | None = None,
    ) -> None:
        """A delete's first write, inside the caller's: from here on the set is off every wall and
        `delete`, now or by the task (`deleting`), finishes it."""
        await gone_from_hidden.keep(connection, "photo_set", photo_set_id)
        await connection.execute(_STOP_FILLING, (photo_set_id,))
        await connection.execute(
            _KEEP_DELETING,
            (actor.kind, actor.id, int(recorded), under_floor, self._now(), photo_set_id),
        )
        await connection.execute(_LET_GO_OF_SOURCE, (photo_set_id,))
        if kept_out is not None:
            await keep_out_on(connection, kept_out)

    async def being_deleted(self, photo_set_id: str) -> bool:
        return await self._db.fetch_one(_BEING_DELETED, (photo_set_id,)) is not None

    async def pictures_in(self, photo_set_ids: Sequence[str]) -> int:
        """How many pictures these sets hold between them, unscoped."""
        (row,) = await self._db.fetch_all(_PICTURES_IN, (json.dumps(list(photo_set_ids)),))
        return int(row["n"])

    async def pictures_left_to_let_go(self) -> int:
        """How many pictures the sets being deleted still hold."""
        (row,) = await self._db.fetch_all(_PICTURES_LEFT, ())
        return int(row["n"])

    async def deleting_left(self) -> list[Row]:
        """The deletes begun and not finished, oldest first, as each was asked (`deleting`)."""
        return list(await self._db.fetch_all(_DELETING_LEFT, ()))

    async def _empty(self, photo_set_id: str, pacer: PagePacer) -> None:
        """The set's pictures let go a paced page per write, as its deletion would let them go."""
        while True:
            size = pacer.size
            async with telling(
                self._db, whoever_sees("photo_set", photo_set_id), About.LIBRARY
            ) as connection:
                began = time.monotonic()
                cursor = await connection.execute(_EMPTY_PAGE, (photo_set_id, photo_set_id, size))
            pacer.held((time.monotonic() - began) * 1000, carried=cursor.rowcount)
            if cursor.rowcount < size:
                return
            await asyncio.sleep(pacer.pause)
