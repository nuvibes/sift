# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import viewer_leftover
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

COMPONENT = "viewer_words"
VERSION = 3

_EVERY_SLOT = range(1, 17)
SLOTS = len(_EVERY_SLOT)

COLUMNS = ("title", "filename", "tags", "people", "usernames", "collections", "sites", "music")

_LISTED = ", ".join(COLUMNS)
_READ = ", ".join(f"f.{column}" for column in COLUMNS)
_SLOT_NUMBERS = str(list(_EVERY_SLOT))


def table(slot: int) -> str:
    if slot not in _EVERY_SLOT:
        raise ValueError(f"{slot!r} is not a slot")
    return f"viewer_words_{slot}"


def _of(statement: str, slot: int) -> str:
    return statement.replace("<<T>>", table(slot)).replace("<<N>>", str(slot))


def _each(statement: str) -> str:
    return " ".join(_of(statement, slot) + ";" for slot in _EVERY_SLOT)


_CREATE_SLOTS = splice(
    """
CREATE TABLE IF NOT EXISTS viewer_word_slots (
  slot    INTEGER PRIMARY KEY CHECK (slot BETWEEN 1 AND {{SLOTS}}),
  user_id TEXT NOT NULL UNIQUE
)
""",
    SLOTS=str(SLOTS),
)
_CREATE_INDEX = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS <<T>> USING fts5("
    f"asset_id UNINDEXED, {_LISTED}, tokenize='trigram')"
)

_ROWS = (
    f"INSERT INTO <<T>> (rowid, asset_id, {_LISTED})"  # noqa: S608
    f" SELECT r.fts_rowid, r.asset_id, {_READ}"
    " FROM viewer_word_slots s CROSS JOIN viewer_assets v ON v.user_id = s.user_id"
    " CROSS JOIN assets_fts_rows r ON r.asset_id = v.asset_id"
    " CROSS JOIN assets_fts f ON f.rowid = r.fts_rowid"
    " WHERE s.slot = <<N>>"
)
_STEPS = {
    "shown": "viewer_words_step_shown",
    "unshown": "viewer_words_step_unshown",
}
_CREATE_STEPS = tuple(
    f"CREATE VIEW IF NOT EXISTS {view} (slot, asset_id) AS SELECT NULL, NULL WHERE 0"
    for view in _STEPS.values()
)
_STEP_BODIES = {
    "shown": f"INSERT INTO <<T>> (rowid, asset_id, {_LISTED})"  # noqa: S608
    f" SELECT r.fts_rowid, r.asset_id, {_READ} FROM assets_fts_rows r"
    " CROSS JOIN assets_fts f ON f.rowid = r.fts_rowid WHERE r.asset_id = NEW.asset_id",
    "unshown": "DELETE FROM <<T>> WHERE rowid ="
    " (SELECT r.fts_rowid FROM assets_fts_rows r WHERE r.asset_id = NEW.asset_id)",
}
_HOLDS_A_SLOT = "EXISTS (SELECT 1 FROM viewer_word_slots s WHERE s.user_id = {})"
_FREE = (
    f"(SELECT free.value FROM json_each('{_SLOT_NUMBERS}') free"  # noqa: S608
    " WHERE free.value NOT IN (SELECT slot FROM viewer_word_slots) ORDER BY free.value LIMIT 1)"
)
_LEND = (
    "INSERT OR IGNORE INTO viewer_word_slots (slot, user_id)"
    f" SELECT {_FREE}, NEW.id WHERE {_FREE} IS NOT NULL;"
)
_RETURN = (
    _each(  # noqa: S608
        "DELETE FROM <<T>> WHERE EXISTS"
        " (SELECT 1 FROM viewer_word_slots s WHERE s.slot = <<N>> AND s.user_id = OLD.id)"
    )
    + " DELETE FROM viewer_word_slots WHERE user_id = OLD.id;"  # noqa: S608
    " INSERT OR IGNORE INTO viewer_word_slots (slot, user_id)"
    f" SELECT {_FREE}, u.id FROM users u WHERE u.role <> 'admin' AND u.id <> OLD.id"
    " AND u.id NOT IN (SELECT user_id FROM viewer_word_slots)"
    f" AND {_FREE} IS NOT NULL ORDER BY u.id LIMIT 1; "
    + _each(_ROWS + " AND NOT EXISTS (SELECT 1 FROM <<T>>_docsize)")  # noqa: S608
)


def _handed(step: str, row: str, when: str = "1") -> str:
    return (
        f"INSERT INTO {_STEPS[step]} (slot, asset_id) SELECT s.slot, {row}.asset_id"  # noqa: S608
        f" FROM viewer_word_slots s WHERE s.user_id = {row}.user_id AND {when};"
    )


_SHOWN = (
    "viewer_words_shown",
    "viewer_assets",
    f"AFTER INSERT ON viewer_assets WHEN {_HOLDS_A_SLOT.format('NEW.user_id')} BEGIN "
    + _handed("unshown", "NEW", viewer_leftover.listed("NEW"))
    + " "
    + _handed("shown", "NEW")
    + f" {viewer_leftover.unlisted('NEW')}; END",
)
_UNSHOWN = (
    "viewer_words_unshown",
    "viewer_assets",
    f"AFTER DELETE ON viewer_assets WHEN {_HOLDS_A_SLOT.format('OLD.user_id')}"
    f" AND NOT {viewer_leftover.listed('OLD')} BEGIN " + _handed("unshown", "OLD") + " END",
)


def _step_triggers(step: str) -> tuple[tuple[str, str, str], ...]:
    view = _STEPS[step]
    text = f"INSTEAD OF INSERT ON {view} WHEN NEW.slot = <<N>> BEGIN {_STEP_BODIES[step]}; END"
    return tuple((f"{view}_{slot}", view, _of(text, slot)) for slot in _EVERY_SLOT)


TRIGGERS: tuple[tuple[str, str, str], ...] = (
    _SHOWN,
    *_step_triggers("shown"),
    _UNSHOWN,
    *_step_triggers("unshown"),
    (
        "viewer_words_written",
        "assets_fts_rows",
        "AFTER INSERT ON assets_fts_rows WHEN EXISTS (SELECT 1 FROM viewer_word_slots) BEGIN "  # noqa: S608
        + _each(_ROWS + " AND v.asset_id = NEW.asset_id AND r.asset_id = NEW.asset_id")
        + " END",
    ),
    (
        "viewer_words_unwritten",
        "assets_fts_rows",
        "AFTER DELETE ON assets_fts_rows WHEN EXISTS (SELECT 1 FROM viewer_word_slots) BEGIN "  # noqa: S608
        + _each(
            "DELETE FROM <<T>> WHERE rowid = OLD.fts_rowid AND EXISTS"
            " (SELECT 1 FROM viewer_word_slots s WHERE s.slot = <<N>>)"
        )
        + " END",
    ),
    (
        "viewer_words_user_added",
        "users",
        "AFTER INSERT ON users WHEN NEW.role <> 'admin' BEGIN " + _LEND + " END",
    ),
    (
        "viewer_words_user_narrowed",
        "users",
        "AFTER UPDATE OF role ON users WHEN NEW.role <> 'admin' AND OLD.role = 'admin' BEGIN "
        + _LEND
        + " "
        + _each(_ROWS + " AND s.user_id = NEW.id")
        + " END",
    ),
    (
        "viewer_words_user_widened",
        "users",
        "AFTER UPDATE OF role ON users WHEN NEW.role = 'admin' AND OLD.role <> 'admin' BEGIN "
        + _RETURN
        + " END",
    ),
    (
        "viewer_words_user_removed",
        "users",
        "BEFORE DELETE ON users BEGIN " + _RETURN + " END",
    ),
)

_TRIGGERS_PRESENT = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'viewer_words_%'"
)
_TABLES_PRESENT = (
    "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name IN"  # noqa: S608
    f" (SELECT 'viewer_words_' || value FROM json_each('{_SLOT_NUMBERS}'))"
)
_SLOTS_OWED = (
    "SELECT (SELECT COUNT(*) FROM viewer_word_slots s WHERE s.user_id NOT IN"  # noqa: S608
    " (SELECT u.id FROM users u WHERE u.role <> 'admin'))"
    " + MIN((SELECT COUNT(*) FROM users u WHERE u.role <> 'admin' AND u.id NOT IN"
    " (SELECT user_id FROM viewer_word_slots)),"
    f" {SLOTS} - (SELECT COUNT(*) FROM viewer_word_slots))"
)
_RETURN_SLOTS = (
    "DELETE FROM viewer_word_slots WHERE user_id NOT IN"
    " (SELECT u.id FROM users u WHERE u.role <> 'admin')"
)
_LEND_SLOTS = splice(
    "INSERT INTO viewer_word_slots (slot, user_id) SELECT free.slot, waiting.id FROM"
    " (SELECT value AS slot, ROW_NUMBER() OVER (ORDER BY value) AS place"
    " FROM json_each('{{NUMBERS}}')"
    " WHERE value NOT IN (SELECT slot FROM viewer_word_slots)) free"
    " JOIN (SELECT u.id, ROW_NUMBER() OVER (ORDER BY u.id) AS place FROM users u"
    " WHERE u.role <> 'admin' AND u.id NOT IN (SELECT user_id FROM viewer_word_slots)) waiting"
    " ON waiting.place = free.place",
    NUMBERS=_SLOT_NUMBERS,
)
_HELD = (
    "SELECT (SELECT COUNT(*) FROM <<T>>_docsize) - (SELECT COUNT(*) FROM viewer_leftover p"  # noqa: S608
    " CROSS JOIN viewer_word_slots s ON s.user_id = p.user_id AND s.slot = <<N>>"
    " CROSS JOIN assets_fts_rows r ON r.asset_id = p.asset_id"
    " CROSS JOIN <<T>>_docsize d ON d.id = r.fts_rowid WHERE "
    + viewer_leftover.not_theirs("p")
    + ")"
)
_OWED = splice(
    "SELECT s.slot, CASE WHEN (SELECT n FROM search_unindexed WHERE id = 1) = 0"
    " THEN COALESCE(t.permitted, 0)"
    " ELSE (SELECT COUNT(*) FROM viewer_assets v CROSS JOIN assets_fts_rows r"
    " ON r.asset_id = v.asset_id WHERE v.user_id = s.user_id) END"
    " FROM viewer_word_slots s LEFT JOIN {{KEPT}} t ON t.user_id = s.user_id",
    KEPT=kept_counts(CountsOf.LIBRARY, "permitted", reader=None),
)
_ROW = "rowid, asset_id, " + _LISTED
_EXPECTED = (
    f"SELECT r.fts_rowid AS rowid, r.asset_id, {_READ}"  # noqa: S608
    " FROM viewer_word_slots s CROSS JOIN viewer_assets v ON v.user_id = s.user_id"
    " CROSS JOIN assets_fts_rows r ON r.asset_id = v.asset_id"
    " CROSS JOIN assets_fts f ON f.rowid = r.fts_rowid WHERE s.slot = <<N>>"
)
_DIFFERENCES = (
    "SELECT 'missing' AS what, <<N>> AS slot, * FROM ("  # noqa: S608
    + _EXPECTED
    + f" EXCEPT SELECT {_ROW} FROM <<T>>)"  # noqa: S608
    f" UNION ALL SELECT 'extra', <<N>>, * FROM (SELECT {_ROW} FROM <<T>> EXCEPT " + _EXPECTED + ")"
)

SLOT_OF = "SELECT slot FROM viewer_word_slots WHERE user_id = ?"


def _stands_on() -> str:
    held = " ".join(
        _of("WHEN <<N>> THEN (SELECT d.block FROM <<T>>_data d WHERE d.id = 10)", slot)
        for slot in _EVERY_SLOT
    )
    return (
        "SELECT s.permitted, s.concealed,"  # noqa: S608
        " CASE (SELECT w.slot FROM viewer_word_slots w WHERE w.user_id = s.user_id) "
        + held
        + " END AS written FROM "
        + kept_counts(CountsOf.LIBRARY, *FILES, reader="?1")
        + " s WHERE s.user_id = ?1"
    )


STANDS_ON = _stands_on()

_SHORT_TERMS = (
    " AND NOT EXISTS (SELECT 1 FROM json_each(:text_contains) trm WHERE "  # noqa: S608
    + " AND ".join(f"w.{column} NOT LIKE '%' || trm.value || '%' ESCAPE '\\'" for column in COLUMNS)
    + ")"
)


def matches(slot: int, *, indexed: bool, short: bool) -> str:
    found = f" AND w.{table(slot)} MATCH :text_match" if indexed else ""
    rank = f"bm25({table(slot)}), " if indexed else ""
    return (
        f"SELECT w.asset_id AS id FROM {table(slot)} w"  # noqa: S608
        " CROSS JOIN assets a ON a.id = w.asset_id"
        f" WHERE (NOT EXISTS ({viewer_leftover.ANY}) OR EXISTS (SELECT 1 FROM viewer_assets v"
        " WHERE v.asset_id = w.asset_id AND v.user_id ="
        f" (SELECT s.user_id FROM viewer_word_slots s WHERE s.slot = {slot:d})))"
        f"{found}{_SHORT_TERMS if short else ''}"
        f" ORDER BY {rank}a.added_at DESC, a.id DESC"
    )


_DROP_EACH = tuple(_of("DROP TABLE IF EXISTS <<T>>", slot) for slot in _EVERY_SLOT)
_CREATE_EACH = tuple(_of(_CREATE_INDEX, slot) for slot in _EVERY_SLOT)
_ROWS_OF_EACH = tuple(_of(_ROWS, slot) for slot in _EVERY_SLOT)
_HELD_BY_EACH = tuple(_of(_HELD, slot) for slot in _EVERY_SLOT)
_DIFFERENCES_OF_EACH = tuple(_of(_DIFFERENCES, slot) for slot in _EVERY_SLOT)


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
        # nosemgrep: sift-no-string-built-sql
        await connection.execute('DROP TRIGGER IF EXISTS "' + str(row[0]).replace('"', '""') + '"')
    for view in _CREATE_STEPS:
        await connection.execute(view)  # nosemgrep: sift-no-string-built-sql
    for name, _table, body in TRIGGERS:
        await connection.execute(_create_trigger(name, body))


async def rebuild(connection: Connection) -> int:
    for drop, create in zip(_DROP_EACH, _CREATE_EACH, strict=True):
        await connection.execute(drop)
        await connection.execute(create)
    await connection.execute(_RETURN_SLOTS)
    await connection.execute(_LEND_SLOTS)
    held = 0
    for rows, holds in zip(_ROWS_OF_EACH, _HELD_BY_EACH, strict=True):
        await connection.execute(rows)
        held += await _count(connection, holds)
    await _write_triggers(connection)
    return held


async def differences(connection: Connection) -> list[tuple[object, ...]]:
    found: list[tuple[object, ...]] = []
    for differing in _DIFFERENCES_OF_EACH:
        rows = await connection.execute_fetchall(differing)
        found += [tuple(row) for row in rows]
    owed = await _count(connection, _SLOTS_OWED)
    return found + [("slots", owed)] * (owed > 0)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_SLOTS)
        rows = await rebuild(connection)
        log.info("viewer_words.built", rows=rows)
    if 0 < on_disk < 3:
        await _write_triggers(connection)


async def _out_of_step(connection: Connection) -> str:
    present = {
        str(row[0]): _body_of(str(row[1]))
        for row in await connection.execute_fetchall(_TRIGGERS_PRESENT)
    }
    wanted = {name: _body_of(_create_trigger(name, body)) for name, _table, body in TRIGGERS}
    if present != wanted:
        return "triggers"
    if await _count(connection, _TABLES_PRESENT) != SLOTS:
        return "missing"
    if await _count(connection, _SLOTS_OWED):
        return "slots"
    owed = {int(row[0]): int(row[1]) for row in await connection.execute_fetchall(_OWED)}
    for slot, holds in zip(_EVERY_SLOT, _HELD_BY_EACH, strict=True):
        if await _count(connection, holds) != owed.get(slot, 0):
            return "rows"
    return ""


async def keep_true(connection: Connection) -> None:
    for needed in ("viewer_assets", "assets_fts_rows", "viewer_word_slots"):
        if not await table_exists(connection, needed):
            return
    why = await _out_of_step(connection)
    if why:
        rows = await rebuild(connection)
        log.warning("viewer_words.rebuilt", why=why, rows=rows)


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=["identity", "catalog", "visibility"],
    baseline=1,
)
register_schema_invariant(COMPONENT, keep_true, after=["visibility"])
