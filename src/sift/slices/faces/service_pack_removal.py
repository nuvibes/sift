# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facial fingerprints files taken in, removing one with what it brought, and its Undo.

How a removal decides what the file brought is `store_pack_removal`'s note.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from sift.kernel.access import Viewer
from sift.kernel.access.catalog import forget_kept_on, keep_for_undo_on, kept_for_undo_on
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_FACIAL_FINGERPRINTS, Subject
from sift.kernel.workbench import DOER, Preview, Recorded, Reversal, Worded
from sift.slices.faces.service_base import FaceServiceBase
from sift.slices.faces.store_pack_removal import (
    InstalledPack,
    installed_packs,
    put_back_pack_on,
    remove_pack_on,
)

log = get_logger(__name__)

#: Written and read back here alone, so it lives beside both.
PACK_REMOVED_QUEUE = "pack-removed"

#: Said by an Undo that finds the file taken in again since.
TAKEN_IN_AGAIN = "That file has been imported again since, so there's nothing to undo."


@dataclass(frozen=True, slots=True)
class PackRemoved:
    """What one removal took out, and the History line whose Undo puts it back (None when this
    library keeps no History, and so no Undo)."""

    faces: int
    waiting: int
    decision_id: str | None


class PackRemovalMixin(FaceServiceBase):
    """Listing the files taken in, and removing one."""

    async def installed_packs(self) -> list[InstalledPack]:
        """Every facial fingerprints file taken in, newest first."""
        return await installed_packs(
            self._store.database,
            folders=self._store.FOLDER_IMPORTS,
            swapped=self._store.SWAPPED_PACKS,
        )

    async def remove_pack(self, pack_id: str, *, by: str) -> PackRemoved | None:
        """Take one file out with everything it brought, pressed by `by`, with its History line
        and what its Undo needs in the same write. None where there is no such file."""
        decision_id: str | None = None
        async with self._store.database.write() as connection:
            removed = await remove_pack_on(
                connection,
                pack_id,
                folders=self._store.FOLDER_IMPORTS,
                swapped=self._store.SWAPPED_PACKS,
            )
            if removed is None:
                return None
            announce(EVERY_ADMIN, About.LIBRARY)
            if self._recorder is not None:
                decision_id = await self._recorder.record_on(
                    connection,
                    queue=PACK_REMOVED_QUEUE,
                    user_id=by,
                    via=VIA_FACIAL_FINGERPRINTS,
                    title=f"Removed the facial fingerprints file {removed.name or ''}".strip(),
                    detail="",
                    payload=json.dumps(
                        {"file": removed.name, "faces": removed.faces, "waiting": removed.waiting}
                    ),
                    subjects=[Subject(kind="person", id=one) for one in removed.people],
                )
                await keep_for_undo_on(connection, decision_id, removed.kept)
        if decision_id is None:
            # Nothing can put it back, so its pictures go now.
            await self._store.remove_entry_pictures(removed.pictures)
        log.info("faces.pack.removed", faces=removed.faces, waiting=removed.waiting)
        return PackRemoved(faces=removed.faces, waiting=removed.waiting, decision_id=decision_id)

    async def undo_pack_removal(self, receipt_id: str) -> Reversal:
        """Put a removed file back as it was, from what its removal kept."""
        async with self._store.database.write() as connection:
            kept = await kept_for_undo_on(connection, receipt_id)
            if not await put_back_pack_on(connection, kept):
                return Reversal(put_back=0, of=1, said=TAKEN_IN_AGAIN if kept else None)
            await forget_kept_on(connection, receipt_id)
            announce(EVERY_ADMIN, About.LIBRARY)
        log.info("faces.pack.put_back")
        return Reversal(put_back=1, of=1)


def _many(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


class RemovedPackRecords:
    """A removed facial fingerprints file in History, and the Undo that puts it back."""

    name = PACK_REMOVED_QUEUE
    reversible = True

    def __init__(self, service: PackRemovalMixin) -> None:
        self._service = service

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """Nothing: a fingerprint is no file."""
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> Reversal:
        """Put the file and what it brought back."""
        return await self._service.undo_pack_removal(receipt_id)

    def worded(self, recorded: Recorded) -> Worded | None:
        """ "You removed the facial fingerprints file Night Shift", and under it what went."""
        held = recorded.held()
        name, faces, waiting = held.get("file"), held.get("faces"), held.get("waiting")
        if not isinstance(faces, int) or not isinstance(waiting, int):
            return None
        which = f"the facial fingerprints file {name}" if isinstance(name, str) and name else None
        said = (DOER, f" removed {which or 'a facial fingerprints file'}")
        went = [
            *(
                [_many(faces, "face the file gave People", "faces the file gave People")]
                if faces
                else []
            ),
            *(
                [
                    _many(
                        waiting,
                        "person waiting for a matching face",
                        "people waiting for a matching face",
                    )
                ]
                if waiting
                else []
            ),
        ]
        if not went:
            return Worded(said=said)
        return Worded(said=said, more=(f"Sift also removed {' and '.join(went)}.",))
