# SPDX-License-Identifier: AGPL-3.0-or-later
"""A grant too large to decide while its press waits: the filing kept for it, and the pages it is
decided in afterwards."""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access import visibility_tables as vt
from sift.kernel.db import Connection, Row

#: A widening too large to decide while its press waits (`DEFER_FROM` pairs or more): its pairs
#: are filed after it, a page at a time from `after` on, so a guest sees less than was granted until
#: the last page and never more. A narrowing is never filed later.
CREATE_FILING = """
CREATE TABLE IF NOT EXISTS visibility_filing (
  user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  object_type TEXT NOT NULL,
  object_id   TEXT NOT NULL,
  after       TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (user_id, object_type, object_id)
) WITHOUT ROWID
"""


#: A grant row that can only show a user more (a share made, a restrict taken away): filed after its
#: press, so a guest sees less than was granted until the last page and never more.
WIDENING = {"INSERT": "NEW.effect = 'share'", "DELETE": "OLD.effect = 'restrict'"}

#: A grant row that can only show a user less (a restrict made, a share taken away). A large one
#: takes the user's rows of every file it reaches away in its press (`withdrawn`), and those files
#: are then filed again, as a widening is: what another grant still shows comes back page by page,
#: and what the grant hid is never seen after the press.
NARROWING = {"INSERT": "NEW.effect = 'restrict'", "DELETE": "OLD.effect = 'share'"}


def widening(event: str, tail: str) -> str | None:
    """The widening test for a grant trigger on `event`; none for an update's or its `_was` half."""
    return None if tail else WIDENING.get(event)


def narrowing(event: str, tail: str) -> str | None:
    """The narrowing test for a grant trigger on `event`; none for an update's or its `_was` half."""
    return None if tail else NARROWING.get(event)


#: Set by a caller that files what it defers (the sharing press): any other write decides in place.
CREATE_MAY_DEFER = "CREATE TABLE IF NOT EXISTS visibility_may_defer (id INTEGER PRIMARY KEY)"
MAY_DEFER = "INSERT OR IGNORE INTO visibility_may_defer (id) VALUES (1)"
NO_DEFER = "DELETE FROM visibility_may_defer"


#: From this many pairs a widening is filed after its press: at about 29 microseconds a pair (a
#: 100,000-file fixture), one decided in place holds the writer at most about half its 250 ms budget.
DEFER_FROM = 4_000

#: Pairs filed per page: about 15 microseconds a pair decided at a million files, so about 20 ms.
FILING_PAGE = 1_000

# Whether the grant row `ROW` defers its pairs: a widening or a narrowing, by a caller that files,
# of many pairs.
_DEFERRED = (
    "(<<WIDENING>> AND EXISTS (SELECT 1 FROM visibility_may_defer)"
    " AND (SELECT COUNT(*) FROM (SELECT 1 FROM (<<PAIRS>>) LIMIT <<N>>)) >= <<N>>)"
)

# A narrowing filed later: the user's rows of its files taken away, their counts refilled
# (`visibility_refill`), and each file then decided again by the filing.
_FILED_NOW = (
    "EXISTS (SELECT 1 FROM visibility_filing f WHERE f.user_id = <<ROW>>.subject_user_id"
    " AND f.object_type = <<ROW>>.object_type AND f.object_id = <<OBJECT>> AND f.after = '')"
)
_WITHDRAWN_STAGE = (
    "INSERT INTO visibility_pending (user_id, asset_id)"
    " SELECT DISTINCT p.user_id, p.asset_id FROM (<<PAIRS>>) p"
    " CROSS JOIN viewer_assets v ON v.user_id = p.user_id AND v.asset_id = p.asset_id"
    " WHERE <<NARROWING>> AND <<FILED_NOW>>"
).replace("<<FILED_NOW>>", _FILED_NOW)
_WITHDRAWN_REFILL = (
    "INSERT INTO visibility_step_refill (user_id) SELECT <<ROW>>.subject_user_id"
    " WHERE <<NARROWING>> AND <<FILED_NOW>>"
).replace("<<FILED_NOW>>", _FILED_NOW)
# The filing kept, started again where one was under way; a grant on the whole library under ''.
GLOBAL = "global"
_FILED_LATER = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id)"
    " SELECT <<ROW>>.subject_user_id, <<ROW>>.object_type, <<OBJECT>> WHERE <<DEFERRED>>"
    " ON CONFLICT DO UPDATE SET after = ''"
)
# As a limit, read once before the pairs: a filter would walk every pair of a grant just filed.
_NOT_FILED_LATER = " LIMIT CASE WHEN " + _FILED_NOW + " THEN 0 ELSE -1 END"
_EVERY_FILE_PAGE = "SELECT id AS asset_id FROM assets WHERE id > :after ORDER BY id LIMIT :limit"

ANY_FILING = "SELECT 1 FROM visibility_filing LIMIT 1"
NEXT_FILING = "SELECT user_id, object_type, object_id, after FROM visibility_filing LIMIT 1"
CLEAR_FILING = "DELETE FROM visibility_filing"

#: Where a filing stands with every file decided and its default covers still to pick
#: (`default_covers.due`): after every id.
FILES_DONE = "~"

# A filing reads its files through its thing, so a file that left the thing before its page would
# never be decided. Where a write may have taken one (members were read before they changed, or a
# move other than the filing's own waits), the rest of the User's library is filed instead.
_UNDER_WAY = "object_type <> 'global' AND after <> '" + FILES_DONE + "'"
_MOVED_ELSEWHERE = (
    "SELECT 1 FROM visibility_move m CROSS JOIN visibility_filing f"  # noqa: S608
    " ON f.object_type = CASE m.kind WHEN 'folder' THEN 'folder' WHEN 'site' THEN 'site'"
    " WHEN 'username' THEN 'site' END"
    " WHERE f.after <> '" + FILES_DONE + "' AND f.object_id IS NOT CASE m.kind"
    " WHEN 'username' THEN (SELECT site_id FROM usernames WHERE id = m.object_id)"
    " ELSE m.object_id END"
)
MAY_HAVE_LEFT = (
    "SELECT 1 WHERE EXISTS (SELECT 1 FROM visibility_filing WHERE " + _UNDER_WAY + ")"  # noqa: S608
    " AND (EXISTS (SELECT 1 FROM visibility_members) OR EXISTS (" + _MOVED_ELSEWHERE + "))"
)
FILE_THE_REST = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id, after)"  # noqa: S608
    " SELECT user_id, 'global', '', MIN(after) FROM visibility_filing WHERE "
    + _UNDER_WAY
    + " GROUP BY user_id ON CONFLICT (user_id, object_type, object_id) DO UPDATE"
    " SET after = MIN(after, excluded.after)",
    "DELETE FROM visibility_filing WHERE " + _UNDER_WAY,  # noqa: S608
)
_STAGE_FILED = (
    "INSERT INTO visibility_pending (user_id, asset_id)"
    " SELECT ?, a.id FROM json_each(?) j CROSS JOIN assets a ON a.id = j.value"
)
# Moved on past the page; unless a widening since started it again.
_FILED_TO = (
    "UPDATE visibility_filing SET after = ?"
    " WHERE user_id = ? AND object_type = ? AND object_id = ? AND after = ?"
)
_FILED = (
    "DELETE FROM visibility_filing"
    " WHERE user_id = ? AND object_type = ? AND object_id = ? AND after = ?"
)


def filing_page(filing: Row, limit: int) -> tuple[str, dict[str, object]]:
    """The next page of a filing's files, as a read and its values: in order of id, from `after`."""
    kind = str(filing["object_type"])
    pairs = {
        "root": vt._ONE_USER_IN_ROOT.replace("{root}", "{object}"),
        "folder": vt._ONE_USER_UNDER_FOLDER.replace("{folder}", "{object}"),
    }.get(kind) or vt._MEMBERS_OF.get(kind)
    sql = (
        "SELECT DISTINCT asset_id FROM ("  # noqa: S608 (module constants and named values only)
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


#: A filed page's steps, in order. The counts are always owed, so a page holds the writer for its
#: decisions alone and the fold pages move them.
_PAGE_CALLS = (
    "INSERT INTO visibility_step_settle (user_id) VALUES (NULL)",
    "INSERT INTO visibility_step_answers (user_id) VALUES (NULL)",
    "INSERT INTO visibility_step_owe (user_id) VALUES (NULL)",
    "INSERT INTO visibility_step_settled (user_id) VALUES (NULL)",
)


async def file_page(connection: Connection, filing: Row, files: Sequence[str], limit: int) -> None:
    """One page of a filing decided, as its press would have, and the filing moved on past it."""
    from sift.kernel.access import default_covers

    await connection.execute(vt._CLEAR_PENDING)
    await connection.execute(_STAGE_FILED, (filing["user_id"], json.dumps(list(files))))
    for statement in _PAGE_CALLS:
        await connection.execute(statement)
    key = (filing["user_id"], filing["object_type"], filing["object_id"], filing["after"])
    await default_covers.leave_to_the_end(connection)
    done = len(files) < limit
    await connection.execute(_FILED_TO, (FILES_DONE if done else files[-1], *key))


async def filed(connection: Connection, filing: Row) -> None:
    """A filing over, its files decided and its covers picked; unless a press started it again."""
    key = (filing["user_id"], filing["object_type"], filing["object_id"], filing["after"])
    await connection.execute(_FILED, key)
