# SPDX-License-Identifier: AGPL-3.0-or-later
"""The keys a wall of files is sorted by, kept per viewer who is not an admin.

A row per stored verdict of such a viewer, carrying the file's keys, and an index per order led by
the viewer: a sorted page or a place on it walks that viewer's rows alone, so its cost follows what
they may see and no other file. An admin holds no row and reads the library's own indexes. Kept by
triggers on the verdict, the file, its last edit and the users, in the write that changes any of
them; checked at every start after the verdict's own check.
"""

from __future__ import annotations

from sift.kernel.access import viewer_leftover
from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists

log = get_logger(__name__)

COMPONENT = "viewer_orders"
VERSION = 3

TABLE = "viewer_order_keys"

# No reference to the file: the verdict's row goes first and takes this one with it, and a
# reference with no index led by the file would scan every row here for each file removed.
_CREATE = """
CREATE TABLE IF NOT EXISTS viewer_order_keys (
  user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id    TEXT NOT NULL,
  added_at    INTEGER NOT NULL,
  name        TEXT,
  duration_ms INTEGER,
  size_bytes  INTEGER,
  edited_at   INTEGER,
  PRIMARY KEY (user_id, asset_id)
) WITHOUT ROWID
"""

#: The index each order walks, by the key it leads with after the viewer.
INDEXES: dict[str, str] = {
    "added_at": "ix_viewer_order_added",
    "name": "ix_viewer_order_name",
    "duration_ms": "ix_viewer_order_duration",
    "size_bytes": "ix_viewer_order_size",
    "edited_at": "ix_viewer_order_edited",
}

#: How many of an id's last characters spread it over the shuffle, and the letters an id is made of.
SPREAD_LETTERS = 5
LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

#: A file's place among `32 ** SPREAD_LETTERS`, from its id's last characters, the last leading:
#: files imported together differ there first, so they fall far apart. A letter not in `LETTERS`
#: counts as the last of them.
SPREAD = "|".join(
    f"((instr('{LETTERS}',substr(asset_id,-{n},1))-1&31)<<{5 * (SPREAD_LETTERS - n)})"
    for n in range(1, SPREAD_LETTERS + 1)
)
SHUFFLED_INDEX = "ix_viewer_order_shuffled"

_CREATE_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_viewer_order_added"
    " ON viewer_order_keys(user_id, added_at, asset_id)",
    "CREATE INDEX IF NOT EXISTS ix_viewer_order_name ON viewer_order_keys(user_id, name, asset_id)",
    "CREATE INDEX IF NOT EXISTS ix_viewer_order_duration"
    " ON viewer_order_keys(user_id, duration_ms, asset_id)",
    "CREATE INDEX IF NOT EXISTS ix_viewer_order_size"
    " ON viewer_order_keys(user_id, size_bytes, asset_id)",
    # Sparse, as the moments are: the Edited order walks the edited files and no others.
    "CREATE INDEX IF NOT EXISTS ix_viewer_order_edited"
    " ON viewer_order_keys(user_id, edited_at, added_at, asset_id) WHERE edited_at IS NOT NULL",
    f"CREATE INDEX IF NOT EXISTS {SHUFFLED_INDEX}"
    f" ON viewer_order_keys(user_id, ({SPREAD}), asset_id)",
)

#: A file's keys as the library's own orders read them (`asset_orders._ORDER_TAILS`).
_KEYS = (
    "a.added_at, COALESCE(a.filename_sort, a.original_filename), a.duration_ms, a.size_bytes,"
    " (SELECT e.edited_at FROM asset_edits e WHERE e.asset_id = a.id)"
)
_COLUMNS = "user_id, asset_id, added_at, name, duration_ms, size_bytes, edited_at"

#: The rows owed: one per verdict of a viewer who is not an admin.
_EXPECTED = (
    f"SELECT v.user_id, v.asset_id, {_KEYS}"  # noqa: S608
    " FROM users u CROSS JOIN viewer_assets v ON v.user_id = u.id"
    " CROSS JOIN assets a ON a.id = v.asset_id WHERE u.role <> 'admin'"
)
_FILL = f"INSERT INTO viewer_order_keys ({_COLUMNS}) {_EXPECTED}"
_CLEAR = "DELETE FROM viewer_order_keys"

_NOT_AN_ADMIN = "(SELECT u.role FROM users u WHERE u.id = {}) <> 'admin'"
#: Every viewer's row for one file: a seek per viewer who is not an admin, shown the file or not.
_ROWS_OF_FILE = "asset_id = {} AND user_id IN (SELECT u.id FROM users u WHERE u.role <> 'admin')"
_SET_EDITED = "UPDATE viewer_order_keys SET edited_at = {} WHERE " + _ROWS_OF_FILE + ";"  # noqa: S608

#: Name, table and text of each trigger.
TRIGGERS: tuple[tuple[str, str, str], ...] = (
    (
        "viewer_orders_shown",
        "viewer_assets",
        "AFTER INSERT ON viewer_assets WHEN "  # noqa: S608
        + _NOT_AN_ADMIN.format("NEW.user_id")
        + f" BEGIN INSERT OR REPLACE INTO viewer_order_keys ({_COLUMNS})"  # noqa: S608
        f" SELECT NEW.user_id, a.id, {_KEYS} FROM assets a WHERE a.id = NEW.asset_id; END",
    ),
    (
        "viewer_orders_unshown",
        "viewer_assets",
        # One the write listed is left for the pages.
        f"AFTER DELETE ON viewer_assets WHEN NOT {viewer_leftover.listed('OLD')}"  # noqa: S608
        " BEGIN DELETE FROM viewer_order_keys"
        " WHERE asset_id = OLD.asset_id AND user_id = OLD.user_id; END",
    ),
    (
        "viewer_orders_file",
        "assets",
        "AFTER UPDATE OF added_at, filename_sort, original_filename, duration_ms, size_bytes"  # noqa: S608
        " ON assets WHEN NEW.added_at IS NOT OLD.added_at"
        " OR COALESCE(NEW.filename_sort, NEW.original_filename)"
        " IS NOT COALESCE(OLD.filename_sort, OLD.original_filename)"
        " OR NEW.duration_ms IS NOT OLD.duration_ms OR NEW.size_bytes IS NOT OLD.size_bytes"
        " BEGIN UPDATE viewer_order_keys SET added_at = NEW.added_at,"
        " name = COALESCE(NEW.filename_sort, NEW.original_filename),"
        " duration_ms = NEW.duration_ms, size_bytes = NEW.size_bytes WHERE "
        + _ROWS_OF_FILE.format("NEW.id")
        + "; END",
    ),
    (
        "viewer_orders_edited",
        "asset_edits",
        "AFTER INSERT ON asset_edits BEGIN "
        + _SET_EDITED.format("NEW.edited_at", "NEW.asset_id")
        + " END",
    ),
    (
        "viewer_orders_edited_again",
        "asset_edits",
        "AFTER UPDATE ON asset_edits BEGIN "
        # A moment moved to another file leaves the one it was on unedited.
        + _SET_EDITED.format("NULL", "OLD.asset_id AND OLD.asset_id <> NEW.asset_id")
        + " "
        + _SET_EDITED.format("NEW.edited_at", "NEW.asset_id")
        + " END",
    ),
    (
        "viewer_orders_unedited",
        "asset_edits",
        "AFTER DELETE ON asset_edits BEGIN " + _SET_EDITED.format("NULL", "OLD.asset_id") + " END",
    ),
    (
        "viewer_orders_user_narrowed",
        "users",
        "AFTER UPDATE OF role ON users WHEN NEW.role <> 'admin' AND OLD.role = 'admin' BEGIN "
        + f"INSERT OR REPLACE INTO viewer_order_keys ({_COLUMNS}) "
        + _EXPECTED
        + " AND u.id = NEW.id; END",
    ),
    (
        "viewer_orders_user_widened",
        "users",
        "AFTER UPDATE OF role ON users WHEN NEW.role = 'admin' AND OLD.role <> 'admin' BEGIN"
        " DELETE FROM viewer_order_keys WHERE user_id = NEW.id; END",
    ),
)

_TRIGGERS_PRESENT = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'viewer_orders_%'"
)
_INDEXES_PRESENT = (
    "SELECT COUNT(*) FROM sqlite_master WHERE type = 'index' AND tbl_name = 'viewer_order_keys'"
    " AND name LIKE 'ix_viewer_order_%'"
)
#: Viewers whose rows, but the ones left for the pages, are not as many as their verdicts, an admin
#: owed none.
_ROWS_OWED = (
    "SELECT COUNT(*) FROM users u WHERE"  # noqa: S608
    " (SELECT COUNT(*) FROM viewer_order_keys k WHERE k.user_id = u.id)"
    " - (SELECT COUNT(*) FROM viewer_leftover p CROSS JOIN viewer_order_keys k"
    " ON k.user_id = p.user_id AND k.asset_id = p.asset_id WHERE p.user_id = u.id AND "
    + viewer_leftover.not_theirs("p")
    + ")"
    " <> CASE WHEN u.role = 'admin' THEN 0"
    " ELSE (SELECT COUNT(*) FROM viewer_assets v WHERE v.user_id = u.id) END"
)
_ROW = f"SELECT {_COLUMNS} FROM viewer_order_keys"  # noqa: S608
#: Every difference between the rows held and the rows written from the facts, a row each.
_DIFFERENCES = (
    "SELECT 'missing' AS what, * FROM ("  # noqa: S608
    + _EXPECTED
    + " EXCEPT "
    + _ROW
    + ") UNION ALL SELECT 'extra', * FROM ("
    + _ROW
    + " EXCEPT "
    + _EXPECTED
    + ")"
)


def _create_trigger(name: str, body: str) -> str:
    return f"CREATE TRIGGER {name} {body}"


def _body_of(ddl: str) -> str:
    return " ".join(ddl.split())


async def _count(connection: Connection, statement: str) -> int:
    (row,) = await connection.execute_fetchall(statement)
    return int(row[0])


async def _write_triggers(connection: Connection) -> None:
    rows = await connection.execute_fetchall(_TRIGGERS_PRESENT)
    for row in rows:
        # A name read from the schema under this module's own prefix; no value reaches the text.
        # nosemgrep: sift-no-string-built-sql
        await connection.execute('DROP TRIGGER IF EXISTS "' + str(row[0]).replace('"', '""') + '"')
    for name, _table, body in TRIGGERS:
        await connection.execute(_create_trigger(name, body))


async def rebuild(connection: Connection) -> int:
    """Every row written whole from the verdict and the files; returns how many."""
    await connection.execute(_CREATE)
    await connection.execute(_CLEAR)
    await connection.execute(_FILL)  # nosemgrep: sift-no-string-built-sql (module constants)
    for index in _CREATE_INDEXES:
        await connection.execute(index)
    await _write_triggers(connection)
    return await _count(connection, "SELECT COUNT(*) FROM viewer_order_keys")


async def differences(connection: Connection) -> list[tuple[object, ...]]:
    """Every row the keys lack or should not hold, keys and all."""
    # nosemgrep: sift-no-string-built-sql (module constants)
    return [tuple(row) for row in await connection.execute_fetchall(_DIFFERENCES)]


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        rows = await rebuild(connection)
        log.info("viewer_orders.built", rows=rows)
    if 0 < on_disk < 2:
        # The same keys kept by other triggers: no row is written again.
        await _write_triggers(connection)
    if 0 < on_disk < 3:
        for index in _CREATE_INDEXES:
            await connection.execute(index)


async def _out_of_step(connection: Connection) -> str:
    """Why the keys cannot be trusted as they stand, or nothing."""
    present = {
        str(row[0]): _body_of(str(row[1]))
        for row in await connection.execute_fetchall(_TRIGGERS_PRESENT)
    }
    wanted = {name: _body_of(_create_trigger(name, body)) for name, _table, body in TRIGGERS}
    if present != wanted:
        return "triggers"
    if await _count(connection, _INDEXES_PRESENT) != len(_CREATE_INDEXES):
        return "indexes"
    if await _count(connection, _ROWS_OWED):
        return "rows"
    return ""


async def keep_true(connection: Connection) -> None:
    """Every start: the triggers and indexes are this build's and each viewer who is not an admin
    holds a row per verdict, or every row is written again."""
    for needed in ("viewer_assets", "asset_edits", TABLE):
        if not await table_exists(connection, needed):
            return
    why = await _out_of_step(connection)
    if why:
        rows = await rebuild(connection)
        log.warning("viewer_orders.rebuilt", why=why, rows=rows)


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=["identity", "catalog", "visibility"],
    baseline=1,
)
register_schema_invariant(COMPONENT, keep_true, after=["visibility"])
