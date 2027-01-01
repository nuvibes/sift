# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.db import Connection, register_schema_initializer
from sift.kernel.log import get_logger
from sift.kernel.migrations import column_exists
from sift.slices.swap.requests import (
    CREATE_REQUEST_FILES,
    CREATE_REQUEST_THINGS,
    CREATE_REQUESTS,
    REQUEST_INDEXES,
)
from sift.slices.swap.sent_to_guests import CREATE_SENT, SENT_INDEXES
from sift.slices.swap.undo_plan import CREATE_UNDO_MADE, CREATE_UNDOING

log = get_logger(__name__)

COMPONENT = "swap"
VERSION = 14

_CREATE_DEVICE = """
CREATE TABLE IF NOT EXISTS swap_device (
  id             INTEGER PRIMARY KEY CHECK (id = 1),
  device_id      TEXT NOT NULL,
  key_secret_id  TEXT NOT NULL,
  created_at     INTEGER NOT NULL
)
"""

_CREATE_SESSIONS = """
CREATE TABLE IF NOT EXISTS swap_sessions (
  id            TEXT PRIMARY KEY,
  role          TEXT NOT NULL CHECK (role IN ('host', 'guest')),
  state         TEXT NOT NULL CHECK (state IN (
    'waiting', 'connected', 'offered', 'transferring', 'done', 'ended', 'failed')),
  tunnel_id     TEXT,
  peer_device   TEXT,
  token_expires INTEGER,
  chosen        TEXT NOT NULL DEFAULT '[]',
  offered_files INTEGER NOT NULL DEFAULT 0,
  wanted_files  INTEGER NOT NULL DEFAULT 0,
  sent_files    INTEGER NOT NULL DEFAULT 0,
  sent_bytes    INTEGER NOT NULL DEFAULT 0,
  rate_bps      INTEGER,
  dest_folder_id TEXT,
  started_at    INTEGER NOT NULL,
  ended_at      INTEGER,
  end_reason    TEXT,
  cut_off_at    INTEGER,
  two_way       INTEGER NOT NULL DEFAULT 0,
  back_offered  INTEGER NOT NULL DEFAULT 0,
  back_wanted   INTEGER NOT NULL DEFAULT 0,
  back_files    INTEGER NOT NULL DEFAULT 0,
  back_bytes    INTEGER NOT NULL DEFAULT 0,
  folder_id     TEXT,
  only          TEXT CHECK (only IS NULL OR only IN ('send', 'receive'))
)
"""

_CREATE_MANIFESTS = """
CREATE TABLE IF NOT EXISTS swap_manifests (
  session_id   TEXT NOT NULL REFERENCES swap_sessions(id) ON DELETE CASCADE,
  file_key     TEXT NOT NULL,
  size         INTEGER NOT NULL,
  chunk_size   INTEGER NOT NULL,
  done         TEXT NOT NULL DEFAULT '[]',
  digest       TEXT,
  staged_path  TEXT,
  updated_at   INTEGER NOT NULL,
  version      TEXT,
  PRIMARY KEY (session_id, file_key)
) WITHOUT ROWID
"""

_ADD_CUT_OFF_AT = "ALTER TABLE swap_sessions ADD COLUMN cut_off_at INTEGER"

_ADD_TWO_WAY = (
    ("two_way", "ALTER TABLE swap_sessions ADD COLUMN two_way INTEGER NOT NULL DEFAULT 0"),
    (
        "back_offered",
        "ALTER TABLE swap_sessions ADD COLUMN back_offered INTEGER NOT NULL DEFAULT 0",
    ),
    ("back_wanted", "ALTER TABLE swap_sessions ADD COLUMN back_wanted INTEGER NOT NULL DEFAULT 0"),
    ("back_files", "ALTER TABLE swap_sessions ADD COLUMN back_files INTEGER NOT NULL DEFAULT 0"),
    ("back_bytes", "ALTER TABLE swap_sessions ADD COLUMN back_bytes INTEGER NOT NULL DEFAULT 0"),
)

_ADD_FOLDER_ID = "ALTER TABLE swap_sessions ADD COLUMN folder_id TEXT"

_FILL_FOLDER_ID = """
UPDATE swap_sessions
   SET folder_id = (SELECT f.id FROM folders f
                     WHERE f.parent_id = swap_sessions.dest_folder_id
                       AND f.name = 'Swap-' || substr(swap_sessions.id, -8))
 WHERE folder_id IS NULL AND dest_folder_id IS NOT NULL
"""

_ADD_VERSION = "ALTER TABLE swap_manifests ADD COLUMN version TEXT"

_CREATE_RECEIPTS = """
CREATE TABLE IF NOT EXISTS swap_receipts (
  session_id  TEXT PRIMARY KEY REFERENCES swap_sessions(id) ON DELETE CASCADE,
  body        TEXT NOT NULL DEFAULT '{}',
  written_at  INTEGER NOT NULL,
  undone_at   INTEGER,
  undo        TEXT
) WITHOUT ROWID
"""

_INDEXES_6 = (
    "CREATE INDEX IF NOT EXISTS ix_swap_sessions_peer ON swap_sessions(peer_device)",
    "CREATE INDEX IF NOT EXISTS ix_swap_sessions_tunnel ON swap_sessions(tunnel_id, ended_at)",
)

_CREATE_LANDED_AS = """
CREATE TABLE IF NOT EXISTS swap_landed_as (
  identity   TEXT PRIMARY KEY,
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  landed_at  INTEGER NOT NULL
) WITHOUT ROWID
"""

_INDEX_LANDED_AS = "CREATE INDEX IF NOT EXISTS ix_swap_landed_as_asset ON swap_landed_as(asset_id)"

_DROP_LANDED_AS = "DROP TABLE IF EXISTS swap_landed_as"
_CREATE_LANDED_AS_8 = """
CREATE TABLE IF NOT EXISTS swap_landed_as (
  device     TEXT NOT NULL,
  identity   TEXT NOT NULL,
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  landed_at  INTEGER NOT NULL,
  PRIMARY KEY (device, identity)
) WITHOUT ROWID
"""

_CREATE_PARTNERS = """
CREATE TABLE IF NOT EXISTS swap_partners (
  device       TEXT PRIMARY KEY,
  name         TEXT,
  first_at     INTEGER NOT NULL,
  last_at      INTEGER NOT NULL,
  swaps        INTEGER NOT NULL DEFAULT 1,
  last_session TEXT NOT NULL
) WITHOUT ROWID
"""

_ADD_ONLY = "ALTER TABLE swap_sessions ADD COLUMN only TEXT CHECK (only IS NULL OR only IN ('send', 'receive'))"

_CREATE_LANDINGS = """
CREATE TABLE IF NOT EXISTS swap_landings (
  session_id  TEXT NOT NULL REFERENCES swap_sessions(id) ON DELETE CASCADE,
  file_key    TEXT NOT NULL,
  folder_id   TEXT NOT NULL,
  name        TEXT NOT NULL,
  identity    TEXT NOT NULL,
  size        INTEGER NOT NULL,
  started_at  INTEGER NOT NULL,
  PRIMARY KEY (session_id, file_key)
) WITHOUT ROWID
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_swap_sessions_state ON swap_sessions(state)",
    "CREATE INDEX IF NOT EXISTS ix_swap_manifests_age ON swap_manifests(updated_at)",
)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_DEVICE)
        await connection.execute(_CREATE_SESSIONS)
        await connection.execute(_CREATE_MANIFESTS)
        for statement in _INDEXES:
            await connection.execute(statement)
    if 0 < on_disk < 2:
        await connection.execute(_ADD_CUT_OFF_AT)
    if 0 < on_disk < 3:
        await _add_two_way(connection)
    if 0 < on_disk < 4:
        await _add_folder_id(connection)
    if 0 < on_disk < 5 and not await column_exists(connection, "swap_manifests", "version"):
        await connection.execute(_ADD_VERSION)
    await _receipts_and_landings(connection, on_disk)
    if on_disk < 13:
        await _requests(connection)
    if on_disk < 14:
        await _asked_and_sent(connection)


async def _receipts_and_landings(connection: Connection, on_disk: int) -> None:
    if on_disk < 6:
        await connection.execute(_CREATE_RECEIPTS)
        for statement in _INDEXES_6:
            await connection.execute(statement)
    if on_disk < 7:
        await connection.execute(_CREATE_LANDED_AS_8)
        await connection.execute(_INDEX_LANDED_AS)
    if 0 < on_disk < 8:
        await _key_landed_as_by_device(connection)
    if on_disk < 9:
        await connection.execute(_CREATE_PARTNERS)
    if 0 < on_disk < 10 and not await column_exists(connection, "swap_sessions", "only"):
        await connection.execute(_ADD_ONLY)
    if on_disk < 11:
        await connection.execute(_CREATE_LANDINGS)
    if on_disk < 12:
        await connection.execute(CREATE_UNDOING)
        await connection.execute(CREATE_UNDO_MADE)


async def _requests(connection: Connection) -> None:
    await connection.execute(CREATE_REQUESTS)
    await connection.execute(CREATE_REQUEST_FILES)
    for statement in REQUEST_INDEXES:
        await connection.execute(statement)


async def _asked_and_sent(connection: Connection) -> None:
    await connection.execute(CREATE_REQUEST_THINGS)
    await connection.execute(CREATE_SENT)
    for statement in SENT_INDEXES:
        await connection.execute(statement)


async def _key_landed_as_by_device(connection: Connection) -> None:
    found = list(await connection.execute_fetchall("SELECT COUNT(*) AS n FROM swap_landed_as"))
    await connection.execute(_DROP_LANDED_AS)
    await connection.execute(_CREATE_LANDED_AS_8)
    await connection.execute(_INDEX_LANDED_AS)
    if found and int(found[0]["n"]):
        log.info("swap.landed_as_dropped", rows=int(found[0]["n"]))


async def _add_two_way(connection: Connection) -> None:
    have = {
        str(row["name"])
        for row in await connection.execute_fetchall("PRAGMA table_info(swap_sessions)")
    }
    for name, statement in _ADD_TWO_WAY:
        if name not in have:
            await connection.execute(statement)


async def _add_folder_id(connection: Connection) -> None:
    if not await column_exists(connection, "swap_sessions", "folder_id"):
        await connection.execute(_ADD_FOLDER_ID)
    await connection.execute(_FILL_FOLDER_ID)
    found = list(
        await connection.execute_fetchall(
            "SELECT COUNT(*) AS n FROM swap_sessions WHERE folder_id IS NOT NULL"
        )
    )
    log.info("swap.folders_known", swaps=int(found[0]["n"]))


register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["content"], baseline=1)
