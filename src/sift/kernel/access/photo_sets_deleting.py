# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Photo Set being deleted: on no wall, in no total and behind no id, though its pictures are
still being let go, a page per write."""

from __future__ import annotations

#: A set being deleted, kept from the first write until the last, so a stop part way is finished
#: at the next start with the line its delete owes: who asked, and whether it writes one.
CREATE_DELETING = """
CREATE TABLE IF NOT EXISTS photo_set_deleting (
  photo_set_id TEXT PRIMARY KEY REFERENCES photo_sets(id) ON DELETE CASCADE,
  actor_kind   TEXT NOT NULL,
  actor_id     TEXT,
  recorded     INTEGER NOT NULL,
  under_floor  INTEGER,
  started_at   INTEGER NOT NULL
)
"""

#: Whether any is, one row or none.
ANY_BEING_DELETED = "SELECT 1 FROM photo_set_deleting LIMIT 1"


def not_being_deleted(photo_set_id: str) -> str:
    """The rule every read of a Photo Set applies, for the set whose id is that column."""
    if not photo_set_id.replace(".", "_").isidentifier():
        raise ValueError("a Photo Set id is a column")
    return _STANDS.format(photo_set_id=photo_set_id)


_STANDS = "NOT EXISTS (SELECT 1 FROM photo_set_deleting d WHERE d.photo_set_id = {photo_set_id})"
