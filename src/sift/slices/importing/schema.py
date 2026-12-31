# SPDX-License-Identifier: AGPL-3.0-or-later
"""What one folder answers differently from the rest of the library, and which work was called off.

An absent folder answer follows the library's setting, keyed by the same setting key.
"""

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer

COMPONENT = "importing"
VERSION = 2

# Cascades from the root, so a later folder with the same id inherits no old answer.
_CREATE_ROOT_PREFS = """
CREATE TABLE IF NOT EXISTS root_import_prefs (
  root_id    TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
  key        TEXT NOT NULL,
  value      TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(root_id, key)
)
"""

# Whether a product's older files are left alone: called off by a person since `since`, or asked
# for again then. No row: never called off.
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
