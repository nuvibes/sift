# SPDX-License-Identifier: AGPL-3.0-or-later
"""Version 58's table: the names a switch to another recognition model took off faces.

A switch is many writes over hours, and which names the new model gives again is known only at its
end, so each name taken off is kept here until the match after the switch has written its line in
History (`FaceService.say_which_names_went`). Both ids are plain: a rescan cuts the face again and
the row is then read through `face_successors`, and a name about somebody deleted says nothing.
"""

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

#: The statements version 58 runs, on a new library and on one brought up to it alike.
SET_ASIDE_58 = (_CREATE_SET_ASIDE, _SET_ASIDE_BY_FILE)
