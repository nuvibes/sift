# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Undo of a tag put on files by hand: off the files that press put it on and no other."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence

from sift.kernel.access import ObjectType, Repository, Viewer, bump_stamps_for_object
from sift.kernel.access.made_person import (
    FIRST_FILES,
    MADE_TAG,
    about_to_undo_made,
    files_put_on,
    let_go_of_made_tag,
)
from sift.kernel.changes import announce_taken
from sift.kernel.db import Database
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ledger import Actor, Object, record_press
from sift.kernel.log import get_logger
from sift.kernel.reach import VAULT_LOCKED, VAULT_LOCKED_MANY
from sift.kernel.vocabulary import TAGS_ON_FILES_QUEUE
from sift.kernel.workbench import (
    ASSET,
    DOER,
    Named,
    Piece,
    Preview,
    Recorded,
    Reversal,
    Worded,
    payload_held,
)
from sift.slices.tags_ratings.service import _and_the_actor

log = get_logger(__name__)

_ABOUT = "SELECT object_id FROM workbench_decisions WHERE id = ?"

_TAKE_BACK = """
DELETE FROM asset_tags
 WHERE tag_id = :tag AND source IS NULL AND decided_at = :at
   AND asset_id IN (SELECT value FROM json_each(:files))
   AND NOT EXISTS (
     SELECT 1 FROM workbench_decision_subjects s
      CROSS JOIN workbench_decisions d ON d.id = s.decision_id
      WHERE s.kind = 'asset' AND s.subject_id = asset_tags.asset_id
        AND d.queue = :queue AND d.object_id = :tag AND d.reversed_at IS NULL
        AND d.id > :receipt)
RETURNING asset_id
"""


class TagsOnFiles:
    """Takes back the receipts of tags put on files."""

    name = TAGS_ON_FILES_QUEUE
    reversible = True

    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        touched: Callable[[Sequence[str]], Awaitable[None]],
    ) -> None:
        self._db = database
        self._access = access
        self._touched = touched

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """The first few files it was put on that this viewer may still be shown."""
        files = [str(one) for one in payload_held(payload).get(FIRST_FILES) or []]
        seen = await self._access.standing_of(viewer, files)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}")
            for one in files
            if one in seen and (viewer.show_hidden or not seen[one])
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        """Take the tag off the files this press put it on, and out of the library where the press
        made it and nothing else holds it. While one of the files is in the viewer's shut Hidden
        nothing goes, so the one Undo is still whole once Hidden is open."""
        recorded = payload_held(payload)
        about = await self._db.fetch_one(_ABOUT, (receipt_id,))
        tag_id = "" if about is None else str(about["object_id"] or "")
        tag = await self._access.visible_tag(viewer, tag_id)
        if tag is None:
            return False
        files = await files_put_on(self._db, receipt_id)
        reach = await self._access.actionable_of(viewer, files)
        if reach.concealed:
            one = len(reach.concealed) == 1
            return Reversal(put_back=0, of=1, said=VAULT_LOCKED if one else VAULT_LOCKED_MANY)
        made = recorded.get(MADE_TAG) == tag_id
        if made:
            await about_to_undo_made(self._db, tag_id, "tag")
        off = await self._take_back(
            viewer,
            receipt_id,
            Object(kind="tag", id=tag_id, name=tag.name),
            recorded.get("at"),
            reach.allowed,
        )
        gone, said = False, None
        if made:
            gone, said = await let_go_of_made_tag(self._db, tag_id, tag.name)
        log.info("tags.on_files.taken_back", tag_id=tag_id, files=len(off), tag=gone)
        if not off and not gone:
            return False
        return Reversal(put_back=1, of=1, said=said)

    async def _take_back(
        self, viewer: Viewer, receipt_id: str, tag: Object, at: object, files: Sequence[str]
    ) -> list[str]:
        """The files it came off, a paced page a write."""
        off: list[str] = []
        act: str | None = None
        pacer = PagePacer(PRESS_FIRST_PAGE, most=PRESS_MOST_PAGE, target_ms=PRESS_HOLD_TARGET_MS)
        start = 0
        try:
            while start < len(files):
                page = files[start : start + pacer.size]
                start += len(page)
                async with self._db.write() as connection:
                    began = time.monotonic()
                    rows = await connection.execute_fetchall(
                        _TAKE_BACK,
                        {
                            "tag": tag.id,
                            "at": at,
                            "files": json.dumps(page),
                            "queue": self.name,
                            "receipt": receipt_id,
                        },
                    )
                    went = [str(row["asset_id"]) for row in rows]
                    if went:
                        act = await record_press(
                            connection,
                            actor=Actor.user(viewer.id),
                            verb="unlinked",
                            files=went,
                            object=tag,
                            into=act,
                            under=receipt_id,
                        )
                        told = await bump_stamps_for_object(connection, ObjectType.TAG, tag.id)
                        announce_taken(_and_the_actor(told, Actor.user(viewer.id)))
                off += went
                pacer.held((time.monotonic() - began) * 1000)
                if start < len(files):
                    await asyncio.sleep(pacer.pause)
        finally:
            if off:
                await self._touched(off)
        return off

    def worded(self, recorded: Recorded) -> Worded | None:
        """The line: the name the tag had, and the one file by its name or how many."""
        files = [one for one in recorded.subjects if one.kind == "asset"]
        if recorded.object_id is None or not files:
            return None
        where: Piece = (
            Named(kind="asset", id=files[0].id, recorded=files[0].name)
            if len(files) == 1
            else f"{len(files):,} files"
        )
        tag = Named(
            kind="tag",
            id=recorded.object_id,
            recorded=recorded.object_name,
            name_then=True,
            kind_said=True,
        )
        return Worded(said=(DOER, " added ", tag, " to ", where))
