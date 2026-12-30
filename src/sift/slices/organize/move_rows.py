# SPDX-License-Identifier: AGPL-3.0-or-later
"""The row Sift keeps of a file's move, and what reads one."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from sift.kernel.content import Location
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.organize.receipts import MoveKind

_INSERT_MOVE = """
INSERT INTO file_moves
  (id, kind, location_id, asset_id, root_id, from_root_id, from_rel_path, from_folder_id,
   to_rel_path, to_folder_id, moved_by, moved_by_sift, reason, moved_at, undone_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
"""

MOVE_ROW = "SELECT * FROM file_moves WHERE id = ?"

MARK_UNDONE = "UPDATE file_moves SET undone_at = ? WHERE id = ? AND undone_at IS NULL"

LATEST_FOR_ASSET = """
SELECT * FROM file_moves
 WHERE asset_id = ? AND undone_at IS NULL
 ORDER BY moved_at DESC, id DESC
 LIMIT 1
"""

# The files whose last move by a rule was undone, with none by anybody since: where the rule would
# take them from. One whose bytes changed has another id, so it is not among them.
_PUT_BACK = """
SELECT back.location_id, MAX(back.undone_at) AS undone_at
  FROM file_moves back
 WHERE back.asset_id IN (SELECT value FROM json_each(?))
   AND back.kind = 'move' AND back.moved_by_sift = 1 AND back.undone_at IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM file_moves later
                    WHERE later.asset_id = back.asset_id
                      AND later.location_id = back.location_id
                      AND later.kind = 'move' AND later.undone_at IS NULL AND later.id > back.id)
 GROUP BY back.location_id
"""


async def put_back(database: Database, asset_ids: Sequence[str]) -> dict[str, int]:
    """Which copies of these files somebody's Undo took back from a rule, and when, by location."""
    rows = await database.fetch_all(_PUT_BACK, (json.dumps(list(asset_ids)),))
    return {str(row["location_id"]): int(row["undone_at"]) for row in rows}


def move_row(
    move_id: str,
    before: Location,
    after: Location,
    at: int,
    *,
    kind: MoveKind = "move",
    mover: str | None = None,
    by_sift: bool = False,
    reason: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    """The one statement that records a file's move."""
    return _INSERT_MOVE, (
        move_id,
        kind,
        after.id,
        after.asset_id,
        after.root_id,
        before.root_id,
        before.rel_path,
        before.folder_id,
        after.rel_path,
        after.folder_id,
        mover,
        int(by_sift),
        reason,
        at,
    )


def moved_outside(before: Location, after: Location, at: int) -> tuple[str, tuple[Any, ...]]:
    """The record of a move another program made, for the write in which a scan finds it: neither
    a person nor Sift is said to have made it."""
    return move_row(new_id(), before, after, at)
