# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer

SAVE_LOG_COMPONENT = "save_log"
SAVE_LOG_VERSION = 2

_CREATE_SAVE_LOG = """
CREATE TABLE IF NOT EXISTS save_log (
  id       TEXT PRIMARY KEY,
  user_id  TEXT REFERENCES users(id)  ON DELETE CASCADE,
  asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
  saved_at INTEGER NOT NULL
)
"""

_INDEXES = ("CREATE INDEX IF NOT EXISTS ix_save_user ON save_log(user_id, saved_at)",)

_ADDED = (
    "CREATE INDEX IF NOT EXISTS ix_save_recent ON save_log(saved_at DESC, id DESC)",
    "CREATE INDEX IF NOT EXISTS ix_save_asset ON save_log(asset_id) WHERE asset_id IS NOT NULL",
)


async def initialize_save_log(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_SAVE_LOG)
        for index in _INDEXES:
            await connection.execute(index)
    if on_disk < 2:
        for index in _ADDED:
            await connection.execute(index)


register_schema_initializer(
    SAVE_LOG_COMPONENT,
    SAVE_LOG_VERSION,
    initialize_save_log,
    depends_on=["content", "identity"],
    baseline=1,
)
