# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.db import Database
from sift.kernel.forgetting import register_forgetting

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
    name = "face-references"

    tables = ("face_references",)

    def __init__(self, database: Database) -> None:
        self._database = database

    async def forget(self, asset_ids: Sequence[str]) -> int:
        gone = json.dumps(list(asset_ids))
        filed = [str(row["id"]) for row in await self._database.fetch_all(_FILED_FROM, (gone,))]
        if not filed:
            return 0
        async with self._database.write() as connection:
            rows = await connection.execute_fetchall(_FORGET_THE_FILE, (json.dumps(filed), gone))
        return len(list(rows))


register_forgetting(ForgetReferenceFiles.name, ForgetReferenceFiles.tables, ForgetReferenceFiles)
