# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `sessions` table: server-side rows, so a logout really ends one and access is read fresh.

Only the token's hash is stored, so a stolen database yields no cookie to replay."""

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.migrations import column_exists

SESSIONS_COMPONENT = "sessions"
SESSIONS_VERSION = 7


# `locked_at` makes the lock the server's; `unlock_failures` caps PIN guesses per session.
_CREATE_SESSIONS = """
CREATE TABLE IF NOT EXISTS sessions (
  id              TEXT PRIMARY KEY,
  user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash      TEXT NOT NULL UNIQUE,
  created_at      INTEGER NOT NULL,
  last_seen_at    INTEGER NOT NULL,
  expires_at      INTEGER NOT NULL,
  locked_at       INTEGER,
  unlock_failures INTEGER NOT NULL DEFAULT 0,
  device_id       TEXT,
  client_kind     TEXT,
  home_only       INTEGER NOT NULL DEFAULT 0,
  proved_at       INTEGER NOT NULL DEFAULT 0,
  outside         INTEGER NOT NULL DEFAULT 0,
  device_name     TEXT
)
"""

# `home_only`: begun with no code by a user who owes one, so it opens nothing from outside.
# `proved_at`: when the password was last given on this session.
_ADD_DOOR = (
    ("home_only", "ALTER TABLE sessions ADD COLUMN home_only INTEGER NOT NULL DEFAULT 0"),
    ("proved_at", "ALTER TABLE sessions ADD COLUMN proved_at INTEGER NOT NULL DEFAULT 0"),
)

# The authenticator's secret is sealed under the user's password, so a copied file yields no code.
_CREATE_SIGN_IN_CODES = """
CREATE TABLE IF NOT EXISTS sign_in_codes (
  user_id      TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  secret       BLOB NOT NULL,
  nonce        BLOB NOT NULL,
  salt         BLOB NOT NULL,
  last_step    INTEGER NOT NULL DEFAULT 0,
  confirmed_at INTEGER
)
"""

_CREATE_BACKUP_CODES = """
CREATE TABLE IF NOT EXISTS backup_codes (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  code_hash TEXT NOT NULL,
  PRIMARY KEY (user_id, code_hash)
) WITHOUT ROWID
"""

# One waiting invite a guest: a new one replaces the last.
_CREATE_INVITES = """
CREATE TABLE IF NOT EXISTS invites (
  user_id    TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at INTEGER NOT NULL
)
"""

_DOOR_TABLES = (_CREATE_SIGN_IN_CODES, _CREATE_BACKUP_CODES, _CREATE_INVITES)

# Four rows an hour at most, however many tries there are.
_CREATE_FAILED = """
CREATE TABLE IF NOT EXISTS failed_sign_ins (
  hour           INTEGER NOT NULL,
  outside        INTEGER NOT NULL,
  password_right INTEGER NOT NULL,
  tries          INTEGER NOT NULL,
  last_at        INTEGER NOT NULL,
  PRIMARY KEY (hour, outside, password_right)
) WITHOUT ROWID
"""

# An admin signed in before there was a code to give: such a session stays at home.
_KEEP_ADMINS_HOME = """
UPDATE sessions SET home_only = 1
 WHERE user_id IN (SELECT id FROM users WHERE role = 'admin')
"""

# The device outlives the session, so it is a column, not the session's id.
_ADD_DEVICE = (
    ("device_id", "ALTER TABLE sessions ADD COLUMN device_id TEXT"),
    ("client_kind", "ALTER TABLE sessions ADD COLUMN client_kind TEXT"),
)

# `outside`: begun from outside the local network, for the list of devices.
_ADD_OUTSIDE = (("outside", "ALTER TABLE sessions ADD COLUMN outside INTEGER NOT NULL DEFAULT 0"),)

# `device_name`: what the browser said it is ("Chrome on Windows"), in words from a fixed list.
_ADD_NAME = (("device_name", "ALTER TABLE sessions ADD COLUMN device_name TEXT"),)

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_sessions_expires ON sessions(expires_at)",
)


async def _add_missing(connection: Connection, columns: tuple[tuple[str, str], ...]) -> None:
    """Only where missing, so a replayed step adds nothing."""
    for column, statement in columns:
        if not await column_exists(connection, "sessions", column):
            await connection.execute(statement)


async def initialize_sessions(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_SESSIONS)
        for index in _INDEXES:
            await connection.execute(index)
    if 0 < on_disk < 3:
        await _add_missing(connection, _ADD_DEVICE)
    if on_disk < 4:
        for table in _DOOR_TABLES:
            await connection.execute(table)
    if 0 < on_disk < 4:
        await _add_missing(connection, _ADD_DOOR)
        await connection.execute(_KEEP_ADMINS_HOME)
    if on_disk < 5:
        await connection.execute(_CREATE_FAILED)
    if 0 < on_disk < 6:
        await _add_missing(connection, _ADD_OUTSIDE)
    if 0 < on_disk < 7:
        await _add_missing(connection, _ADD_NAME)


register_schema_initializer(
    SESSIONS_COMPONENT,
    SESSIONS_VERSION,
    initialize_sessions,
    depends_on=["identity"],
    baseline=2,
)
