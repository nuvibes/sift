# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.catalog.holding import (
    GOES_WITH,
    HOLDS,
    POINTING_AT,
    SHELL_TABLES,
    held_among,
)
from sift.kernel.access.stamps import bump_stamps_for_object
from sift.kernel.access.viewer import ObjectType
from sift.kernel.audience import NOBODY
from sift.kernel.changes import announce_taken
from sift.kernel.db import Connection, Row, register_schema_invariant
from sift.kernel.sql_splice import splice


@dataclass(frozen=True, slots=True)
class Filed:
    kind: str
    asset_id: str
    target_id: str
    names: frozenset[str]
    sites: frozenset[str] = frozenset()
    site_id: str | None = None
    source: str | None = None
    decided_at: int | None = None
    post_id: str | None = None
    box_id: str | None = None


@dataclass(frozen=True, slots=True)
class StillSaid:
    people: frozenset[str] = frozenset()
    tags: frozenset[str] = frozenset()
    accounts: frozenset[tuple[str, str]] = frozenset()
    sites: frozenset[str] = frozenset()

    def says(self, row: Filed) -> bool:
        if row.kind == "person":
            return bool(row.names & self.people)
        if row.kind == "tag":
            return bool(row.names & self.tags)
        if not row.names:
            return bool(row.sites & self.sites)
        return any(handle in row.names and site in row.sites for site, handle in self.accounts)


_FILED_BY: Mapping[str, str] = {
    "person": """
SELECT ap.person_id AS id, ap.decided_at AS decided_at, NULL AS post_id, ap.box_id AS box_id,
       p.name AS name,
       NULL AS site_id, NULL AS site,
       (SELECT json_group_array(a.alias) FROM people_aliases a WHERE a.person_id = p.id) AS aliases
  FROM asset_people ap JOIN people p ON p.id = ap.person_id
 WHERE ap.asset_id = ? AND ap.source = ?
 ORDER BY ap.person_id
""",
    "tag": """
SELECT at.tag_id AS id, at.decided_at AS decided_at, NULL AS post_id, at.box_id AS box_id,
       t.name AS name,
       NULL AS site_id, NULL AS site,
       (SELECT json_group_array(a.alias) FROM tag_aliases a WHERE a.tag_id = t.id) AS aliases
  FROM asset_tags at JOIN tags t ON t.id = at.tag_id
 WHERE at.asset_id = ? AND at.source = ?
 ORDER BY at.tag_id
""",
    "username": """
SELECT au.username_id AS id, au.decided_at AS decided_at, au.post_id AS post_id,
       au.box_id AS box_id, u.name AS name,
       s.id AS site_id, s.name AS site,
       (SELECT json_group_array(a.alias) FROM site_aliases a WHERE a.site_id = s.id) AS aliases
  FROM asset_usernames au JOIN usernames u ON u.id = au.username_id
  LEFT JOIN sites s ON s.id = u.site_id
 WHERE au.asset_id = ? AND au.source = ?
 ORDER BY au.username_id
""",
}

_FILED_IN: Mapping[str, tuple[str, str]] = {
    "person": ("asset_people", "person_id"),
    "tag": ("asset_tags", "tag_id"),
    "username": ("asset_usernames", "username_id"),
}
_TAKE_OFF_FILED: Mapping[str, str] = {
    "person": "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ? AND source = ?",
    "tag": "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ? AND source = ?",
    "username": "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ? AND source = ?",
}


def _folded(*names: object) -> frozenset[str]:
    return frozenset(str(one).strip().casefold() for one in names if str(one or "").strip())


def _aliases(raw: object) -> list[str]:
    return [str(one) for one in json.loads(str(raw)) if one]


async def filed_by_on(connection: Connection, asset_id: str, source: str) -> list[Filed]:
    filed: list[Filed] = []
    for kind, statement in _FILED_BY.items():
        for row in await connection.execute_fetchall(statement, (asset_id, source)):
            aliases = _aliases(row["aliases"])
            is_username = kind == "username"
            filed.append(
                Filed(
                    kind=kind,
                    asset_id=asset_id,
                    target_id=str(row["id"]),
                    names=_folded(row["name"], *([] if is_username else aliases)),
                    sites=_folded(row["site"], *aliases) if is_username else frozenset(),
                    site_id=None if row["site_id"] is None else str(row["site_id"]),
                    source=source,
                    decided_at=None if row["decided_at"] is None else int(row["decided_at"]),
                    post_id=None if row["post_id"] is None else str(row["post_id"]),
                    box_id=None if row["box_id"] is None else str(row["box_id"]),
                )
            )
    return filed


def filed_rows(rows: Sequence[Filed]) -> list[dict[str, object]]:
    kept: list[dict[str, object]] = []
    for one in rows:
        table, column = _FILED_IN[one.kind]
        row: dict[str, object] = {
            "asset_id": one.asset_id,
            column: one.target_id,
            "source": one.source,
            "decided_at": one.decided_at,
            "box_id": one.box_id,
        }
        if one.kind == "username":
            row["post_id"] = one.post_id
        kept.append({"table": table, "row": row})
    return kept


async def take_off_filed_on(connection: Connection, rows: Sequence[Filed]) -> list[Filed]:
    went: list[Filed] = []
    told = NOBODY
    for one in rows:
        cursor = await connection.execute(
            _TAKE_OFF_FILED[one.kind], (one.asset_id, one.target_id, one.source)
        )
        if not cursor.rowcount:
            continue
        went.append(one)
        if one.kind == "person":
            told |= await bump_stamps_for_object(connection, ObjectType.PERSON, one.target_id)
        elif one.kind == "tag":
            told |= await bump_stamps_for_object(connection, ObjectType.TAG, one.target_id)
        elif one.site_id is not None:
            told |= await bump_stamps_for_object(connection, ObjectType.SITE, one.site_id)
    if went:
        announce_taken(told)
    return went


_GOES_WITH: Mapping[tuple[str, str], str] = {
    pair: splice("DELETE FROM {{TABLE}} WHERE id = ?", TABLE=pair[0]) for pair in GOES_WITH
}

_BROUGHT_ROWS: Mapping[str, tuple[tuple[str, str, str], ...]] = {
    table: tuple(
        (
            other,
            column,
            splice("SELECT * FROM {{TABLE}} WHERE {{COLUMN}} = ?", TABLE=other, COLUMN=column),
        )
        for other, column, rule in pointing
        if rule != HOLDS
    )
    for table, pointing in POINTING_AT.items()
}

_SHELL_ROW: Mapping[str, str] = {
    "people": "SELECT * FROM people WHERE id = ?",
    "usernames": "SELECT * FROM usernames WHERE id = ?",
    "sites": "SELECT * FROM sites WHERE id = ?",
    "tags": "SELECT * FROM tags WHERE id = ?",
}
_REMOVE_SHELL: Mapping[str, str] = {
    "people": "DELETE FROM people WHERE id = ?",
    "usernames": "DELETE FROM usernames WHERE id = ?",
    "sites": "DELETE FROM sites WHERE id = ?",
    "tags": "DELETE FROM tags WHERE id = ?",
}

_SHELL_ITSELF: Mapping[str, str] = {
    "person": "SELECT 1 FROM people WHERE id = ? AND created_by_kind = 'box' AND notes IS NULL",
    "username": "SELECT 1 FROM usernames WHERE id = ? AND name <> '' AND number IS NULL",
    "site": "SELECT 1 FROM sites WHERE id = ? AND created_by_kind = 'box' AND notes IS NULL",
    "tag": "SELECT 1 FROM tags WHERE id = ? AND created_by_kind = 'box' AND description IS NULL",
}

POINTERS_AT = """
SELECT m.name AS tbl, k."from" AS col, upper(k.on_delete) AS on_delete
  FROM sqlite_master m JOIN pragma_foreign_key_list(m.name) k
 WHERE m.type = 'table' AND k."table" = ?
 ORDER BY m.name, k."from"
"""
_HERE = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
_COLUMNS = "SELECT name, pk FROM pragma_table_info(?)"
_KEYS = 'SELECT "from" AS col, "table" AS parent, "to" AS target, upper(on_delete) AS on_delete FROM pragma_foreign_key_list(?)'


async def _here(connection: Connection, table: str) -> bool:
    return await (await connection.execute(_HERE, (table,))).fetchone() is not None


async def holds_nothing_on(connection: Connection, kind: str, row_id: str) -> bool:
    if SHELL_TABLES.get(kind) is None or not row_id:
        return False
    if await (await connection.execute(_SHELL_ITSELF[kind], (row_id,))).fetchone() is None:
        return False
    return not await held_among(connection, kind, [row_id])


async def remove_shell_on(
    connection: Connection, kind: str, row_id: str
) -> list[dict[str, object]]:
    table = SHELL_TABLES[kind]
    row = await (await connection.execute(_SHELL_ROW[table], (row_id,))).fetchone()
    if row is None:
        return []
    kept: list[dict[str, object]] = [{"table": table, "row": _kept_row(row)}]
    cleared = {
        (str(one["tbl"]), str(one["col"]))
        for one in await connection.execute_fetchall(POINTERS_AT, (table,))
        if str(one["on_delete"]) == "SET NULL"
    }
    for other, column, statement in _BROUGHT_ROWS[table]:
        if not await _here(connection, other):
            continue
        for one in await connection.execute_fetchall(statement, (row_id,)):
            goes = _GOES_WITH.get((other, column))
            if goes is not None:
                kept.append({"table": other, "row": _kept_row(one)})
                await connection.execute(goes, (one["id"],))
            elif (other, column) in cleared:
                key = await _key_of(connection, other, one)
                kept.append({"table": other, "set": column, "to": row_id, "key": key})
            else:
                kept.append({"table": other, "row": _kept_row(one)})
    await connection.execute(_REMOVE_SHELL[table], (row_id,))
    return kept


def _kept_row(row: Row) -> dict[str, object]:
    out: dict[str, object] = {}
    for key in row.keys():  # noqa: SIM118
        value = row[key]
        if isinstance(value, (bytes, bytearray, memoryview)):
            out[str(key)] = {"$hex": bytes(value).hex()}
        else:
            out[str(key)] = value
    return out


def _value_of(value: object) -> object:
    if isinstance(value, dict) and set(value) == {"$hex"}:
        return bytes.fromhex(str(value["$hex"]))
    return value


async def _columns_of(connection: Connection, table: str) -> dict[str, int]:
    return {
        str(one["name"]): int(one["pk"])
        for one in await connection.execute_fetchall(_COLUMNS, (table,))
    }


async def _key_of(connection: Connection, table: str, row: Row) -> dict[str, object]:
    return {name: row[name] for name, at in (await _columns_of(connection, table)).items() if at}


_PUT_BACK_INTO = frozenset(
    {*(table for table, _ in _FILED_IN.values()), *SHELL_TABLES.values()}
    | {other for pointing in POINTING_AT.values() for other, _, rule in pointing if rule != HOLDS}
)
_ALLOWED_TABLE: Mapping[str, str] = {table: table for table in _PUT_BACK_INTO}


async def _parents_there(connection: Connection, table: str, row: dict[str, object]) -> bool:
    for key in await connection.execute_fetchall(_KEYS, (table,)):
        column = str(key["col"])
        value = row.get(column)
        if value is None:
            continue
        parent = str(key["parent"])
        target = str(key["target"]) if key["target"] else "id"
        if parent not in _PARENTS or target not in _PARENTS[parent]:
            return False
        if await (await connection.execute(_PARENTS[parent][target], (value,))).fetchone():
            continue
        if str(key["on_delete"]) == "SET NULL":
            row[column] = None
            continue
        return False
    return True


_PARENT_TABLES = (
    "assets",
    "face_packs",
    "face_tracks",
    "people",
    "sites",
    "stash_boxes",
    "tags",
    "usernames",
    "users",
)
_PARENTS: Mapping[str, Mapping[str, str]] = {
    table: {"id": splice("SELECT 1 FROM {{TABLE}} WHERE id = ? LIMIT 1", TABLE=table)}
    for table in _PARENT_TABLES
}


_KIND_OF = {table: kind for kind, (table, _state, _column) in gone_from_hidden.THINGS.items()}


async def put_back_on(connection: Connection, kept: Sequence[Mapping[str, object]]) -> int:
    put = 0
    edited: list[tuple[str, object, object]] = []
    for one in kept:
        table = _ALLOWED_TABLE.get(str(one.get("table") or ""))
        if table is None:
            continue
        columns = await _columns_of(connection, table)
        held = one.get("row")
        if isinstance(held, Mapping):
            row = {name: _value_of(held[name]) for name in columns if name in held}
            if not row or not await _parents_there(connection, table, row):
                continue
            names = ", ".join(f'"{name}"' for name in row)
            marks = ", ".join("?" for _ in row)
            statement = f'INSERT OR IGNORE INTO "{table}" ({names}) VALUES ({marks})'  # noqa: S608
            # nosemgrep: sift-no-string-built-sql
            cursor = await connection.execute(statement, tuple(row.values()))
            put += int(cursor.rowcount or 0)
            if cursor.rowcount and table in _KIND_OF:
                await gone_from_hidden.forget(connection, _KIND_OF[table], str(row["id"]))
            if cursor.rowcount and table in SHELL_TABLES.values() and "edited_at" in row:
                edited.append((table, row.get("id"), row["edited_at"]))
            continue
        key = one.get("key")
        if not isinstance(key, Mapping) or not key:
            continue
        column = next((name for name in columns if name == one.get("set")), None)
        by = [name for name in columns if name in key]
        if column is None or len(by) != len(key):
            continue
        where = " AND ".join(f'"{name}" = ?' for name in by)
        statement = f'UPDATE "{table}" SET "{column}" = ? WHERE {where} AND "{column}" IS NULL'  # noqa: S608
        # nosemgrep: sift-no-string-built-sql
        cursor = await connection.execute(statement, (one.get("to"), *(key[name] for name in by)))
        put += int(cursor.rowcount or 0)
    for table, row_id, at in edited:
        await connection.execute(_KEEP_EDITED[table], (at, row_id))
    return put


_KEEP_EDITED: Mapping[str, str] = {
    "people": "UPDATE people SET edited_at = ? WHERE id = ?",
    "usernames": "UPDATE usernames SET edited_at = ? WHERE id = ?",
    "sites": "UPDATE sites SET edited_at = ? WHERE id = ?",
    "tags": "UPDATE tags SET edited_at = ? WHERE id = ?",
}


_KEEP_FOR_UNDO = "INSERT OR REPLACE INTO undo_rows (receipt_id, seq, row) VALUES (?, ?, ?)"
_KEPT_FOR_UNDO = "SELECT row FROM undo_rows WHERE receipt_id = ? ORDER BY seq"
_STILL_HERE = "SELECT id FROM assets WHERE id IN (SELECT value FROM json_each(?))"
_FORGET_KEPT = "DELETE FROM undo_rows WHERE receipt_id = ?"


async def keep_for_undo_on(
    connection: Connection, receipt_id: str, kept: Sequence[Mapping[str, object]], *, after: int = 0
) -> None:
    await connection.executemany(
        _KEEP_FOR_UNDO,
        [(receipt_id, at, json.dumps(one)) for at, one in enumerate(kept, after)],
    )


async def kept_for_undo_on(connection: Connection, receipt_id: str) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for row in await connection.execute_fetchall(_KEPT_FOR_UNDO, (receipt_id,)):
        try:
            held = json.loads(str(row["row"]))
        except ValueError:
            continue
        if isinstance(held, dict):
            out.append(held)
    return out


async def files_still_here_on(connection: Connection, asset_ids: Sequence[str]) -> set[str]:
    rows = await connection.execute_fetchall(_STILL_HERE, (json.dumps(list(asset_ids)),))
    return {str(row["id"]) for row in rows}


async def forget_kept_on(connection: Connection, receipt_id: str) -> None:
    await connection.execute(_FORGET_KEPT, (receipt_id,))


_UNDO_ROWS_GO_WITH_THE_RECEIPT = (
    "CREATE TRIGGER IF NOT EXISTS undo_rows_go_with_their_receipt"
    " AFTER DELETE ON workbench_decisions"
    " BEGIN DELETE FROM undo_rows WHERE receipt_id = OLD.id; END"
)


async def _keep_undo_rows_with_their_receipts(connection: Connection) -> None:
    if await _here(connection, "workbench_decisions") and await _here(connection, "undo_rows"):
        await connection.execute(_UNDO_ROWS_GO_WITH_THE_RECEIPT)


register_schema_invariant("catalog_undo_rows_with_receipts", _keep_undo_rows_with_their_receipts)
