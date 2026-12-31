# SPDX-License-Identifier: AGPL-3.0-or-later
"""When a copy of a file going has an answer or a count to move, as the triggers on its row ask."""

from __future__ import annotations

# Whether the file of the row going is still there. A file's own delete takes its answers and counts
# whole (`_file_going`) before the cascade takes its rows, which then have nothing left to move.
_FILE_STAYS = "EXISTS (SELECT 1 FROM assets WHERE id = OLD.asset_id)"

# Whether a copy going can move an answer or a count: somebody has a row of its file, or a count
# holds one, or another copy stands that could give one. A library folder's removal takes the rows
# of its files first (`visibility_withdrawing.root_taken_first`).
_COUNTS = (
    "EXISTS (SELECT 1 FROM users u WHERE EXISTS (SELECT 1 FROM viewer_assets v"
    " WHERE v.user_id = u.id AND v.asset_id = OLD.asset_id))"
    " OR EXISTS (SELECT 1 FROM visibility_owed o WHERE o.asset_id = OLD.asset_id)"
    " OR EXISTS (SELECT 1 FROM asset_locations c CROSS JOIN library_roots r ON r.id = c.root_id"
    " WHERE c.asset_id = OLD.asset_id AND c.id <> OLD.id)"
)
# Whether the half before the delete staged it.
_STAGED = (
    "EXISTS (SELECT 1 FROM users u CROSS JOIN visibility_pending s ON s.user_id = u.id"
    " AND s.asset_id = OLD.asset_id)"
)
# Its library folder going with it, which has gone from its table by then.
_ROOT_GONE = "NOT EXISTS (SELECT 1 FROM library_roots WHERE id = OLD.root_id)"
# Its members read by a page before this write, as the counts hold them.
_READ_FIRST = (
    "EXISTS (SELECT 1 FROM visibility_members r"
    " WHERE r.asset_id = OLD.asset_id AND r.side = 0 AND r.kind = '#')"
)

#: When a copy goes with its library folder and its file is left to decide.
ROOT_GONE_WHEN = f"{_ROOT_GONE} AND {_FILE_STAYS} AND ({_COUNTS})"


def going(table: str) -> tuple[str, str]:
    """When a copy's or a membership's delete is staged before it, and put back after it."""
    if table != "asset_locations":
        return _FILE_STAYS, _FILE_STAYS
    return (
        f"{_FILE_STAYS} AND ({_COUNTS}) AND NOT ({_ROOT_GONE} AND {_READ_FIRST})",
        f"{_FILE_STAYS} AND {_STAGED} AND NOT {_ROOT_GONE}",
    )
