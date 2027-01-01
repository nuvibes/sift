# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

_FILE_STAYS = "EXISTS (SELECT 1 FROM assets WHERE id = OLD.asset_id)"

_COUNTS = (
    "EXISTS (SELECT 1 FROM users u WHERE EXISTS (SELECT 1 FROM viewer_assets v"
    " WHERE v.user_id = u.id AND v.asset_id = OLD.asset_id))"
    " OR EXISTS (SELECT 1 FROM visibility_owed o WHERE o.asset_id = OLD.asset_id)"
    " OR EXISTS (SELECT 1 FROM asset_locations c CROSS JOIN library_roots r ON r.id = c.root_id"
    " WHERE c.asset_id = OLD.asset_id AND c.id <> OLD.id)"
)
_STAGED = (
    "EXISTS (SELECT 1 FROM users u CROSS JOIN visibility_pending s ON s.user_id = u.id"
    " AND s.asset_id = OLD.asset_id)"
)
_ROOT_GONE = "NOT EXISTS (SELECT 1 FROM library_roots WHERE id = OLD.root_id)"
_READ_FIRST = (
    "EXISTS (SELECT 1 FROM visibility_members r"
    " WHERE r.asset_id = OLD.asset_id AND r.side = 0 AND r.kind = '#')"
)

ROOT_GONE_WHEN = f"{_ROOT_GONE} AND {_FILE_STAYS} AND ({_COUNTS})"


def going(table: str) -> tuple[str, str]:
    if table != "asset_locations":
        return _FILE_STAYS, _FILE_STAYS
    return (
        f"{_FILE_STAYS} AND ({_COUNTS}) AND NOT ({_ROOT_GONE} AND {_READ_FIRST})",
        f"{_FILE_STAYS} AND {_STAGED} AND NOT {_ROOT_GONE}",
    )
