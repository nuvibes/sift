# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the end of a file takes out of the face references: the file's name, and nothing else.

A reference picture outlives the appearance it was cut from, so `face_references.asset_id` carries no
foreign key: a cascade would throw away what somebody taught Sift. What ends with the file is the
claim that a rescan of it may take the reference back (`FaceStore.claim_references_in`), so the id is
set to NULL, as it is for a reference that never came from a file here.

`track_id` stays, though the appearance it names went with the file: a NULL there reads as orphaned by
a rescan, and the next match would hand the picture to some other file.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.db import Database
from sift.kernel.forgetting import register_forgetting

# A pass over the index, which holds the file's id: the table holds a face's numbers in every row.
_FILED_FROM = """
SELECT id FROM face_references INDEXED BY ix_face_references_asset
 WHERE asset_id IN (SELECT value FROM json_each(?))
"""
_FORGET_THE_FILE = """
UPDATE face_references SET asset_id = NULL
 WHERE id IN (SELECT value FROM json_each(?)) AND asset_id IN (SELECT value FROM json_each(?))
RETURNING id
"""


class ForgetReferenceFiles:
    """Clearing a deleted file's id off the reference pictures filed from it."""

    name = "face-references"

    tables = ("face_references",)

    def __init__(self, database: Database) -> None:
        self._database = database

    async def forget(self, asset_ids: Sequence[str]) -> int:
        # The registry hands over ids whose asset row is already committed away; that contract
        # is the whole guard, as it is for every other forgetting here.
        gone = json.dumps(list(asset_ids))
        filed = [str(row["id"]) for row in await self._database.fetch_all(_FILED_FROM, (gone,))]
        # Most files filed no reference, and those take no turn of the writer.
        if not filed:
            return 0
        async with self._database.write() as connection:
            rows = await connection.execute_fetchall(_FORGET_THE_FILE, (json.dumps(filed), gone))
        return len(list(rows))


register_forgetting(ForgetReferenceFiles.name, ForgetReferenceFiles.tables, ForgetReferenceFiles)
