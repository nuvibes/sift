# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.slices.faces.service_visibility import VisibilityMixin
from sift.slices.faces.store import FiledOff


def filed_rows(payload: str) -> tuple[str, list[FiledOff]] | None:
    try:
        recorded = json.loads(payload)
        person_id = str(recorded["person_id"])
        rows = [_filed_off(*fields) for fields in recorded["files"]]
    except (ValueError, KeyError, TypeError):
        return None
    return person_id, rows


def _filed_off(
    asset_id: object, source: object, decided_at: object, box_id: object = None
) -> FiledOff:
    return FiledOff(
        asset_id=str(asset_id),
        source=str(source),
        decided_at=None if decided_at is None else int(str(decided_at)),
        box_id=None if box_id is None else str(box_id),
    )


class DisagreementsMixin(VisibilityMixin):
    async def put_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> int:
        back = await self._store.put_filed_back(person_id, rows)
        if back:
            await self._reindexer.touched_many(back)
        return len(back)
