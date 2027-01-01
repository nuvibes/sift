# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

_CREATE_SET_ASIDE = """
CREATE TABLE IF NOT EXISTS face_names_set_aside (
  track_id     TEXT PRIMARY KEY,
  person_id    TEXT NOT NULL,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  picture_gone INTEGER NOT NULL DEFAULT 0
)
"""

_SET_ASIDE_BY_FILE = (
    "CREATE INDEX IF NOT EXISTS ix_face_names_set_aside_asset ON face_names_set_aside(asset_id)"
)

SET_ASIDE_58 = (_CREATE_SET_ASIDE, _SET_ASIDE_BY_FILE)
