# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import weakref
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sift.kernel.access import viewer_leftover, visibility_owing
from sift.kernel.access import visibility_tables as vt
from sift.kernel.db import Connection, Row

if TYPE_CHECKING:
    from sift.kernel.db import Database

CREATE_FILING = """
CREATE TABLE IF NOT EXISTS visibility_filing (
  user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  object_type TEXT NOT NULL,
  object_id   TEXT NOT NULL,
  after       TEXT NOT NULL DEFAULT '',
  takes       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, object_type, object_id)
) WITHOUT ROWID
"""
COLUMNS = ("takes",)


WIDENING = {"INSERT": "NEW.effect = 'share'", "DELETE": "OLD.effect = 'restrict'"}

NARROWING = {"INSERT": "NEW.effect = 'restrict'", "DELETE": "OLD.effect = 'share'"}


def widening(event: str, tail: str) -> str | None:
    return None if tail else WIDENING.get(event)


def narrowing(event: str, tail: str) -> str | None:
    return None if tail else NARROWING.get(event)


CREATE_MAY_DEFER = "CREATE TABLE IF NOT EXISTS visibility_may_defer (id INTEGER PRIMARY KEY)"
MAY_DEFER = "INSERT OR IGNORE INTO visibility_may_defer (id) VALUES (1)"
NO_DEFER = "DELETE FROM visibility_may_defer"
MAY_PAGE = "INSERT OR IGNORE INTO visibility_may_defer (id) VALUES (2)"
MAY_PAGE_IF_DEFERRING = "INSERT OR IGNORE INTO visibility_may_defer (id) SELECT 2 FROM visibility_may_defer WHERE id = 1"
NO_PAGE = "DELETE FROM visibility_may_defer WHERE id = 2"
_PAGED = "EXISTS (SELECT 1 FROM visibility_may_defer WHERE id = 2)"


DEFER_FROM = 4_000

FILING_PAGE = 1_000

_DEFERRED = (
    "(<<WIDENING>> AND EXISTS (SELECT 1 FROM visibility_may_defer)"
    " AND (SELECT COUNT(*) FROM (SELECT 1 FROM (<<PAIRS>>) LIMIT <<N>>)) >= <<N>>)"
)

_FILED_NOW = (
    "EXISTS (SELECT 1 FROM visibility_filing f WHERE f.user_id = <<ROW>>.subject_user_id"
    " AND f.object_type = <<ROW>>.object_type AND f.object_id = <<OBJECT>> AND f.after = '')"
)
_WITHDRAWN_STAGE = (
    (
        "INSERT INTO visibility_pending (user_id, asset_id)"
        " SELECT DISTINCT p.user_id, p.asset_id FROM (<<PAIRS>>) p"
        " CROSS JOIN viewer_assets v ON v.user_id = p.user_id AND v.asset_id = p.asset_id"
        " WHERE <<NARROWING>> AND <<FILED_NOW>>"
        " LIMIT CASE WHEN <<PAGED>> THEN 0 ELSE -1 END"
    )
    .replace("<<FILED_NOW>>", _FILED_NOW)
    .replace("<<PAGED>>", _PAGED)
)
WITHDRAW = "withdraw"
WITHDRAW_BODY = (
    *visibility_owing.lost("= NEW.user_id", "SELECT asset_id FROM visibility_pending", "1"),
    vt._DELETE_STAGED,
)
_WITHDRAWN = (
    "INSERT INTO visibility_step_withdraw (user_id) SELECT <<ROW>>.subject_user_id"
    " WHERE <<NARROWING>> AND " + _FILED_NOW
)
GLOBAL = "global"
_FILED_LATER = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id, takes)"
    " SELECT <<ROW>>.subject_user_id, <<ROW>>.object_type, <<OBJECT>>, <<NARROWING>> AND <<PAGED>>"
    " WHERE <<DEFERRED>> ON CONFLICT DO UPDATE SET after = '', takes = MAX(takes, excluded.takes)"
).replace("<<PAGED>>", _PAGED)
_NOT_FILED_LATER = " LIMIT CASE WHEN " + _FILED_NOW + " THEN 0 ELSE -1 END"
_EVERY_FILE_PAGE = "SELECT id AS asset_id FROM assets WHERE id > :after ORDER BY id LIMIT :limit"

ANY_FILING = "SELECT 1 FROM visibility_filing LIMIT 1"
_FILINGS = "SELECT user_id, object_type, object_id, after, takes FROM visibility_filing"
NEXT_FILING = _FILINGS + " ORDER BY takes DESC LIMIT 1"
NEXT_TAKING = _FILINGS + " WHERE takes = 1 LIMIT 1"
WHO_IS_TAKEN_FROM = "SELECT DISTINCT user_id FROM visibility_filing WHERE takes = 1"
IS_TAKEN_FROM = "SELECT 1 FROM visibility_filing WHERE user_id = ? AND takes = 1 LIMIT 1"
STILL_TAKES = (
    "UPDATE visibility_filing SET takes = 1"
    " WHERE user_id = OLD.user_id AND object_type = 'global' AND after <> '~'"
)
CLEAR_FILING = "DELETE FROM visibility_filing"

FILES_DONE = "~"

TAKEN_AT_START = 50_000

_STAGE_FILED = (
    "INSERT INTO visibility_pending (user_id, asset_id)"
    " SELECT ?, a.id FROM json_each(?) j CROSS JOIN assets a ON a.id = j.value"
)
_FILED_TO = (
    "UPDATE visibility_filing SET after = ?, takes = takes * ?"
    " WHERE user_id = ? AND object_type = ? AND object_id = ? AND after = ?"
)
_FILED = (
    "DELETE FROM visibility_filing"
    " WHERE user_id = ? AND object_type = ? AND object_id = ? AND after = ?"
)


def filing_page(filing: Row, limit: int) -> tuple[str, dict[str, object]]:
    kind = str(filing["object_type"])
    pairs = {
        "root": vt._ONE_USER_IN_ROOT.replace("{root}", "{object}"),
        "folder": vt._ONE_USER_UNDER_FOLDER.replace("{folder}", "{object}"),
    }.get(kind) or vt._MEMBERS_OF.get(kind)
    sql = (
        "SELECT DISTINCT asset_id FROM ("  # noqa: S608
        + pairs.format(user=":user", object=":object")
        + ") WHERE asset_id > :after ORDER BY asset_id LIMIT :limit"
        if pairs
        else _EVERY_FILE_PAGE
    )
    values = {
        "user": filing["user_id"],
        "object": filing["object_id"],
        "after": filing["after"],
        "limit": limit,
    }
    return sql, values


_PAGE_CALLS = (
    "INSERT INTO visibility_step_settle (user_id) VALUES (NULL)",
    "INSERT INTO visibility_step_answers (user_id) VALUES (NULL)",
    "INSERT INTO visibility_step_owe (user_id) VALUES (NULL)",
    "INSERT INTO visibility_step_settled (user_id) VALUES (NULL)",
)


_LOST = "SELECT asset_id FROM visibility_pending EXCEPT SELECT asset_id FROM visibility_decided"
_LEAVE = viewer_leftover.leave("= :user", _LOST, "1")


async def file_page(connection: Connection, filing: Row, files: Sequence[str], limit: int) -> None:
    from sift.kernel.access import default_covers
    from sift.kernel.cache_stamp import bump_cache_stamp
    from sift.kernel.changes import About, announce

    if filing["takes"] and filing["after"] == "":
        await visibility_owing.drop_where_nothing_is_left(connection, str(filing["user_id"]))
    await connection.execute(vt._CLEAR_PENDING)
    await connection.execute(_STAGE_FILED, (filing["user_id"], json.dumps(list(files))))
    *decided, settled = _PAGE_CALLS
    for statement in decided:
        await connection.execute(statement)
    if filing["takes"]:
        user, kind, thing = (str(filing[one]) for one in ("user_id", "object_type", "object_id"))
        await visibility_owing.name_the_reader(connection, user, kind, thing)
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(_LEAVE, {"user": user})
    await connection.execute(visibility_owing.ABOUT_TO_SETTLE)
    await connection.execute(settled)
    key = (filing["user_id"], filing["object_type"], filing["object_id"], filing["after"])
    await default_covers.leave_to_the_end(connection)
    done = len(files) < limit
    # nosemgrep: sift-no-string-built-sql
    await connection.execute(_FILED_TO, (FILES_DONE if done else files[-1], not done, *key))
    if done and filing["takes"]:
        announce(await bump_cache_stamp(connection, str(filing["user_id"])), About.LIBRARY)


async def take_the_rest(connection: Connection) -> None:
    # nosemgrep: sift-no-string-built-sql
    while (found := list(await connection.execute_fetchall(NEXT_TAKING))) != []:
        sql, values = filing_page(found[0], TAKEN_AT_START)
        # nosemgrep: sift-no-string-built-sql
        rows = await connection.execute_fetchall(sql, values)
        files = [str(row["asset_id"]) for row in rows]
        await file_page(connection, found[0], files, TAKEN_AT_START)


async def filed(connection: Connection, filing: Row) -> None:
    key = (filing["user_id"], filing["object_type"], filing["object_id"], filing["after"])
    await connection.execute(_FILED, key)


FILES_WAITING = "SELECT COUNT(*) AS n FROM visibility_move_files"
_FILES_LEFT = (
    "SELECT (SELECT COUNT(DISTINCT asset_id) FROM visibility_owed)"  # noqa: S608
    " + (SELECT COUNT(*) FROM visibility_refill r CROSS JOIN viewer_assets v"
    " ON v.user_id = r.user_id AND v.asset_id > r.after)"
    " + (" + FILES_WAITING + ") AS files, EXISTS (" + ANY_FILING + ") AS filing"
)


@dataclass(slots=True)
class Updating:
    left: int
    of: int
    filing: bool


_UPDATING: weakref.WeakKeyDictionary[Database, Updating] = weakref.WeakKeyDictionary()


def updating(database: Database) -> Updating | None:
    return _UPDATING.get(database)


async def measure(database: Database) -> bool:
    # nosemgrep: sift-no-string-built-sql
    row = await database.fetch_one(_FILES_LEFT)
    left, filing = (0, False) if row is None else (int(row["files"]), bool(row["filing"]))
    known = _UPDATING.get(database)
    if known is None:
        if left < DEFER_FROM and not filing:
            return False
        known = _UPDATING[database] = Updating(left, left, filing)
    known.of += max(0, left - known.left)
    known.left, known.filing = left, filing
    return True


def ended(database: Database) -> bool:
    return _UPDATING.pop(database, None) is not None
