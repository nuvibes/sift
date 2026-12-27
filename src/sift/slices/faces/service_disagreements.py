# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No over files a pass filed for somebody: its receipt, and the Undo that puts them back."""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.slices.faces.service_visibility import VisibilityMixin
from sift.slices.faces.store import FiledOff


def filed_rows(payload: str) -> tuple[str, list[FiledOff]] | None:
    """A No's receipt read back: the person and the rows it took off, or None if unreadable."""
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
    """One row of a No's receipt, as `take_filed_off` answered it."""
    return FiledOff(
        asset_id=str(asset_id),
        source=str(source),
        decided_at=None if decided_at is None else int(str(decided_at)),
        box_id=None if box_id is None else str(box_id),
    )


class DisagreementsMixin(VisibilityMixin):
    """Taking a No over filed files back."""

    async def put_filed_back(self, person_id: str, rows: Sequence[FiledOff]) -> int:
        """Undo a No: every row it took off, back as it was. How many files she is on again."""
        back = await self._store.put_filed_back(person_id, rows)
        if back:
            await self._reindexer.touched_many(back)
        return len(back)
