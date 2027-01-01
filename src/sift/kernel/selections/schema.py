# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer

COMPONENT = "selections"
VERSION = 1

_CREATE = (
    """
CREATE TABLE IF NOT EXISTS selections (
  id          TEXT PRIMARY KEY,
  user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  -- Which wall it was made on, in the client's words: a new one there takes this one's place.
  wall        TEXT NOT NULL,
  created_at  INTEGER NOT NULL,
  -- What the wall counted while the list is being written, then how many files are in it.
  files       INTEGER NOT NULL,
  -- What the wall was asked, until its files are listed.
  question    TEXT,
  -- Whether Hidden was open at the press, and how it hides what's in it.
  show_hidden INTEGER NOT NULL,
  concealment TEXT NOT NULL,
  -- The task listing its files, then the last one that acted on them.
  job_id      TEXT,
  dropped     INTEGER NOT NULL DEFAULT 0
)
""",
    """
CREATE TABLE IF NOT EXISTS selection_pages (
  selection_id TEXT NOT NULL REFERENCES selections(id) ON DELETE CASCADE,
  page         INTEGER NOT NULL,
  files        TEXT NOT NULL,
  PRIMARY KEY (selection_id, page)
)
""",
    "CREATE INDEX IF NOT EXISTS ix_selections_user ON selections(user_id)",
)


async def _initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        for statement in _CREATE:
            await connection.execute(statement)


register_schema_initializer(COMPONENT, VERSION, _initialize, depends_on=["identity"], baseline=1)
