# SPDX-License-Identifier: AGPL-3.0-or-later
"""The row Sift keeps of a file's move."""

from __future__ import annotations

from typing import Any

from sift.kernel.content import Location
from sift.kernel.ids import new_id
from sift.slices.organize.receipts import MoveKind

_INSERT_MOVE = """
INSERT INTO file_moves
  (id, kind, location_id, asset_id, root_id, from_root_id, from_rel_path, from_folder_id,
   to_rel_path, to_folder_id, moved_by, moved_by_sift, reason, moved_at, undone_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
"""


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
