# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a Photo Set's History needs to take an act back that the act's own line cannot carry, and
what a set created from a folder still has to take in.

Admin-only by where it lives: no History line is worded from these rows, so the details typed on a
set before an edit never reach a guest. A row goes with its act, its set, or its file."""

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer

UNDO_COMPONENT = "photo_set_undo"
UNDO_VERSION = 3

#: Where each file taken out of a set stood, so Undo puts it back in its place.
_CREATE_PLACES = """
CREATE TABLE IF NOT EXISTS photo_set_places (
  event_id     TEXT NOT NULL REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  photo_set_id TEXT NOT NULL REFERENCES photo_sets(id) ON DELETE CASCADE,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  position     INTEGER,
  PRIMARY KEY (event_id, asset_id)
)
"""

#: What an edit replaced: the details text, or the cover's columns as JSON.
_CREATE_BEFORE = """
CREATE TABLE IF NOT EXISTS photo_set_before (
  event_id     TEXT PRIMARY KEY REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  photo_set_id TEXT NOT NULL REFERENCES photo_sets(id) ON DELETE CASCADE,
  field        TEXT NOT NULL,
  held         TEXT
)
"""


#: A set a person created from a folder, filled behind the press: how many photos it takes in,
#: how many are in, and the one act every page adds its files to. Kept once full, for that act.
_CREATE_FILLING = """
CREATE TABLE IF NOT EXISTS photo_set_filling (
  photo_set_id TEXT PRIMARY KEY REFERENCES photo_sets(id) ON DELETE CASCADE,
  total        INTEGER NOT NULL,
  done         INTEGER NOT NULL DEFAULT 0,
  act_id       TEXT,
  user_id      TEXT NOT NULL,
  created_at   INTEGER NOT NULL
)
"""

#: The photos chosen, in order, until the last is in: apart, so a page's count never rewrites them.
_CREATE_CHOSEN = """
CREATE TABLE IF NOT EXISTS photo_set_chosen (
  photo_set_id TEXT PRIMARY KEY REFERENCES photo_set_filling(photo_set_id) ON DELETE CASCADE,
  asset_ids    TEXT NOT NULL
)
"""

#: A set being deleted, kept from the first write until the last, so a stop part way is finished
#: at the next start with the line its delete owes: who asked, and whether it writes one.
_CREATE_DELETING = """
CREATE TABLE IF NOT EXISTS photo_set_deleting (
  photo_set_id TEXT PRIMARY KEY REFERENCES photo_sets(id) ON DELETE CASCADE,
  actor_kind   TEXT NOT NULL,
  actor_id     TEXT,
  recorded     INTEGER NOT NULL,
  under_floor  INTEGER,
  started_at   INTEGER NOT NULL
)
"""

#: The sets still filling, which a start hands back to the task.
_FILLING_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_photo_set_filling_left"
    " ON photo_set_filling(photo_set_id) WHERE done < total"
)


async def initialize_photo_set_undo(connection: Connection, on_disk: int) -> None:
    """Both tables, on a new library and on one from before Undo kept anything; then the filling."""
    await connection.execute(_CREATE_PLACES)
    await connection.execute(_CREATE_BEFORE)
    if on_disk < 2:
        await connection.execute(_CREATE_FILLING)
        await connection.execute(_CREATE_CHOSEN)
        await connection.execute(_FILLING_INDEX)
    if on_disk < 3:
        await connection.execute(_CREATE_DELETING)


register_schema_initializer(
    UNDO_COMPONENT,
    UNDO_VERSION,
    initialize_photo_set_undo,
    depends_on=["access", "content", "workbench"],
    baseline=1,
)
