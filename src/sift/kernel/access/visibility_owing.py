# SPDX-License-Identifier: AGPL-3.0-or-later
"""The readers whose kept counts hold files they have since lost: a write that takes many files from
one owes those files to their counts and names them here, in place of dropping the counts. Until
the pages behind it fold the last of them, every read of the counts takes off what is owed
(`visibility_due`)."""

from __future__ import annotations

from sift.kernel.access import visibility_tables as vt

#: The readers whose counts hold files they have since lost.
CREATE = """
CREATE TABLE IF NOT EXISTS visibility_owing (
  user_id TEXT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
) WITHOUT ROWID
"""
CLEAR = "DELETE FROM visibility_owing"
#: A reader whose last owed file was folded reads their counts as they are kept.
PAID = (
    "DELETE FROM visibility_owing WHERE NOT EXISTS (SELECT 1 FROM visibility_owed o"
    " WHERE o.owed = 1 AND o.user_id = visibility_owing.user_id)"
)

# A reader losing many files in a write: named here, each file owed with the answer the counts hold,
# before its row goes or is held back. A file this write already recorded keeps what was recorded;
# one past the reader's refill is counted by it. Last, so a reader who loses nothing is not named.
_OWED = (
    "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed)"
    " SELECT v.asset_id, v.user_id, v.concealed, 1 FROM viewer_assets v"
    " WHERE v.user_id <<IS_READER>> AND v.asset_id IN (<<FILES>>)<<LOST>> AND <<WHEN>>"
    " AND NOT EXISTS (SELECT 1 FROM visibility_refill"
    " WHERE user_id = v.user_id AND v.asset_id > after)"
    " ON CONFLICT DO NOTHING"
)
_OWING = (
    "INSERT INTO visibility_owing (user_id) SELECT u.id FROM users u WHERE u.id <<IS_READER>>"
    " AND <<WHEN>> AND EXISTS (SELECT 1 FROM visibility_owed WHERE user_id = u.id"
    " AND owed = 1) ON CONFLICT DO NOTHING"
)


def lost(reader: str, files: str, when: str, *, still_theirs: bool = False) -> list[str]:
    """What the write takes from `reader` (`= NEW.user_id`, or `IN (...)`) where `when` holds:
    `files`, or with `still_theirs` those of them not in Hidden already."""
    return [
        vt._filled(
            one,
            IS_READER=reader,
            FILES=files,
            WHEN=when,
            LOST=" AND v.concealed = 0" if still_theirs else "",
        )
        for one in (_OWED, _OWING)
    ]
