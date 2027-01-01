# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from sift.kernel.db import Connection, register_schema_initializer

COMPONENT = "theater"
VERSION = 8

_CREATE_ARRANGEMENTS = """
CREATE TABLE IF NOT EXISTS theater_arrangements (
  id         TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name       TEXT NOT NULL,
  -- The layout the wall is in, or `custom` for one that was built. Kept beside the shape rather
  -- than replaced by it: a wall saved before walls could be built has only this, and it is what a
  -- shape that cannot be drawn falls back to.
  layout     TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  -- The grid, and where each cell sits in it, as JSON. Null on a wall stored under a layout name
  -- alone, which is drawn from `layout`: the name IS a shape, and the client turns it into one.
  shape      TEXT,
  -- One name to one wall, per account. Saving under a name already used is a conflict rather than
  -- a replace: a wall is several cells' worth of setting up, and quietly overwriting one because
  -- the name matched is the kind of loss somebody only notices later.
  UNIQUE(user_id, name)
)
"""

_CREATE_CELLS = """
CREATE TABLE IF NOT EXISTS theater_cells (
  arrangement_id TEXT NOT NULL REFERENCES theater_arrangements(id) ON DELETE CASCADE,
  position       INTEGER NOT NULL,
  source         TEXT NOT NULL,
  media_kind     TEXT NOT NULL,
  ordering       TEXT NOT NULL,
  end_behaviour  TEXT NOT NULL,
  -- Null means no timer: the cell moves on when the clip ends and not before. A cell of photographs
  -- always carries one, because a still has no end of its own to reach.
  timer_seconds  INTEGER,
  volume         INTEGER NOT NULL,
  -- How the source is searched, when that is a question at all.
  --
  -- Null means the ordinary answer, and nearly every cell is null. It exists because a saved search
  -- can be a SMART one (ranked by meaning rather than matched by word), and that is not an order
  -- laid over the same files, it is a different set of files entirely. A cell that took the query
  -- and dropped this would turn a search returning a couple of hundred into one returning none,
  -- and say "nothing here matches what this cell is set to", which is true and useless.
  sort           TEXT,
  -- What shape the cell is held to, or `dynamic` for the shape of whatever it is playing.
  --
  -- Free text, and not checked against a list anywhere on this side. A shape decides how the
  -- BROWSER draws a cell; the server never draws one, and the client falls back to Dynamic for a
  -- name it cannot draw. So a seventh shape is a client-only change rather than a release of both
  -- halves, and there is no second copy of the list here to drift from the one that matters.
  aspect         TEXT,
  PRIMARY KEY (arrangement_id, position)
)
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_theater_arrangements_user "
    "ON theater_arrangements(user_id, created_at)",
)


_CREATE_SESSIONS = """
CREATE TABLE IF NOT EXISTS theater_sessions (
  id             TEXT PRIMARY KEY,
  user_id        TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  session        TEXT NOT NULL,
  started_at     INTEGER NOT NULL,
  ended_at       INTEGER,
  layout         TEXT,
  cells          INTEGER,
  arrangement_id TEXT,
  sources        TEXT,
  files          INTEGER NOT NULL DEFAULT 0,
  made_at        INTEGER NOT NULL,
  UNIQUE(user_id, session)
)
"""

_SESSION_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_theater_sessions_user ON theater_sessions(user_id, started_at)"
)


_PLACES_BY_NAME_8 = {
    "center_stage": 1,
    "center_stage_two": 2,
    "center_stage_three": 3,
    "center_stage_grid": 4,
}
_RENAMED_8 = (
    ("center_stage", "single"),
    ("center_stage_two", "side_by_side"),
    ("center_stage_three", "side_by_side_by_side"),
    ("center_stage_grid", "grid"),
)
_WITH_EXTRA_CELLS_8 = "SELECT id, layout, shape FROM theater_arrangements WHERE strip > 0"
_DROP_EXTRA_CELLS_8 = "DELETE FROM theater_cells WHERE arrangement_id = ? AND position >= ?"
_RENAME_LAYOUT_8 = "UPDATE theater_arrangements SET layout = ? WHERE layout = ?"
_DROP_STRIP_8 = "ALTER TABLE theater_arrangements DROP COLUMN strip"


def _places_8(layout: str, shape: str | None) -> int | None:
    try:
        held = json.loads(shape) if shape else None
    except ValueError:
        held = None
    if isinstance(held, dict) and isinstance(held.get("slots"), list) and held["slots"]:
        return len(held["slots"])
    return _PLACES_BY_NAME_8.get(layout)


async def _only_the_grid_8(connection: Connection) -> None:
    for row in list(await connection.execute_fetchall(_WITH_EXTRA_CELLS_8)):
        places = _places_8(str(row["layout"]), row["shape"])
        if places is not None:
            await connection.execute(_DROP_EXTRA_CELLS_8, (row["id"], places))
    for old, new in _RENAMED_8:
        await connection.execute(_RENAME_LAYOUT_8, (new, old))
    await connection.execute(_DROP_STRIP_8)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_ARRANGEMENTS)
        await connection.execute(_CREATE_CELLS)
        for index in _INDEXES:
            await connection.execute(index)
        await connection.execute(_CREATE_SESSIONS)
        await connection.execute(_SESSION_INDEX)
    if 0 < on_disk < 8:
        await _only_the_grid_8(connection)


register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["identity"], baseline=7)
