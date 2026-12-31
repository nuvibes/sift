# SPDX-License-Identifier: AGPL-3.0-or-later
"""A grant too large to decide while its press waits: the filing kept for it, and the pages it is
decided in afterwards."""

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

#: A widening too large to decide while its press waits (`DEFER_FROM` pairs or more): its pairs
#: are filed after it, a page at a time from `after` on, so a guest sees less than was granted until
#: the last page and never more. `takes` 1: a narrowing whose press takes the user's rows of its
#: files in these pages (`visibility_withdrawing.pressed`), so they go before any other filing's.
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


#: A grant row that can only show a user more (a share made, a restrict taken away): filed after its
#: press, so a guest sees less than was granted until the last page and never more.
WIDENING = {"INSERT": "NEW.effect = 'share'", "DELETE": "OLD.effect = 'restrict'"}

#: A grant row that can only show a user less (a restrict made, a share taken away). A large one
#: takes the user's rows of every file it reaches away in its press (`withdrawn`), and those files
#: are then filed again, as a widening is: what another grant still shows comes back page by page,
#: and what the grant hid is never seen after the press. A press that pages it (`MAY_PAGE`) takes
#: only what no other grant shows, and answers after its last page.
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
#: Set beside it, inside one write, by a press that then runs a large narrowing's pages itself.
MAY_PAGE = "INSERT OR IGNORE INTO visibility_may_defer (id) VALUES (2)"
MAY_PAGE_IF_DEFERRING = "INSERT OR IGNORE INTO visibility_may_defer (id) SELECT 2 FROM visibility_may_defer WHERE id = 1"
NO_PAGE = "DELETE FROM visibility_may_defer WHERE id = 2"
_PAGED = "EXISTS (SELECT 1 FROM visibility_may_defer WHERE id = 2)"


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

# A narrowing filed later: the user's rows of its files taken away, the files owed to
# their counts (`visibility_owing`), and each file then decided again by the filing.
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
        # None of one its press pages, as a limit: a filter reads every file to keep none.
        " LIMIT CASE WHEN <<PAGED>> THEN 0 ELSE -1 END"
    )
    .replace("<<FILED_NOW>>", _FILED_NOW)
    .replace("<<PAGED>>", _PAGED)
)
#: The step that takes the staged rows from the one User they are of, their files owed first.
WITHDRAW = "withdraw"
WITHDRAW_BODY = (
    *visibility_owing.lost("= NEW.user_id", "SELECT asset_id FROM visibility_pending", "1"),
    vt._DELETE_STAGED,
)
_WITHDRAWN = (
    "INSERT INTO visibility_step_withdraw (user_id) SELECT <<ROW>>.subject_user_id"
    " WHERE <<NARROWING>> AND " + _FILED_NOW
)
# The filing kept, started again where one was under way; a grant on the whole library under ''.
GLOBAL = "global"
_FILED_LATER = (
    "INSERT INTO visibility_filing (user_id, object_type, object_id, takes)"
    " SELECT <<ROW>>.subject_user_id, <<ROW>>.object_type, <<OBJECT>>, <<NARROWING>> AND <<PAGED>>"
    " WHERE <<DEFERRED>> ON CONFLICT DO UPDATE SET after = '', takes = MAX(takes, excluded.takes)"
).replace("<<PAGED>>", _PAGED)
# As a limit, read once before the pairs: a filter would walk every pair of a grant just filed.
_NOT_FILED_LATER = " LIMIT CASE WHEN " + _FILED_NOW + " THEN 0 ELSE -1 END"
_EVERY_FILE_PAGE = "SELECT id AS asset_id FROM assets WHERE id > :after ORDER BY id LIMIT :limit"

ANY_FILING = "SELECT 1 FROM visibility_filing LIMIT 1"
_FILINGS = "SELECT user_id, object_type, object_id, after, takes FROM visibility_filing"
#: One that takes first: until its last page the User is shown files nothing gives them.
NEXT_FILING = _FILINGS + " ORDER BY takes DESC LIMIT 1"
NEXT_TAKING = _FILINGS + " WHERE takes = 1 LIMIT 1"
WHO_IS_TAKEN_FROM = "SELECT DISTINCT user_id FROM visibility_filing WHERE takes = 1"
IS_TAKEN_FROM = "SELECT 1 FROM visibility_filing WHERE user_id = ? AND takes = 1 LIMIT 1"
#: A filing folded into one of the whole library (`visibility_beside`) goes on taking in it.
STILL_TAKES = (
    "UPDATE visibility_filing SET takes = 1"
    " WHERE user_id = OLD.user_id AND object_type = 'global' AND after <> '~'"
)
CLEAR_FILING = "DELETE FROM visibility_filing"

#: Where a filing stands with every file decided and its default covers still to pick
#: (`default_covers.due`): after every id.
FILES_DONE = "~"

#: The files a start takes at a time.
TAKEN_AT_START = 50_000

_STAGE_FILED = (
    "INSERT INTO visibility_pending (user_id, asset_id)"
    " SELECT ?, a.id FROM json_each(?) j CROSS JOIN assets a ON a.id = j.value"
)
# Moved on past the page; unless a widening since started it again.
_FILED_TO = (
    "UPDATE visibility_filing SET after = ?, takes = takes * ?"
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


# Of a page that takes: the pairs lost, whose keys and words are cleared in pages of their own.
_LOST = "SELECT asset_id FROM visibility_pending EXCEPT SELECT asset_id FROM visibility_decided"
_LEAVE = viewer_leftover.leave("= :user", _LOST, "1")


async def file_page(connection: Connection, filing: Row, files: Sequence[str], limit: int) -> None:
    """One page of a filing decided, as its press would have, and the filing moved on past it."""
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
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(_LEAVE, {"user": user})
    await connection.execute(visibility_owing.ABOUT_TO_SETTLE)
    await connection.execute(settled)
    key = (filing["user_id"], filing["object_type"], filing["object_id"], filing["after"])
    await default_covers.leave_to_the_end(connection)
    done = len(files) < limit
    # nosemgrep: sift-no-string-built-sql (module constants)
    await connection.execute(_FILED_TO, (FILES_DONE if done else files[-1], not done, *key))
    if done and filing["takes"]:
        # Again: a picture fetched before its file's page was given a lasting address.
        announce(await bump_cache_stamp(connection, str(filing["user_id"])), About.LIBRARY)


async def take_the_rest(connection: Connection) -> None:
    """At a start, before anything is served: every narrowing a stop left part taken, to its last
    file. No other write waits on a start, so it is one write."""
    # nosemgrep: sift-no-string-built-sql (module constants)
    while (found := list(await connection.execute_fetchall(NEXT_TAKING))) != []:
        sql, values = filing_page(found[0], TAKEN_AT_START)
        # nosemgrep: sift-no-string-built-sql (module constants and named values only)
        rows = await connection.execute_fetchall(sql, values)
        files = [str(row["asset_id"]) for row in rows]
        await file_page(connection, found[0], files, TAKEN_AT_START)


async def filed(connection: Connection, filing: Row) -> None:
    """A filing over, its files decided and its covers picked; unless a press started it again."""
    key = (filing["user_id"], filing["object_type"], filing["object_id"], filing["after"])
    await connection.execute(_FILED, key)


# --- how far the pages are -----------------------------------------------------------------------

#: The files a move left waiting.
FILES_WAITING = "SELECT COUNT(*) AS n FROM visibility_move_files"
# A file owed to several Users is one, and a page counts it for them all.
_FILES_LEFT = (
    "SELECT (SELECT COUNT(DISTINCT asset_id) FROM visibility_owed)"  # noqa: S608
    " + (SELECT COUNT(*) FROM visibility_refill r CROSS JOIN viewer_assets v"
    " ON v.user_id = r.user_id AND v.asset_id > r.after)"
    " + (" + FILES_WAITING + ") AS files, EXISTS (" + ANY_FILING + ") AS filing"
)


@dataclass(slots=True)
class Updating:
    """A large press's pages as they go: the files left, of the most there were."""

    left: int
    of: int
    #: Whether a filing is still finding files, so no number is all of them.
    filing: bool


_UPDATING: weakref.WeakKeyDictionary[Database, Updating] = weakref.WeakKeyDictionary()


def updating(database: Database) -> Updating | None:
    """What a large press left that its pages are at now, as last measured; None for a small one."""
    return _UPDATING.get(database)


async def measure(database: Database) -> bool:
    """Read how far the pages are; whether there is anything to show, `DEFER_FROM` files at first."""
    # nosemgrep: sift-no-string-built-sql (module constants)
    row = await database.fetch_one(_FILES_LEFT)
    left, filing = (0, False) if row is None else (int(row["files"]), bool(row["filing"]))
    known = _UPDATING.get(database)
    if known is None:
        if left < DEFER_FROM and not filing:
            return False
        known = _UPDATING[database] = Updating(left, left, filing)
    # Files owed since are more to do, and take nothing off what is done.
    known.of += max(0, left - known.left)
    known.left, known.filing = left, filing
    return True


def ended(database: Database) -> bool:
    """The pages are over; whether they were shown."""
    return _UPDATING.pop(database, None) is not None
