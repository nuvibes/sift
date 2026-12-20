# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo Sets a person creates from the folders they chose: one set per folder, one receipt per press.

The receipt is what Undo reads: it names the sets the press created, and the acts it wrote on
them, so taking it back deletes exactly those sets and never one somebody has changed since."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import ContentStore
from sift.kernel.db import Database, IntegrityError
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import LEDGER_QUEUE
from sift.kernel.wiring import Part
from sift.kernel.workbench import DOER, Named, Preview, Recorded, Recorder, Reversal, Worded
from sift.slices.photo_sets.service import PhotoSetService

log = get_logger(__name__)

#: The receipts of these presses, and the name their Undo answers to.
QUEUE = "photo-sets-created"

#: Why a folder chosen was left without a set, in the words the client says them by.
Why = Literal["already", "no_photos", "not_found"]

#: The set already over this folder, whoever made it.
#: The receipt's moment, which "changed since" is read from.
_DECIDED_AT = "SELECT decided_at FROM workbench_decisions WHERE id = ?"

#: Whether anybody changed the set after the press: an act this press did not write or a tag
#: (which is not in the ledger), so Undo leaves it and says so. A share is asked of the access
#: layer (`_changed_since`).
_CHANGED_SINCE = """
SELECT 1 FROM photo_sets ps
 WHERE ps.id = :set
   AND (EXISTS (SELECT 1 FROM photo_set_tags t WHERE t.photo_set_id = ps.id)
        OR EXISTS (SELECT 1 FROM workbench_decisions d
                    WHERE d.queue = :ledger AND d.reversed_at IS NULL AND d.decided_at >= :at
                      AND d.id NOT IN (SELECT value FROM json_each(:own))
                      AND ((d.object_kind = 'photo_set' AND d.object_id = ps.id)
                           OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                                       WHERE s.decision_id = d.id AND s.kind = 'photo_set'
                                         AND s.subject_id = ps.id))))
"""

_STILL_THERE = "SELECT 1 FROM photo_sets WHERE id = ?"

#: Every act naming a set just created, which are the press's own: kept out of "changed since".
_OWN_ACTS = """
SELECT d.id AS id FROM workbench_decisions d
 WHERE d.queue = :ledger
   AND ((d.object_kind = 'photo_set' AND d.object_id = :set)
        OR EXISTS (SELECT 1 FROM workbench_decision_subjects s
                    WHERE s.decision_id = d.id AND s.kind = 'photo_set' AND s.subject_id = :set))
"""


@dataclass(frozen=True, slots=True)
class Created:
    id: str
    name: str
    folder_id: str


@dataclass(frozen=True, slots=True)
class Left:
    folder_id: str
    name: str
    why: Why


@dataclass(frozen=True, slots=True)
class Pressed:
    """What one press came to: the sets, the folders left and why, and the receipt to undo."""

    created: tuple[Created, ...]
    left: tuple[Left, ...]
    receipt: str | None


class SetsByHand:
    """One Photo Set from each chosen folder, and the receipts that take them back."""

    name = QUEUE
    reversible = True

    def __init__(
        self,
        *,
        database: Database,
        service: PhotoSetService,
        content: ContentStore,
        access: Repository,
        recorder: Recorder,
    ) -> None:
        self._db = database
        self._service = service
        self._content = content
        self._access = access
        self._recorder = recorder

    async def from_folders(self, viewer: Viewer, folder_ids: Sequence[str]) -> Pressed:
        """One set per folder, named after it, of the photos directly in it that this viewer may
        change; a folder already a set, with no photos, or out of reach is left and said."""
        created: list[Created] = []
        left: list[Left] = []
        own: list[str] = []
        for folder_id in dict.fromkeys(folder_ids):
            folder = await self._access.get_folder(viewer, folder_id)
            if folder is None:
                left.append(Left(folder_id, "", "not_found"))
                continue
            media = await self._content.folder_media(folder_id)
            stills = list((await self._access.actionable_of(viewer, media.still_ids)).allowed)
            if not stills:
                left.append(Left(folder_id, folder.name, "no_photos"))
                continue
            made = await self._one(viewer, folder_id, folder.name, stills)
            if made is None:
                left.append(Left(folder_id, folder.name, "already"))
                continue
            created.append(made)
            own.extend(
                str(row["id"])
                for row in await self._db.fetch_all(
                    _OWN_ACTS, {"ledger": LEDGER_QUEUE, "set": made.id}
                )
            )
        receipt = await self._receipt(viewer, created, own) if created else None
        log.info("photo_sets.created_by_hand", created=len(created), left=len(left))
        return Pressed(tuple(created), tuple(left), receipt)

    async def _one(
        self, viewer: Viewer, folder_id: str, name: str, stills: list[str]
    ) -> Created | None:
        """The set, its photos and its cover, as this person's acts; None where the folder is a
        set already, which only the folder's unique index can say without a race."""
        try:
            photo_set = await self._service.create(
                name, origin="folder", folder_id=folder_id, by_user=viewer.id
            )
        except IntegrityError:
            return None
        await self._service.add(photo_set.id, stills, actor=Actor.user(viewer.id))
        await self._service.set_cover(photo_set.id, stills[0], actor=Actor.user(viewer.id))
        return Created(photo_set.id, photo_set.name, folder_id)

    async def _receipt(self, viewer: Viewer, created: Sequence[Created], own: list[str]) -> str:
        sets = [{"id": one.id, "name": one.name, "folder_id": one.folder_id} for one in created]
        count = len(created)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return await self._recorder.record_on(
                connection,
                queue=QUEUE,
                user_id=viewer.id,
                title=f"Created {_sets(count)} from folders",  # nosemgrep: sift-no-asset-sql-outside-kernel
                detail=", ".join(one.name for one in created[:3]),
                payload=json.dumps({"sets": sets, "acts": own}),
            )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """No pictures: the line names the sets, and each set's page shows its own."""
        del viewer, payload
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> Reversal:
        """Delete the sets the press created that nobody has changed since; their photos stay."""
        held = _held(payload)
        sets = held.get("sets", [])
        own = json.dumps(held.get("acts", []))
        at_row = await self._db.fetch_one(_DECIDED_AT, (receipt_id,))
        at = 0 if at_row is None else int(at_row["decided_at"])
        gone = kept = 0
        for one in sets:
            set_id = str(one.get("id") or "")
            if not set_id or await self._db.fetch_one(_STILL_THERE, (set_id,)) is None:
                continue
            if await self._changed_since(set_id, at, own):
                kept += 1
                continue
            await self._service.delete(set_id, actor=Actor.user(viewer.id))
            gone += 1
        return Reversal(put_back=gone, of=len(sets), said=_kept_said(kept))

    async def _changed_since(self, set_id: str, at: int, own: str) -> bool:
        """Whether the set was shared, tagged or acted on by anything but its own press."""
        if await self._access.grants_on(ObjectType.PHOTO_SET, set_id):
            return True
        changed = await self._db.fetch_one(
            _CHANGED_SINCE, {"set": set_id, "ledger": LEDGER_QUEUE, "at": at, "own": own}
        )
        return changed is not None

    def worded(self, recorded: Recorded) -> Worded | None:
        """The History line of the press, for one set by its name and for several by their count."""
        sets = _held(recorded.payload).get("sets", [])
        if not sets:
            return None
        if len(sets) == 1:
            one = sets[0]
            named = Named(
                kind="photo_set", id=str(one.get("id")), recorded=one.get("name"), kind_said=True
            )
            return Worded(said=(DOER, " created ", named, " from a folder"))
        said = f" created {_sets(len(sets))} from folders"  # nosemgrep: sift-no-asset-sql-outside-kernel
        return Worded(said=(DOER, said))


def _sets(count: int) -> str:
    return "1 Photo Set" if count == 1 else f"{count:,} Photo Sets"


def _kept_said(kept: int) -> str | None:
    """Why Undo left some sets, or None where it took them all."""
    if not kept:
        return None
    if kept == 1:
        return "1 Photo Set was changed since, so it stays."
    return f"{kept:,} Photo Sets were changed since, so they stay."


def _held(payload: str) -> dict[str, list[dict[str, str]]]:
    try:
        found = json.loads(payload)
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


#: Held as a part so nothing imports this slice to reach it.
BY_HAND: Part[SetsByHand] = Part("photo_sets_by_hand")
