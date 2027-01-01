# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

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

ANY_BEING_DELETED = "SELECT 1 FROM photo_set_deleting LIMIT 1"


def not_being_deleted(photo_set_id: str) -> str:
    if not photo_set_id.replace(".", "_").isidentifier():
        raise ValueError("a Photo Set id is a column")
    return _STANDS.format(photo_set_id=photo_set_id)


_STANDS = "NOT EXISTS (SELECT 1 FROM photo_set_deleting d WHERE d.photo_set_id = {photo_set_id})"
