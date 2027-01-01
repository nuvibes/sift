# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sift.kernel.access import (
    shown_to,
    tables_held,
    visibility_arrivals,
    visibility_beside,
    visibility_hiding,
    visibility_moving,
    visibility_newest,
    visibility_owing,
    visibility_sums,
    visibility_verdict,
)
from sift.kernel.access import visibility_tables as vt
from sift.kernel.access.visibility_deferred import (
    _DEFERRED,
    _FILED_LATER,
    _NOT_FILED_LATER,
    _PAGE_CALLS,
    _WITHDRAWN,
    _WITHDRAWN_STAGE,
    CLEAR_FILING,
    CREATE_FILING,
    CREATE_MAY_DEFER,
    DEFER_FROM,
    NEXT_FILING,
    NO_DEFER,
    take_the_rest,
)
from sift.kernel.audience import Audience
from sift.kernel.changes import view_moved
from sift.kernel.db import Connection, before_commit
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.access.visibility import Counted, _Recompute

log = get_logger("sift.kernel.access.visibility")

RECOMPUTE = "visibility_step_"

_CREATE_STEP = "CREATE VIEW IF NOT EXISTS visibility_step_<<STEP>> (user_id) AS SELECT NULL WHERE 0"

_DROP_ONE_VIEW = "DROP VIEW IF EXISTS visibility_recompute"

RUN = "INSERT INTO visibility_step_<<STEP>> (user_id) VALUES (NULL)"
RUN_USER = "INSERT INTO visibility_step_user (user_id) VALUES (<<USER>>)"
THINGS, LINKS = "_things", "_links"
PARTS = (THINGS, LINKS)

CREATE = """
CREATE TABLE IF NOT EXISTS visibility_decided (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id  TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  concealed INTEGER NOT NULL,
  PRIMARY KEY (user_id, asset_id)
) WITHOUT ROWID
"""

_CLEAR = "DELETE FROM visibility_decided"

_LET_GO = (
    "DELETE FROM visibility_pending"
    " WHERE (SELECT d.concealed FROM visibility_decided d"
    "         WHERE d.user_id = visibility_pending.user_id"
    "           AND d.asset_id = visibility_pending.asset_id)"
    "    IS (SELECT v.concealed FROM viewer_assets v"
    "         WHERE v.user_id = visibility_pending.user_id"
    "           AND v.asset_id = visibility_pending.asset_id)"
)

_INSERT_DECIDED = (
    "INSERT INTO viewer_assets (user_id, asset_id, concealed)"
    " SELECT d.user_id, d.asset_id, d.concealed"
    " FROM visibility_pending s CROSS JOIN visibility_decided d"
    " ON d.user_id = s.user_id AND d.asset_id = s.asset_id"
)

SETTLE, SETTLED = "settle", "settled"


CREATE_UNDECIDED = "CREATE TABLE IF NOT EXISTS visibility_undecided (asset_id TEXT NOT NULL)"
CLEAR_UNDECIDED = "DELETE FROM visibility_undecided"
ANY_UNDECIDED = visibility_beside.ANY_UNDECIDED
_RECORD_UNDECIDED = "INSERT INTO visibility_undecided (asset_id) SELECT <<FILE>> WHERE <<WHEN>>"
_STAGE_UNDECIDED = (
    "INSERT INTO visibility_pending (user_id, asset_id) SELECT u.id, f.asset_id FROM"
    " (SELECT DISTINCT o.asset_id FROM visibility_undecided o JOIN assets a ON a.id = o.asset_id) f"
    " CROSS JOIN users u"
)
DECIDE = "decide"
RUN_DECIDE = "INSERT INTO visibility_step_decide (user_id) VALUES (NULL)"


def undecided(file: str, when: str) -> str:
    return _RECORD_UNDECIDED.replace("<<FILE>>", file).replace("<<WHEN>>", when)


def steps() -> list[tuple[str, list[str]]]:
    from sift.kernel.access import visibility as v

    decide = "INSERT INTO visibility_decided (user_id, asset_id, concealed)" + vt._filled(
        visibility_verdict._VERDICT_ROWS, PAIRS=vt._STAGED
    )
    settle = [_CLEAR, vt._CLEAR_PLACES, v._FILL_STAGED_PLACES, decide, vt._CLEAR_PLACES, _LET_GO]
    settled = [vt._DELETE_STAGED, _INSERT_DECIDED, _CLEAR, vt._CLEAR_PENDING]
    once = [
        vt._CLEAR_PENDING,
        _STAGE_UNDECIDED,
        CLEAR_UNDECIDED,
        *(RUN.replace("<<STEP>>", step) for step in (SETTLE, ANSWERS, SETTLED)),
    ]
    return [(SETTLE, settle), (SETTLED, settled), (DECIDE, once)]


CREATE_OWED = """
CREATE TABLE IF NOT EXISTS visibility_owed (
  asset_id  TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  concealed INTEGER,
  owed      INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (asset_id, user_id)
) WITHOUT ROWID
"""
CREATE_OWED_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_visibility_owed_now ON visibility_owed(asset_id) WHERE owed = 0"
)

CREATE_MEMBERS = """
CREATE TABLE IF NOT EXISTS visibility_members (
  asset_id  TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  side      INTEGER NOT NULL,
  kind      TEXT NOT NULL,
  object_id TEXT NOT NULL,
  n         INTEGER NOT NULL,
  bytes     INTEGER NOT NULL,
  ms        INTEGER NOT NULL,
  PRIMARY KEY (asset_id, side, kind, object_id)
) WITHOUT ROWID
"""

CREATE_MOVED = """
CREATE TABLE IF NOT EXISTS visibility_moved (
  asset_id TEXT NOT NULL,
  user_id  TEXT NOT NULL,
  dn       INTEGER NOT NULL,
  dc       INTEGER NOT NULL,
  read     INTEGER NOT NULL,
  size     INTEGER NOT NULL,
  time     INTEGER NOT NULL,
  PRIMARY KEY (read, asset_id, user_id)
) WITHOUT ROWID
"""

DROP_MOVED = "DROP TABLE IF EXISTS visibility_moved"


TABLES = (
    CREATE_OWED,
    CREATE_OWED_INDEX,
    CREATE_MEMBERS,
    CREATE_MOVED,
    CREATE_FILING,
    CREATE_MAY_DEFER,
)

TOUCH, ANSWERS, ROWS, FOLD, OWE, GOING = "touch", "answers", "rows", "fold", "owe", "going"
TOUCH_CALL, ROWS_CALL = (RUN.replace("<<STEP>>", step) for step in (TOUCH, ROWS))

FOLD_PAGE = "fold_page"

# quirk: SQLite from 3.54 refuses a CTE in a program that already holds 1,000 cursors
FOLD_READ, FOLD_ANSWERS = "fold_read", "fold_answers"
ANSWERS_A_STEP = 12

FOLD_BEFORE = "fold_before"

OWED_FROM = 1_000
LEFT_FROM = 250
FIRST_COUNTED = 50

ASSETS = "<<ASSETS>>"

_TOUCHED = "SELECT asset_id FROM visibility_owed WHERE owed = 0"
_STAGED_FILES = "SELECT asset_id FROM visibility_pending"

_STAGED_THERE = (
    "SELECT DISTINCT s.asset_id FROM visibility_pending s JOIN assets a ON a.id = s.asset_id"
)

_STALE_MEMBERS = (
    "DELETE FROM visibility_members WHERE asset_id IN (SELECT asset_id FROM visibility_pending)"
    " AND NOT EXISTS (SELECT 1 FROM visibility_owed o WHERE o.asset_id = visibility_members.asset_id)"
)

_FILL_MOVED = (
    "INSERT INTO visibility_moved (asset_id, user_id, dn, dc, read, size, time)"
    " SELECT o.asset_id, o.user_id,"
    " (v.asset_id IS NOT NULL) - (o.concealed IS NOT NULL),"
    " COALESCE(v.concealed, 0) - COALESCE(o.concealed, 0),"
    " EXISTS (SELECT 1 FROM visibility_members r WHERE r.asset_id = o.asset_id AND r.side = 0),"
    " COALESCE(a.size_bytes, 0), COALESCE(a.duration_ms, 0)"
    " FROM visibility_owed o"
    " LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " LEFT JOIN assets a ON a.id = o.asset_id"
    " WHERE o.asset_id IN (<<ASSETS>>) AND o.concealed IS NOT v.concealed"
)
_ANSWER_MOVED = "visibility_moved"
CLEAR_MOVED = "DELETE FROM visibility_moved"
_MOVED_READ = "SELECT asset_id FROM visibility_moved WHERE read = 1"
_MOVED_READ_GO = "DELETE FROM visibility_moved WHERE read = 1"

CREATE_READ = (
    "CREATE TABLE IF NOT EXISTS visibility_read (asset_id TEXT NOT NULL PRIMARY KEY) WITHOUT ROWID"
)
CLEAR_READ = "DELETE FROM visibility_read"
_LIST_READ = (
    "INSERT INTO visibility_read (asset_id) SELECT DISTINCT asset_id FROM visibility_members"
    " WHERE side = 0 AND asset_id IN (<<ASSETS>>)"
)
_READ_LISTED = "SELECT asset_id FROM visibility_read"
_KIND_MOVED = (
    "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted, concealed,"
    " permitted_bytes, concealed_bytes, permitted_ms, concealed_ms)<<SUMMED>>"
    " ON CONFLICT (user_id, kind, object_id) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed,"
    " permitted_bytes = permitted_bytes + excluded.permitted_bytes,"
    " concealed_bytes = concealed_bytes + excluded.concealed_bytes,"
    " permitted_ms = permitted_ms + excluded.permitted_ms,"
    " concealed_ms = concealed_ms + excluded.concealed_ms"
)
_PAIR_MOVED = (
    "INSERT INTO viewer_pair_counts (user_id, kind_a, id_a, kind_b, id_b, permitted, concealed)"
    "<<SUMMED>>"
    " ON CONFLICT (user_id, kind_a, id_a, kind_b, id_b) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed"
)
_FILE_MOVED = (
    "INSERT INTO viewer_stats (user_id, permitted, concealed, permitted_bytes, concealed_bytes)"
    "<<SUMMED>>"
    " ON CONFLICT (user_id) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed,"
    " permitted_bytes = permitted_bytes + excluded.permitted_bytes,"
    " concealed_bytes = concealed_bytes + excluded.concealed_bytes"
)

# quirk: SQLite overrides a conflict clause inside a trigger with that of the statement that fired it
_RECORD = (
    "INSERT INTO visibility_owed (asset_id, user_id, concealed)"
    " SELECT s.asset_id, s.user_id, v.concealed"
    " FROM visibility_pending s JOIN assets a ON a.id = s.asset_id"
    " LEFT JOIN viewer_assets v ON v.user_id = s.user_id AND v.asset_id = s.asset_id"
    " WHERE NOT EXISTS (SELECT 1 FROM visibility_owed o"
    " WHERE o.asset_id = s.asset_id AND o.user_id = s.user_id) AND NOT EXISTS (SELECT 1"
    " FROM visibility_refill r WHERE r.user_id = s.user_id AND s.asset_id > r.after)"
)

_DUE_NOW = (
    "UPDATE visibility_owed SET owed = 0"
    " WHERE owed = 1 AND asset_id IN (SELECT asset_id FROM visibility_pending)"
)
_DUE_NOW_BACK = visibility_owing.gives_back("SELECT asset_id FROM visibility_pending")

_OWE = (
    "UPDATE visibility_owed SET owed = 1"
    " WHERE asset_id IN (SELECT asset_id FROM visibility_pending)"
)

RUN_FOLD = "INSERT INTO visibility_step_fold (user_id) VALUES (NULL)"
RUN_FOLD_PAGE = "INSERT INTO visibility_step_fold_page (user_id) VALUES (NULL)"

ANY_FILE_OWED = "SELECT 1 FROM visibility_owed WHERE owed = 1 LIMIT 1"
ANY_OWED = (
    "SELECT 1 FROM visibility_owed WHERE owed = 1 UNION ALL "  # noqa: S608
    + visibility_sums.ANY
    + " UNION ALL SELECT 1 FROM visibility_move LIMIT 1"
)

_PAID = "DELETE FROM visibility_owed WHERE asset_id IN (<<ASSETS>>)"
_MEMBERS_PAID = "DELETE FROM visibility_members WHERE asset_id IN (<<ASSETS>>)"
CLEAR_OWED = "DELETE FROM visibility_owed"
CLEAR_MEMBERS = "DELETE FROM visibility_members"

ANY_TOUCHED = "SELECT 1 FROM visibility_owed WHERE owed = 0 LIMIT 1"

_MANY_TOUCHED = (
    "SELECT 1 WHERE (SELECT COUNT(*) FROM (SELECT 1 FROM visibility_owed WHERE owed = 0"
    " LIMIT :most)) >= :most"
)
_LOST = (
    " FROM visibility_owed o"
    " LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " WHERE o.owed = 0 AND o.concealed IS NOT NULL"
    " AND (v.asset_id IS NULL OR v.concealed > o.concealed)"
)
_NAME_WHO_LOST_MANY = (
    "INSERT INTO visibility_owing (user_id, theirs, behind) SELECT o.user_id, "
    + vt._filled(
        visibility_owing.FEWER_LEFT,
        WEIGHED="2 * SUM(v.asset_id IS NULL) + SUM(v.asset_id IS NOT NULL)",
        WHO="o.user_id",
    )
    + ", 1"
    + _LOST
    + " GROUP BY o.user_id HAVING COUNT(*) >= :many"
    " ON CONFLICT (user_id) DO UPDATE SET theirs = MAX(theirs, excluded.theirs)"
)
_OWE_TOUCHED = (
    "UPDATE visibility_owed SET owed = 1 WHERE owed = 0 AND asset_id NOT IN ("  # noqa: S608
    "SELECT o.asset_id"
    + _LOST
    + " AND o.user_id NOT IN (SELECT user_id FROM visibility_owing)"
    + " UNION ALL SELECT o.asset_id FROM (SELECT asset_id, user_id, concealed FROM visibility_owed"
    " WHERE owed = 0 LIMIT :first) o CROSS JOIN viewer_assets v"
    " ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " WHERE v.concealed <= COALESCE(o.concealed, 1))"
)

DUE_PAGE = (
    "UPDATE visibility_owed SET owed = 0 WHERE asset_id IN"
    " (SELECT DISTINCT asset_id FROM visibility_owed WHERE owed = 1 LIMIT ?)"
)
DUE_PAGE_BACK = visibility_owing.GIVES_BACK_TOUCHED
DUE_USERS = "SELECT DISTINCT user_id FROM visibility_owed WHERE owed = 0"

DROP_USER_OWED = "DELETE FROM visibility_owed WHERE user_id = <<USER>>"

_ARM = (
    "SELECT m.asset_id, '<<KIND>>' AS kind, m.<<COLUMN>> AS object_id, <<N>> AS n,"
    " <<BYTES>> AS bytes, <<MS>> AS ms FROM <<SOURCE>> m<<SIZED>>"
    " WHERE m.asset_id IN (<<ASSETS>>) AND <<READ>> GROUP BY m.asset_id, m.<<COLUMN>>"
)
_FILE_ARM = (
    "SELECT a.id AS asset_id, '' AS kind, '' AS object_id, 1 AS n,"
    " COALESCE(a.size_bytes, 0) AS bytes, COALESCE(a.duration_ms, 0) AS ms"
    " FROM assets a WHERE a.id IN (<<ASSETS>>) AND <<READ>>"
)
_MARK_ARM = (
    "SELECT a.id, k.column1, '', 0, 0, 0 FROM assets a CROSS JOIN (VALUES <<MARKS>>) k"
    " WHERE a.id IN (<<ASSETS>>) AND NOT EXISTS (SELECT 1 FROM visibility_members r"
    " WHERE r.asset_id = a.id AND r.side = 0 AND r.kind = k.column1)"
)
_MARKED = (
    "EXISTS (SELECT 1 FROM visibility_members r"
    " WHERE r.asset_id = <<ID>> AND r.side = 0 AND r.kind = '#<<KIND>>')"
)
_READ_MEMBERS = (
    "INSERT INTO visibility_members (asset_id, side, kind, object_id, n, bytes, ms)"
    " SELECT asset_id, <<SIDE>>, kind, object_id, n, bytes, ms FROM (<<ARMS>>)"
)

_ANY_MEMBERS = "(SELECT 1 FROM visibility_members LIMIT 1) g"

_SIDES = (
    "SELECT o.user_id, m.kind, m.object_id, -m.n AS n, -m.n * o.concealed AS c,"
    " -m.bytes AS b, -m.bytes * o.concealed AS cb, -m.ms AS ms, -m.ms * o.concealed AS cms"
    " FROM <<ANY_MEMBERS>> CROSS JOIN visibility_owed o"
    " JOIN visibility_members m ON m.asset_id = o.asset_id AND m.side = 0"
    " WHERE o.asset_id IN (<<ASSETS>>) AND o.concealed IS NOT NULL AND m.n != 0 AND <<WHICH>>"
    " UNION ALL"
    " SELECT o.user_id, m.kind, m.object_id, m.n, m.n * v.concealed,"
    " m.bytes, m.bytes * v.concealed, m.ms, m.ms * v.concealed"
    " FROM <<ANY_MEMBERS>> CROSS JOIN visibility_owed o"
    " CROSS JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " JOIN visibility_members m ON m.asset_id = o.asset_id AND m.side = 1"
    " WHERE o.asset_id IN (<<ASSETS>>) AND m.n != 0 AND <<WHICH>>"
).replace("<<ANY_MEMBERS>>", _ANY_MEMBERS)
_MOVED = "SUM(d.n) != 0 OR SUM(d.c) != 0 OR SUM(d.b) != 0 OR SUM(d.cb) != 0"

_COUNTS_MOVED = (
    "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted, concealed,"
    " permitted_bytes, concealed_bytes, permitted_ms, concealed_ms)"
    " SELECT d.user_id, d.kind, d.object_id, SUM(d.n), SUM(d.c), SUM(d.b), SUM(d.cb),"
    " SUM(d.ms), SUM(d.cms) FROM (<<SIDES>>) d WHERE 1 = 1"
    " GROUP BY d.user_id, d.kind, d.object_id"
    " HAVING <<MOVED>> OR SUM(d.ms) != 0 OR SUM(d.cms) != 0"
    " ON CONFLICT (user_id, kind, object_id) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed,"
    " permitted_bytes = permitted_bytes + excluded.permitted_bytes,"
    " concealed_bytes = concealed_bytes + excluded.concealed_bytes,"
    " permitted_ms = permitted_ms + excluded.permitted_ms,"
    " concealed_ms = concealed_ms + excluded.concealed_ms"
)

_STATS_MOVED = (
    "INSERT INTO viewer_stats (user_id, permitted, concealed, permitted_bytes, concealed_bytes)"
    " SELECT d.user_id, SUM(d.n), SUM(d.c), SUM(d.b), SUM(d.cb) FROM (<<SIDES>>) d WHERE 1 = 1"
    " GROUP BY d.user_id HAVING <<MOVED>>"
    " ON CONFLICT (user_id) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed,"
    " permitted_bytes = permitted_bytes + excluded.permitted_bytes,"
    " concealed_bytes = concealed_bytes + excluded.concealed_bytes"
)

_PAIR_SIDES = (
    "SELECT o.user_id, a.kind AS kind_a, a.object_id AS id_a, b.kind AS kind_b,"
    " b.object_id AS id_b, -a.n * b.n AS n, -a.n * b.n * o.concealed AS c"
    " FROM <<ANY_MEMBERS>> CROSS JOIN visibility_owed o"
    " JOIN visibility_members a ON a.asset_id = o.asset_id AND a.side = 0"
    " JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0"
    " WHERE o.asset_id IN (<<ASSETS>>) AND o.concealed IS NOT NULL"
    " AND (a.kind, b.kind) IN (<<PAIRED>>)"
    " UNION ALL"
    " SELECT o.user_id, a.kind, a.object_id, b.kind, b.object_id, a.n * b.n,"
    " a.n * b.n * v.concealed"
    " FROM <<ANY_MEMBERS>> CROSS JOIN visibility_owed o"
    " CROSS JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    " JOIN visibility_members a ON a.asset_id = o.asset_id AND a.side = 1"
    " JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 1"
    " WHERE o.asset_id IN (<<ASSETS>>) AND (a.kind, b.kind) IN (<<PAIRED>>)"
).replace("<<ANY_MEMBERS>>", _ANY_MEMBERS)
_PAIRS_MOVED = (
    "INSERT INTO viewer_pair_counts (user_id, kind_a, id_a, kind_b, id_b, permitted, concealed)"
    " SELECT d.user_id, d.kind_a, d.id_a, d.kind_b, d.id_b, SUM(d.n), SUM(d.c)"
    " FROM (<<PAIR_SIDES>>) d WHERE 1 = 1"
    " GROUP BY d.user_id, d.kind_a, d.id_a, d.kind_b, d.id_b"
    " HAVING SUM(d.n) != 0 OR SUM(d.c) != 0"
    " ON CONFLICT (user_id, kind_a, id_a, kind_b, id_b) DO UPDATE"
    " SET permitted = permitted + excluded.permitted, concealed = concealed + excluded.concealed"
)


def _read_members(
    kinds: Sequence[Counted], side: int, assets: str, own: frozenset[str], *, file: bool = True
) -> str:

    def read(ident: str, kind: str) -> str:
        marked = vt._filled(_MARKED, ID=ident, KIND=kind if kind in own else "")
        return "NOT " + marked if side == 0 else marked

    arms = [vt._filled(_FILE_ARM, READ=read("a.id", ""))] if file else []
    for one in kinds:
        n = "1" if one.distinct else "COUNT(*)"
        sized = " CROSS JOIN assets a ON a.id = m.asset_id" if one.sized else ""
        arms.append(
            vt._filled(
                _ARM,
                KIND=one.kind,
                COLUMN=one.column,
                SOURCE=one.source,
                N=n,
                BYTES=f"COALESCE(MAX(a.size_bytes), 0) * {n}" if one.sized else "0",
                MS=f"COALESCE(MAX(a.duration_ms), 0) * {n}" if one.sized else "0",
                SIZED=sized,
                READ=read("m.asset_id", one.kind),
            )
        )
    names = ([""] if file else []) + [one.kind for one in kinds if one.kind in own]
    if side == 0 and names:
        marks = ", ".join(f"('#{name}')" for name in names)
        arms.append(vt._filled(_MARK_ARM, MARKS=marks))
    return vt._filled(_READ_MEMBERS, SIDE=str(side), ARMS=" UNION ALL ".join(arms)).replace(
        ASSETS, assets
    )


def fold(
    kinds: Sequence[Counted],
    pairs: Sequence[tuple[Counted, Counted]],
    assets: str,
    *,
    staying: bool = True,
    paged: bool = False,
) -> list[str]:

    paired = ", ".join(f"('{a.kind}', '{b.kind}')" for a, b in pairs)
    things, files = "m.kind != ''", "m.kind = ''"
    own = _own(kinds, pairs)
    head, _apart = split_kinds(kinds)
    made = [
        visibility_owing.gives_back(ASSETS),
        _FILL_MOVED,
        RUN.replace("<<STEP>>", FOLD_READ),
        *(
            [
                _LIST_READ,
                *_each_part(FOLD_BEFORE),
                _read_members(head, 1, _READ_LISTED, own),
                CLEAR_READ,
            ]
            if staying
            else []
        ),
        vt._filled(_COUNTS_MOVED, SIDES=vt._filled(_SIDES, WHICH=things), MOVED=_MOVED),
        vt._filled(_PAIRS_MOVED, PAIR_SIDES=vt._filled(_PAIR_SIDES, PAIRED=paired)),
        vt._filled(_STATS_MOVED, SIDES=vt._filled(_SIDES, WHICH=files), MOVED=_MOVED),
        _MOVED_READ_GO,
        RUN.replace("<<STEP>>", FOLD_ANSWERS),
        *visibility_newest.FOLDED,
        _MEMBERS_PAID,
        _PAID,
        visibility_owing.PAID,
    ]
    return [one.replace(ASSETS, assets) for one in made]


_MOVED_BY = {
    "viewer_entity_counts": _KIND_MOVED,
    "viewer_pair_counts": _PAIR_MOVED,
    "viewer_stats": _FILE_MOVED,
}


def _answers_moved(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]], *, file: bool = True
) -> list[str]:
    return [
        _MOVED_BY[table].replace("<<SUMMED>>", summed)
        for table, summed in visibility_sums.answers_summed(kinds, pairs, _ANSWER_MOVED, file=file)
    ]


def split_kinds(kinds: Sequence[Counted]) -> tuple[list[Counted], dict[str, list[Counted]]]:
    from sift.kernel.access.visibility_by_link import KINDS as BY_LINK
    from sift.kernel.access.visibility_by_media import BY_COLUMN_KINDS
    from sift.kernel.access.visibility_by_thing import KINDS as BY_THING

    things = {*BY_THING, *BY_COLUMN_KINDS} - BY_LINK
    return [one for one in kinds if one.kind not in things | BY_LINK], {
        THINGS: [one for one in kinds if one.kind in things],
        LINKS: [one for one in kinds if one.kind in BY_LINK],
    }


def _each_part(step: str) -> list[str]:
    return [RUN.replace("<<STEP>>", step + part) for part in PARTS]


def kinds_over(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]
) -> dict[str, list[Counted]]:

    tables = {on.table for one in kinds for on in one.watched()}
    alone = sorted(tables - decided_by() - {"assets"} | tables & vt.PLAIN_MEMBERSHIPS.keys())
    made: dict[str, list[Counted]] = {}
    for table in alone:
        over = {one.kind for one in kinds if re.search(rf"\b{table}\b", one.source)}
        while (
            grown := {
                side
                for a, b in pairs
                if a.kind in over or b.kind in over
                for side in (a.kind, b.kind)
            }
            - over
        ):
            over |= grown
        made[table] = [one for one in kinds if one.kind in over]
    return made


def _own(kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]) -> frozenset[str]:
    return frozenset(one.kind for over in kinds_over(kinds, pairs).values() for one in over)


def moving_steps(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]
) -> list[tuple[str, list[str]]]:
    from sift.kernel.access import visibility as v

    own = _own(kinds, pairs)
    head, apart = split_kinds(kinds)
    touch = [
        _STALE_MEMBERS,
        *_WAS_STAGED,
        *_each_part(TOUCH),
        _read_members(head, 0, _STAGED_THERE, own),
        _DUE_NOW_BACK,
        _DUE_NOW,
        _RECORD,
    ]
    rows = [
        vt._CLEAR_PLACES,
        v._FILL_STAGED_PLACES,
        vt._DELETE_STAGED,
        v._INSERT_STAGED,
        vt._CLEAR_PLACES,
        vt._CLEAR_PENDING,
    ]
    going = [
        vt._DELETE_STAGED,
        *fold(kinds, pairs, _STAGED_FILES, staying=False),
        vt._CLEAR_PENDING,
    ]
    alone = [
        (
            TOUCH + "_" + table,
            [
                _STALE_MEMBERS,
                *(_WAS_STAGED if visibility_moving.moved_by(over) else ()),
                _read_members(over, 0, _STAGED_THERE, own, file=False),
                _DUE_NOW_BACK,
                _DUE_NOW,
                _RECORD,
            ],
        )
        for table, over in sorted(kinds_over(kinds, pairs).items())
    ]
    answers = [_STALE_MEMBERS, _DUE_NOW_BACK, _DUE_NOW, _RECORD]
    owe = [visibility_owing.takes_in("SELECT asset_id FROM visibility_pending"), _OWE]
    return [
        (TOUCH, touch),
        (ANSWERS, answers),
        *alone,
        (ROWS, rows),
        (OWE, owe),
        (visibility_owing.CATCH_UP, list(visibility_owing.CATCH_UP_BODY)),
        (visibility_owing.TOTAL, list(visibility_owing.TOTAL_BODY)),
        *(
            (TOUCH + part, [_read_members(kept, 0, _STAGED_THERE, own, file=False)])
            for part, kept in apart.items()
        ),
        *_fold_steps(kinds, pairs),
        (GOING, going),
        *_was_steps(kinds, pairs),
        *visibility_moving.steps(),
    ]


def _fold_steps(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]
) -> list[tuple[str, list[str]]]:
    own = _own(kinds, pairs)
    head, apart = split_kinds(kinds)
    parts = [
        step
        for part, kept in apart.items()
        for step in (
            (FOLD_READ + part, [_read_members(kept, 0, _MOVED_READ, own, file=False)]),
            (FOLD_BEFORE + part, [_read_members(kept, 1, _READ_LISTED, own, file=False)]),
        )
    ]
    answers = [
        (
            f"{FOLD_ANSWERS}_{at // ANSWERS_A_STEP + 1}",
            _answers_moved(kinds[at : at + ANSWERS_A_STEP], (), file=False),
        )
        for at in range(0, len(kinds), ANSWERS_A_STEP)
    ]
    return [
        (FOLD_READ, [*_each_part(FOLD_READ), _read_members(head, 0, _MOVED_READ, own)]),
        (
            FOLD_ANSWERS,
            [
                *(RUN.replace("<<STEP>>", step) for step, _moved in answers),
                *_answers_moved((), pairs),
                CLEAR_MOVED,
            ],
        ),
        *answers,
        *parts,
        (FOLD, [*_WAS_TOUCHED, *fold(kinds, pairs, _TOUCHED)]),
        (FOLD_PAGE, [*_WAS_TOUCHED, *fold(kinds, pairs, _TOUCHED, paged=True)]),
    ]


_WAS_STAGED = (visibility_moving.LIST_STAGED, visibility_moving.RUN_WAS)
_WAS_TOUCHED = (visibility_moving.LIST_TOUCHED, visibility_moving.RUN_WAS)


def _was_steps(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]
) -> list[tuple[str, list[str]]]:
    own = _own(kinds, pairs)
    head, apart = split_kinds(kinds)
    listed, was = visibility_moving.LISTED, visibility_moving.WAS
    read = [
        *_each_part(was),
        _read_members(visibility_moving.as_listed(head), 0, listed, own),
    ]
    return [
        (was, visibility_moving.was_body(read)),
        *(
            (
                was + part,
                [_read_members(visibility_moving.as_listed(kept), 0, listed, own, file=False)],
            )
            for part, kept in apart.items()
        ),
    ]


if tuple(RUN.replace("<<STEP>>", s) for s in (SETTLE, ANSWERS, OWE, SETTLED)) != _PAGE_CALLS:
    raise RuntimeError("a filed page calls the steps by their names")  # pragma: no cover


async def leave_what_is_deferred(connection: Connection) -> None:
    if not await connection.execute_fetchall(_HOLDS_FILING):
        return
    await connection.execute(NO_DEFER)
    await take_the_rest(connection)
    if await connection.execute_fetchall(NEXT_FILING):
        log.info("visibility.deferred_paged")


_HOLDS_FILING = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'visibility_filing'"


OWED_FOLD_PAGE = 500


async def decide_once(connection: Connection) -> bool:
    if not await tables_held.holds(connection, "visibility_undecided"):
        return False
    beside = await visibility_beside.keep_filings_whole(connection)
    if not await connection.execute_fetchall(ANY_UNDECIDED):
        return False
    await connection.execute(RUN_DECIDE)
    if beside:
        await visibility_beside.decided(connection)
    return True


async def move_counts_once(connection: Connection) -> None:
    view_moved(await _settled(connection))
    await visibility_arrivals.settled(connection)


async def _settled(connection: Connection) -> frozenset[str]:
    if not await tables_held.holds(connection, "visibility_owed"):
        return frozenset()
    await decide_once(connection)
    if not await connection.execute_fetchall(ANY_TOUCHED):
        return frozenset()
    moved = (await shown_to.moved_so_far(connection)).users
    many = await connection.execute_fetchall(_MANY_TOUCHED, {"most": LEFT_FROM})
    if many and await tables_held.holds(connection, "visibility_owing"):
        await _owe_touched(connection)
        if not await connection.execute_fetchall(ANY_TOUCHED):
            return moved
    await visibility_sums.folding(connection)
    await connection.execute(RUN_FOLD)
    return moved


async def _owe_touched(connection: Connection) -> None:
    # nosemgrep: sift-no-string-built-sql
    await connection.execute(_NAME_WHO_LOST_MANY, {"many": LEFT_FROM})
    await connection.execute(visibility_owing.RUN_CATCH_UP)
    await connection.execute(visibility_owing.TAKES_IN_TOUCHED)
    # nosemgrep: sift-no-string-built-sql
    await connection.execute(_OWE_TOUCHED, {"first": FIRST_COUNTED})
    await connection.execute(visibility_owing.GIVES_BACK_TOUCHED)


async def owe_large_shares(connection: Connection) -> None:
    from sift.kernel.access import visibility as v

    for table in TABLES:
        await connection.execute(table)
    await v._drop_triggers(connection)
    await connection.execute(_DROP_ONE_VIEW)
    await v._create_triggers(connection)
    log.info("visibility.counts_moved_per_write")


async def fold_owed(connection: Connection, limit: int) -> Audience:
    await connection.execute(DUE_PAGE, (limit,))
    await connection.execute(DUE_PAGE_BACK)
    moved = Audience.of(await connection.execute_fetchall(DUE_USERS))
    while not moved and await visibility_moving.page(connection, limit):
        moved = Audience.of(await connection.execute_fetchall(DUE_USERS))
    if moved:
        await visibility_sums.folding(connection)
        await connection.execute(RUN_FOLD_PAGE)
    return moved


async def later_steps(connection: Connection, on_disk: int) -> None:
    from sift.kernel.access import visibility_walls

    if on_disk < 17:
        await visibility_walls.total_the_walls(connection)
    await connection.execute(DROP_MOVED)
    await owe_large_shares(connection)


async def fold_what_is_owed(connection: Connection) -> None:
    await leave_what_is_deferred(connection)
    # nosemgrep: sift-no-string-built-sql
    if await connection.execute_fetchall(ANY_OWED):
        log.info("visibility.owed_paged")


async def start_empty(connection: Connection) -> None:
    for table in (
        CREATE,
        *TABLES,
        visibility_owing.CREATE,
        visibility_hiding.CREATE,
        CREATE_UNDECIDED,
        CREATE_READ,
        *visibility_moving.TABLES,
        *visibility_sums.TABLES,
    ):
        await connection.execute(table)
    cleared = (
        CLEAR_OWED,
        visibility_owing.CLEAR,
        visibility_hiding.CLEAR,
        CLEAR_MEMBERS,
        CLEAR_MOVED,
        CLEAR_FILING,
        CLEAR_UNDECIDED,
        CLEAR_READ,
        *visibility_moving.CLEARED,
        *visibility_sums.CLEARED,
    )
    for statement in cleared:
        await connection.execute(statement)


async def create_step_views(
    connection: Connection, triggers: Sequence[tuple[str, str, str]]
) -> None:

    moved = frozenset(visibility_moving.MOVED.values())
    for _name, table, _ddl in triggers:
        if table.startswith(RECOMPUTE):
            step = table.removeprefix(RECOMPUTE)
            create = visibility_moving.CREATE_STEP if step in moved else _CREATE_STEP
            if step.startswith(visibility_hiding.STEP):
                create = visibility_hiding.CREATE_STEP
            create = visibility_owing.CREATE_STEPS.get(step, create)
            kind = step.removeprefix(visibility_hiding.STEP)
            await connection.execute(vt._filled(create, STEP=step, KIND=kind))


@functools.cache
def decided_by() -> frozenset[str]:
    return frozenset(
        re.findall(
            r"\b(?:FROM|JOIN)\s+([a-z_]+)\b",
            visibility_verdict._VERDICT_ROWS + visibility_verdict._PLACE_ROWS,
        )
    )


def owing(
    halves: _Recompute,
    pairs: str,
    *,
    row: str = "",
    widening: str | None = None,
    narrowing: str | None = None,
    withdrawn: str | None = None,
) -> list[str]:
    made = halves.whole(pairs)
    if halves.version_13 or (widening is None and narrowing is None):
        return made
    either = " OR ".join(f"({one})" for one in (widening, narrowing) if one is not None)
    deferred = (
        _DEFERRED.replace("<<WIDENING>>", f"({either})")
        .replace("<<PAIRS>>", pairs)
        .replace("<<N>>", str(DEFER_FROM))
    )
    obj = "COALESCE(" + row + ".object_id, '')"
    made[1] = made[1] + _NOT_FILED_LATER.replace("<<OBJECT>>", obj).replace("<<ROW>>", row)
    later = (
        _FILED_LATER.replace("<<DEFERRED>>", deferred)
        .replace("<<NARROWING>>", "0" if narrowing is None else narrowing)
        .replace("<<OBJECT>>", obj)
        .replace("<<ROW>>", row)
    )
    if narrowing is None:
        return [later, *made]
    taken = (
        vt._CLEAR_PENDING,
        _WITHDRAWN_STAGE.replace("<<PAIRS>>", withdrawn or pairs),
        _WITHDRAWN,
    )
    return [
        later,
        *(
            one.replace("<<NARROWING>>", narrowing)
            .replace("<<OBJECT>>", obj)
            .replace("<<ROW>>", row)
            for one in taken
        ),
        *made,
    ]


def going(halves: _Recompute, pairs: str) -> list[str]:
    before = halves.split(pairs)[0]
    if halves.version_13:
        return before
    return [*before, RUN.replace("<<STEP>>", GOING)]


def moving(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple((step, tuple(body)) for step, body in moving_steps(kinds, pairs))


ANY_TO_MOVE = (
    "SELECT 1 WHERE EXISTS ("
    + visibility_beside.ANY_TO_DECIDE
    + ") OR EXISTS ("
    + ANY_TOUCHED
    + ")"
    " OR EXISTS (" + visibility_arrivals.ANY_WAITING + ")"
)

before_commit(move_counts_once, waits=ANY_TO_MOVE, nothing_waited=lambda: view_moved(frozenset()))
