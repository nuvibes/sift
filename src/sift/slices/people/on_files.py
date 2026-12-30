# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Undo of a person put on files by hand.

It takes off the files that press put her on and no other: a file she was taken off and put on
again since is the later press's, and one where a face names her now keeps her by that face.
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence

from sift.kernel.access import (
    ObjectType,
    Repository,
    Viewer,
    bump_stamps_for_object,
)
from sift.kernel.access.catalog import forget_kept_on, kept_for_undo_on
from sift.kernel.access.made_person import (
    FIRST_FILES,
    MADE_FOR_THIS,
    about_to_undo_made,
    files_put_on,
    let_go_of_made,
)
from sift.kernel.changes import announce_taken
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, record_press
from sift.kernel.log import get_logger
from sift.kernel.reach import VAULT_LOCKED, VAULT_LOCKED_MANY
from sift.kernel.vocabulary import PEOPLE_ON_FILES_QUEUE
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
from sift.slices.people.service_base import _and_the_actor
from sift.slices.people.service_files import _in_paced_pages

log = get_logger(__name__)

_ABOUT = "SELECT object_id FROM workbench_decisions WHERE id = ?"

_TAKE_BACK = """
DELETE FROM asset_people
 WHERE person_id = :person AND source IS NULL AND decided_at = :at
   AND asset_id IN (SELECT value FROM json_each(:files))
   AND NOT EXISTS (SELECT 1 FROM face_tracks t
                    WHERE t.asset_id = asset_people.asset_id AND +t.person_id = :person)
   AND NOT EXISTS (
     SELECT 1 FROM workbench_decision_subjects s
      CROSS JOIN workbench_decisions d ON d.id = s.decision_id
      WHERE s.kind = 'asset' AND s.subject_id = asset_people.asset_id
        AND d.queue = :queue AND d.object_id = :person AND d.reversed_at IS NULL
        AND d.id > :receipt)
RETURNING asset_id
"""

_REFUSE_AGAIN = """
INSERT INTO asset_person_refusals (asset_id, person_id, refused_at)
SELECT json_extract(value, '$[0]'), ?, json_extract(value, '$[1]') FROM json_each(?) WHERE true
    ON CONFLICT(asset_id, person_id) DO NOTHING
"""


class OnFiles:
    """Takes back the receipts of people put on files."""

    name = PEOPLE_ON_FILES_QUEUE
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
        """The first few files she was put on that this viewer may still be shown."""
        files = [str(one) for one in payload_held(payload).get(FIRST_FILES) or []]
        seen = await self._access.standing_of(viewer, files)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}")
            for one in files
            if one in seen and (viewer.show_hidden or not seen[one])
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        """Take her off the files this press put her on, and out of the library where the press
        made her and nothing else is kept for her. While one of the files is in the viewer's shut
        Hidden nothing goes, so the one Undo is still whole once Hidden is open."""
        recorded = payload_held(payload)
        about = await self._db.fetch_one(_ABOUT, (receipt_id,))
        person_id = "" if about is None else str(about["object_id"] or "")
        person = await self._access.visible_person(viewer, person_id)
        if person is None:
            return False
        files = await files_put_on(self._db, receipt_id)
        reach = await self._access.actionable_of(viewer, files)
        if reach.concealed:
            one = len(reach.concealed) == 1
            return Reversal(put_back=0, of=1, said=VAULT_LOCKED if one else VAULT_LOCKED_MANY)
        # The line follows a merge, so it may be about somebody the press never made.
        made = recorded.get(MADE_FOR_THIS) == person_id
        if made:
            await about_to_undo_made(self._db, person_id)
        off = await self._take_back(
            viewer,
            receipt_id,
            Object(kind="person", id=person_id, name=person.name),
            recorded,
            reach.allowed,
        )
        gone, said = False, None
        if made:
            gone, said = await let_go_of_made(self._db, person_id, person.name)
        log.info("people.on_files.taken_back", person_id=person_id, files=len(off), person=gone)
        if not off and not gone:
            return False
        return Reversal(put_back=1, of=1, said=said)

    async def _take_back(
        self,
        viewer: Viewer,
        receipt_id: str,
        person: Object,
        recorded: Mapping[str, object],
        files: Sequence[str],
    ) -> list[str]:
        """The files she came off, a paced page a write, each refused as it was before the press."""
        async with self._db.read() as connection:
            kept = await kept_for_undo_on(connection, receipt_id)
        refused = {str(one["asset"]): one["refused_at"] for one in kept}
        off: list[str] = []
        acts: dict[str, str] = {}

        async def write_page(page: list[str]) -> float:
            async with self._db.write() as connection:
                began = time.monotonic()
                rows = await connection.execute_fetchall(
                    _TAKE_BACK,
                    {
                        "person": person.id,
                        "at": recorded.get("at"),
                        "files": json.dumps(page),
                        "queue": self.name,
                        "receipt": receipt_id,
                    },
                )
                went = [str(row["asset_id"]) for row in rows]
                again = [(one, refused[one]) for one in went if one in refused]
                if again:
                    await connection.execute(_REFUSE_AGAIN, (person.id, json.dumps(again)))
                if went:
                    taken = await record_press(
                        connection,
                        actor=Actor.user(viewer.id),
                        verb="unlinked",
                        files=went,
                        object=person,
                        into=acts.get(person.id),
                        under=receipt_id,
                    )
                    acts[person.id] = taken
                    told = await bump_stamps_for_object(connection, ObjectType.PERSON, person.id)
                    announce_taken(_and_the_actor(told, Actor.user(viewer.id)))
            off.extend(went)
            return (time.monotonic() - began) * 1000

        try:
            await _in_paced_pages(files, write_page)
        finally:
            if off:
                await self._touched(off)
        async with self._db.write() as connection:
            await forget_kept_on(connection, receipt_id)
        return off

    def worded(self, recorded: Recorded) -> Worded | None:
        """The line: the name she had, and the one file by its name or how many."""
        files = [one for one in recorded.subjects if one.kind == "asset"]
        if recorded.object_id is None or not files:
            return None
        where: Piece = (
            Named(kind="asset", id=files[0].id, recorded=files[0].name)
            if len(files) == 1
            else f"{len(files):,} files"
        )
        her = Named(
            kind="person", id=recorded.object_id, recorded=recorded.object_name, name_then=True
        )
        return Worded(said=(DOER, " named ", her, " in ", where))
