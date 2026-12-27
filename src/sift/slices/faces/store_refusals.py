# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of faces refused as one person in one write, its receipt in it."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection
from sift.slices.faces.store_grouping import forget_confirmation_on
from sift.slices.faces.store_records import now_ms
from sift.slices.faces.store_references import drop_references_on
from sift.slices.faces.store_removals import reject_on
from sift.slices.faces.store_tracks import TracksStore

#: What a page's receipt is handed inside its write: the faces refused, and the reference rows
#: that went with them.
OnRefused = Callable[[Connection, Sequence[str], Sequence[dict[str, object]]], Awaitable[None]]

_STILL_THERE = "SELECT id FROM face_tracks WHERE id IN (SELECT value FROM json_each(?))"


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
