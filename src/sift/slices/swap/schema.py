# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a swap records: this install's device, each session, each file's received chunks, the
receipt each side keeps when a swap ends, and the identity each landed file was offered under.

The token's secret is never stored, and no row holds a peer's address. A session counts both
ways: the sending columns are host to guest, the `back_` columns guest to host.
"""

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

# `CHECK (id = 1)`: one install, one device id.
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

# When a tunnel cut the session off, or NULL: a column, since rebuilding the table would cascade
# its DROP into every verified chunk.
_ADD_CUT_OFF_AT = "ALTER TABLE swap_sessions ADD COLUMN cut_off_at INTEGER"

# The second direction, added a column at a time where missing, for the same reason.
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

# The folder a swap made for what it landed, by id, so a rename does not lose it.
_ADD_FOLDER_ID = "ALTER TABLE swap_sessions ADD COLUMN folder_id TEXT"

# Before the column: the folder named `Swap-<short id>` in the chosen folder, if still there.
_FILL_FOLDER_ID = """
UPDATE swap_sessions
   SET folder_id = (SELECT f.id FROM folders f
                     WHERE f.parent_id = swap_sessions.dest_folder_id
                       AND f.name = 'Swap-' || substr(swap_sessions.id, -8))
 WHERE folder_id IS NULL AND dest_folder_id IS NOT NULL
"""

# The sender's version of the file, for a sender that checks the whole at the end (`pieces`).
_ADD_VERSION = "ALTER TABLE swap_manifests ADD COLUMN version TEXT"

# The receipt of each side of a swap, written when it ends: what landed or was sent per group, and
# its Undo once pressed. The session's own row keeps the counts; this keeps the rest.
_CREATE_RECEIPTS = """
CREATE TABLE IF NOT EXISTS swap_receipts (
  session_id  TEXT PRIMARY KEY REFERENCES swap_sessions(id) ON DELETE CASCADE,
  body        TEXT NOT NULL DEFAULT '{}',
  written_at  INTEGER NOT NULL,
  undone_at   INTEGER,
  undo        TEXT
) WITHOUT ROWID
"""

# Earlier swaps with a device, and the last rate through a tunnel, are read by these.
_INDEXES_6 = (
    "CREATE INDEX IF NOT EXISTS ix_swap_sessions_peer ON swap_sessions(peer_device)",
    "CREATE INDEX IF NOT EXISTS ix_swap_sessions_tunnel ON swap_sessions(tunnel_id, ended_at)",
)

# The identity each landed file was offered under: the sender's own bytes, which the strip on
# both sides changes, so the next offer of the same original is known for what it is.
_CREATE_LANDED_AS = """
CREATE TABLE IF NOT EXISTS swap_landed_as (
  identity   TEXT PRIMARY KEY,
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  landed_at  INTEGER NOT NULL
) WITHOUT ROWID
"""

_INDEX_LANDED_AS = "CREATE INDEX IF NOT EXISTS ix_swap_landed_as_asset ON swap_landed_as(asset_id)"

# Version 8: the identity is the sending device's word, kept per device. A row of version 7 says
# nothing of which device's swap wrote it, so it cannot be kept as any one device's and goes: the
# next offer of that file is judged by its fingerprints alone.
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

# Version 9: the devices met in a swap whose code both people said matches. Never an address,
# a port or a token: only the device's id, the name this side's admin gave it (never what the
# device calls itself), and when and how often. Forgetting one deletes its row; the sessions
# stay, so History still says what each swap did.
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

# Version 10: a swap one way from the guest to the host. `only` is what THIS side does in a
# session that is otherwise kept as one both ways (`two_way`): 'receive' on a host that offered
# nothing, 'send' on the guest that joined it. NULL for an exchange and the ordinary one way.
_ADD_ONLY = "ALTER TABLE swap_sessions ADD COLUMN only TEXT CHECK (only IS NULL OR only IN ('send', 'receive'))"

# Version 11: a landing about to copy a file into the library, written before the copy and
# deleted in the transaction that writes the file's `added` line. One left behind is a landing a
# stop of Sift cut between the two: the next start claims the file it names by its folder, its
# name and the identity of its bytes, or nothing (`leftovers.repair_landings`).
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
    # The boot step ends every session a restart interrupted, by state.
    "CREATE INDEX IF NOT EXISTS ix_swap_sessions_state ON swap_sessions(state)",
    # The week's sweep reads manifests oldest first.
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
    """Versions 6 to 12: receipts, the identities files landed as kept per device, partners,
    the one-way column, the landings under way and the Undos under way."""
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
    """Version 13: a guest's requests for a swap and the files each names."""
    await connection.execute(CREATE_REQUESTS)
    await connection.execute(CREATE_REQUEST_FILES)
    for statement in REQUEST_INDEXES:
        await connection.execute(statement)


async def _asked_and_sent(connection: Connection) -> None:
    """Version 14: the things a request names besides files, and the files each guest was sent
    in the swaps their requests opened."""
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


# `users` is named in a request's foreign key without a dependency, as in `user_state`.
register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["content"], baseline=1)
