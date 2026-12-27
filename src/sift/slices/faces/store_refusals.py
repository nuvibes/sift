# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of faces refused as one person in one write, its receipt in it."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import NamedTuple

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.store_grouping import forget_confirmation_on, remember_confirmation_on
from sift.slices.faces.store_records import Stamp, now_ms
from sift.slices.faces.store_references import drop_references_on
from sift.slices.faces.store_removals import forget_rejection_on, reject_on
from sift.slices.faces.store_tracks import TracksStore, put_name_back_on

#: What a page's receipt is handed inside its write: the faces refused, and the reference rows
#: that went with them.
OnRefused = Callable[[Connection, Sequence[str], Sequence[dict[str, object]]], Awaitable[None]]

_STILL_THERE = "SELECT id FROM face_tracks WHERE id IN (SELECT value FROM json_each(?))"

_STILL_UNNAMED = (
    "SELECT id, asset_id FROM face_tracks"
    " WHERE person_id IS NULL AND id IN (SELECT value FROM json_each(?))"
)


class GoingBack(NamedTuple):
    """One refused face and the name an Undo puts back on it, as its receipt kept it."""

    track_id: str
    attribution: Attribution
    confidence: float | None
    named_by: NamedBy | None
    #: When the name was given, as the receipt kept it; `Stamp.NOW` where it kept none.
    named_at: int | Stamp | None


class RefusalsStore(TracksStore):
    """The No over a run of one person's faces, a page a write."""

    async def refuse_page(
        self,
        person_id: str,
        track_ids: Sequence[str],
        digests: Mapping[str, Sequence[str]],
        *,
        receipt: OnRefused | None = None,
    ) -> list[str]:
        """Refuse these faces as this person: the name stops being re-applied, the pictures each
        gave them go, the refusal is remembered. The faces refused; one gone since is left out.
        `digests` is each face's pictures, read before the write (`picture_digests`)."""
        refused: list[str] = []
        went: list[dict[str, object]] = []
        when = now_ms()
        async with self._db.write() as connection:
            rows = await connection.execute_fetchall(_STILL_THERE, (json.dumps(list(track_ids)),))
            there = {str(row["id"]) for row in rows}
            for track_id in track_ids:
                if track_id not in there:
                    continue
                await forget_confirmation_on(connection, track_id, person_id)
                await drop_references_on(
                    connection, person_id, track_id, digests.get(track_id, ()), went
                )
                await reject_on(connection, track_id, person_id, when)
                refused.append(track_id)
            if refused:
                # The questions these answered leave Faces on every admin's other tabs.
                announce(EVERY_ADMIN, About.LIBRARY)
                if receipt is not None:
                    await receipt(connection, refused, went)
        return refused

    async def unrefuse_page(self, person_id: str, faces: Sequence[GoingBack]) -> list[str]:
        """Take a page of refusals back in one write: the refusal forgotten, the name on each face
        as it stood. The files of the faces that went back; one named since is left alone."""
        files: list[str] = []
        now = now_ms()
        async with self._db.write() as connection:
            rows = await connection.execute_fetchall(
                _STILL_UNNAMED, (json.dumps([face.track_id for face in faces]),)
            )
            unnamed = {str(row["id"]): str(row["asset_id"]) for row in rows}
            for face in faces:
                if face.track_id not in unnamed:
                    continue
                await forget_rejection_on(connection, face.track_id, person_id)
                if face.attribution is Attribution.CONFIRMED:
                    await remember_confirmation_on(connection, face.track_id, person_id)
                await put_name_back_on(
                    connection,
                    face.track_id,
                    person_id,
                    confidence=face.confidence,
                    attribution=face.attribution,
                    named_by=face.named_by,
                    when=now if face.named_at is Stamp.NOW else face.named_at,
                )
                files.append(unnamed[face.track_id])
            if files:
                # The names come back on every admin's other tabs.
                announce(EVERY_ADMIN, About.LIBRARY)
        return files
