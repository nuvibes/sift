# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer

COMPONENT = "importing"
VERSION = 2

_CREATE_ROOT_PREFS = """
CREATE TABLE IF NOT EXISTS root_import_prefs (
  root_id    TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  key        TEXT NOT NULL,
  value      TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(root_id, key)
)
"""

_CREATE_CALLED_OFF = """
CREATE TABLE IF NOT EXISTS older_work_called_off (
  product    TEXT PRIMARY KEY,
  called_off INTEGER NOT NULL CHECK(called_off IN (0, 1)),
  since      INTEGER NOT NULL
) WITHOUT ROWID
"""


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_ROOT_PREFS)
    if on_disk < 2:
        await connection.execute(_CREATE_CALLED_OFF)


register_schema_initializer(COMPONENT, VERSION, initialize, baseline=1)
