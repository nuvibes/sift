# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a viewer's own order keys and words still hold of files taken from them many at a time.

Clearing both costs several times what taking the verdict's rows does, so a write that takes many
lists the pairs here first, the verdict's triggers leave a listed pair's rows, and pages clear them
(`visibility_refill`). A reader of either joins the verdict: a row left is never a file shown.
"""

from __future__ import annotations

import json

from sift.kernel.access import visibility_tables as vt
from sift.kernel.db import Connection

# No reference to the file: one removed still has its keys cleared by this row's page.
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
    """Whether the pair in `row`, a trigger's or an alias, is listed."""
    return _LISTED.replace("<<ROW>>", row)


def not_theirs(row: str) -> str:
    """Whether the verdict holds no row of the pair in `row`."""
    return _NOT_THEIRS.replace("<<ROW>>", row)


def unlisted(row: str) -> str:
    """The pair in `row` let off the list."""
    return _UNLISTED.replace("<<ROW>>", row)


# An admin holds neither keys nor words, so nothing of theirs is left.
_LEAVE = (
    "INSERT INTO viewer_leftover (user_id, asset_id) SELECT v.user_id, v.asset_id"
    " FROM viewer_assets v WHERE v.user_id <<IS_READER>> AND v.asset_id IN (<<FILES>>)"
    " AND v.user_id IN (SELECT id FROM users WHERE role <> 'admin') AND <<WHEN>>"
    " ON CONFLICT DO NOTHING"
)


def leave(reader: str, files: str, when: str) -> str:
    """The pairs of `files` a write is about to take from `reader`, listed; before the take."""
    return vt._filled(_LEAVE, IS_READER=reader, FILES=files, WHEN=when)


#: Pairs a page.
PAGE = 500

_NEXT = "SELECT user_id, asset_id FROM viewer_leftover LIMIT ?"
_PAIRS = "(SELECT value ->> 0 AS user_id, value ->> 1 AS asset_id FROM json_each(?)) p"
# Read against the verdict in the page's own write: a file theirs again keeps its rows.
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
    """The keys and words of up to `limit` listed pairs cleared; how many pairs were listed."""
    rows = await connection.execute_fetchall(_NEXT, (limit,))
    pairs = [[str(row[0]), str(row[1])] for row in rows]
    named = (json.dumps(pairs),)
    for statement in (_CLEAR_WORDS, _CLEAR_KEYS, _CLEARED):
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(statement, named)
    return len(pairs)
