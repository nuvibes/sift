# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from sift.kernel.access import visibility_tables as vt
from sift.kernel.db import Connection

CREATE = """
CREATE TABLE IF NOT EXISTS viewer_leftover (
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id TEXT NOT NULL,
  PRIMARY KEY (user_id, asset_id)
) WITHOUT ROWID
"""

ANY = "SELECT 1 FROM viewer_leftover LIMIT 1"

_LISTED = (
    "EXISTS (SELECT 1 FROM viewer_leftover l"
    " WHERE l.user_id = <<ROW>>.user_id AND l.asset_id = <<ROW>>.asset_id)"
)
_NOT_THEIRS = (
    "NOT EXISTS (SELECT 1 FROM viewer_assets v"
    " WHERE v.user_id = <<ROW>>.user_id AND v.asset_id = <<ROW>>.asset_id)"
)
_UNLISTED = (
    "DELETE FROM viewer_leftover WHERE user_id = <<ROW>>.user_id AND asset_id = <<ROW>>.asset_id"
)


def listed(row: str) -> str:
    return _LISTED.replace("<<ROW>>", row)


def not_theirs(row: str) -> str:
    return _NOT_THEIRS.replace("<<ROW>>", row)


def unlisted(row: str) -> str:
    return _UNLISTED.replace("<<ROW>>", row)


_LEAVE = (
    "INSERT INTO viewer_leftover (user_id, asset_id) SELECT v.user_id, v.asset_id"
    " FROM viewer_assets v WHERE v.user_id <<IS_READER>> AND v.asset_id IN (<<FILES>>)"
    " AND v.user_id IN (SELECT id FROM users WHERE role <> 'admin') AND <<WHEN>>"
    " ON CONFLICT DO NOTHING"
)


def leave(reader: str, files: str, when: str) -> str:
    return vt._filled(_LEAVE, IS_READER=reader, FILES=files, WHEN=when)


PAGE = 500

_NEXT = "SELECT user_id, asset_id FROM viewer_leftover LIMIT ?"
_PAIRS = "(SELECT value ->> 0 AS user_id, value ->> 1 AS asset_id FROM json_each(?)) p"
_CLEAR_WORDS = (
    "INSERT INTO viewer_words_step_unshown (slot, asset_id)"  # noqa: S608
    " SELECT s.slot, p.asset_id FROM " + _PAIRS + " CROSS JOIN viewer_word_slots s"
    " ON s.user_id = p.user_id WHERE " + not_theirs("p")
)
_CLEAR_KEYS = (
    "DELETE FROM viewer_order_keys WHERE (user_id, asset_id) IN"  # noqa: S608
    " (SELECT p.user_id, p.asset_id FROM " + _PAIRS + " WHERE " + not_theirs("p") + ")"
)
_CLEARED = (
    "DELETE FROM viewer_leftover WHERE (user_id, asset_id) IN"  # noqa: S608
    " (SELECT p.user_id, p.asset_id FROM " + _PAIRS + ")"
)


async def clear_page(connection: Connection, limit: int = PAGE) -> int:
    rows = await connection.execute_fetchall(_NEXT, (limit,))
    pairs = [[str(row[0]), str(row[1])] for row in rows]
    named = (json.dumps(pairs),)
    for statement in (_CLEAR_WORDS, _CLEAR_KEYS, _CLEARED):
        # nosemgrep: sift-no-string-built-sql
        await connection.execute(statement, named)
    return len(pairs)
