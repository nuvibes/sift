# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import re
from collections.abc import Sequence
from dataclasses import dataclass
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
    visibility_sources,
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
RECORD = "record"

# quirk: SQLite from 3.54 refuses a CTE in a program that already holds 1,000 cursors
FOLD_ANSWERS = "fold_answers"
ANSWERS_A_STEP = 30

READ = "read"
CREATE_READ_STEP = (
    "CREATE VIEW IF NOT EXISTS visibility_step_<<STEP>> (side) AS SELECT NULL WHERE 0"
)

OWED_FROM = 1_000
LEFT_FROM = 250
FIRST_COUNTED = 50

ASSETS = "<<ASSETS>>"

_TOUCHED = "SELECT asset_id FROM visibility_owed WHERE owed = 0"
_STAGED_FILES = "SELECT asset_id FROM visibility_pending"

_STAGED_THERE = (
    "SELECT DISTINCT s.asset_id FROM visibility_pending s JOIN assets a ON a.id = s.asset_id"
)
_BEFORE, _NOW = 0, 1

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
_MOVED_READ = "SELECT DISTINCT asset_id FROM visibility_moved WHERE read = 1"
_MOVED_READ_GO = "DELETE FROM visibility_moved WHERE read = 1"

CREATE_READ = (
    "CREATE TABLE IF NOT EXISTS visibility_read (asset_id TEXT NOT NULL PRIMARY KEY) WITHOUT ROWID"
)
CLEAR_READ = "DELETE FROM visibility_read"
_READ_BEFORE = (
    "SELECT DISTINCT asset_id FROM visibility_members WHERE side = 0 AND asset_id IN (<<ASSETS>>)"
)
_LIST = "INSERT INTO visibility_read (asset_id) "
_READ_LISTED = (
    "INSERT INTO visibility_step_<<STEP>> (side) SELECT <<SIDE>>"
    " WHERE EXISTS (SELECT 1 FROM visibility_read)"
)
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

_MARK = (
    "EXISTS (SELECT 1 FROM visibility_members r"
    " WHERE r.asset_id = <<ID>> AND r.side = 0 AND r.kind = <<KIND>>)"
)
_ARM = (
    "SELECT <<DISTINCT>>m.asset_id, NEW.side, '<<KIND>>', m.<<COLUMN>>, <<N>>, <<BYTES>>, <<MS>>"
    " FROM visibility_read f CROSS JOIN <<SOURCE>> m ON m.asset_id = f.asset_id<<SIZED>>"
    " WHERE (<<MARK>>) = NEW.side<<GROUPED>>"
)
_FILE_ARM = (
    "SELECT a.id, NEW.side, '', '', 1, COALESCE(a.size_bytes, 0), COALESCE(a.duration_ms, 0)"
    " FROM visibility_read f CROSS JOIN assets a ON a.id = f.asset_id WHERE (<<MARK>>) = NEW.side"
)
_MARK_ARM = (
    "SELECT f.asset_id, 0, k.column1, '', 0, 0, 0"
    " FROM visibility_read f CROSS JOIN (VALUES <<MARKS>>) k WHERE NEW.side = 0 AND NOT <<MARK>>"
)
_READ_MEMBERS = (
    "INSERT INTO visibility_members (asset_id, side, kind, object_id, n, bytes, ms) <<ARMS>>"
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


def _marked(ident: str, kind: str) -> str:
    return vt._filled(_MARK, ID=ident, KIND=kind)


def _read_members(kinds: Sequence[Counted], own: frozenset[str], *, file: bool = False) -> str:
    arms = [vt._filled(_FILE_ARM, MARK=_marked("f.asset_id", "'#'"))] if file else []
    for one in map(visibility_sources.named, kinds):
        n = "1" if one.distinct else "COUNT(*)"
        once = one.distinct and not one.sized
        arms.append(
            vt._filled(
                _ARM,
                DISTINCT="DISTINCT " if once else "",
                KIND=one.kind,
                COLUMN=one.column,
                SOURCE=one.source,
                N=n,
                BYTES=f"COALESCE(MAX(a.size_bytes), 0) * {n}" if one.sized else "0",
                MS=f"COALESCE(MAX(a.duration_ms), 0) * {n}" if one.sized else "0",
                SIZED=" CROSS JOIN assets a ON a.id = m.asset_id" if one.sized else "",
                MARK=_marked("m.asset_id", f"'#{one.kind if one.kind in own else ''}'"),
                GROUPED="" if once else f" GROUP BY m.asset_id, m.{one.column}",
            )
        )
    names = [""] if file else [one.kind for one in kinds if one.kind in own]
    if names:
        marks = ", ".join(f"('#{name}')" for name in names)
        arms.append(vt._filled(_MARK_ARM, MARKS=marks, MARK=_marked("f.asset_id", "k.column1")))
    return vt._filled(_READ_MEMBERS, ARMS=" UNION ALL ".join(arms))


@dataclass(frozen=True)
class _Group:
    name: str
    tables: frozenset[str]
    kinds: tuple[Counted, ...]
    moved: bool

    @property
    def with_the_file(self) -> bool:
        return not self.tables and not self.moved


def _groups(kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]) -> list[_Group]:
    over = {table: {one.kind for one in some} for table, some in kinds_over(kinds, pairs).items()}
    found: dict[tuple[bool, bool, frozenset[str]], list[Counted]] = {}
    for one in kinds:
        tables = frozenset(table for table, named in over.items() if one.kind in named)
        moved = visibility_moving.moved_by([one])
        found.setdefault((not tables, not moved, tables), []).append(one)
    in_order = sorted(found, key=lambda key: (key[0], key[1], sorted(key[2])))
    return [
        _Group(f"{READ}_{at}", key[2], tuple(found[key]), not key[1])
        for at, key in enumerate(in_order, 1)
    ]


def _listed(files: str, side: int, steps: Sequence[str] = (READ,)) -> list[str]:
    read = [vt._filled(_READ_LISTED, STEP=step, SIDE=str(side)) for step in steps]
    return [_LIST + files, *read, CLEAR_READ]


def fold(
    pairs: Sequence[tuple[Counted, Counted]], assets: str, *, staying: bool = True
) -> list[str]:
    paired = ", ".join(f"('{a.kind}', '{b.kind}')" for a, b in pairs)
    things, files = "m.kind != ''", "m.kind = ''"
    made = [
        visibility_owing.gives_back(ASSETS),
        _FILL_MOVED,
        *_listed(_MOVED_READ, _BEFORE),
        *(_listed(_READ_BEFORE, _NOW) if staying else []),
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


def _answers_moved(summed: Sequence[tuple[str, str]]) -> list[str]:
    by_table: dict[str, list[str]] = {}
    for table, one in summed:
        by_table.setdefault(table, []).append(one)
    return [
        _MOVED_BY[table].replace("<<SUMMED>>", " UNION ALL".join(some))
        for table, some in by_table.items()
    ]


def split_kinds(kinds: Sequence[Counted]) -> tuple[list[Counted], ...]:
    from sift.kernel.access.visibility_by_link import KINDS as BY_LINK
    from sift.kernel.access.visibility_by_media import BY_COLUMN_KINDS
    from sift.kernel.access.visibility_by_thing import KINDS as BY_THING

    things = {*BY_THING, *BY_COLUMN_KINDS} - BY_LINK
    return (
        [one for one in kinds if one.kind not in things | BY_LINK],
        [one for one in kinds if one.kind in things],
        [one for one in kinds if one.kind in BY_LINK],
    )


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

    groups = _groups(kinds, pairs)
    record = [_DUE_NOW_BACK, _DUE_NOW, _RECORD]
    run_record = RUN.replace("<<STEP>>", RECORD)
    touch = [_STALE_MEMBERS, *_WAS_STAGED, *_listed(_STAGED_THERE, _BEFORE), run_record]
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
        *fold(pairs, _STAGED_FILES, staying=False),
        vt._CLEAR_PENDING,
    ]
    alone = []
    for table, over in sorted(kinds_over(kinds, pairs).items()):
        reads = [one.name for one in groups if table in one.tables]
        was = _WAS_STAGED if visibility_moving.moved_by(over) else ()
        body = [_STALE_MEMBERS, *was, *_listed(_STAGED_THERE, _BEFORE, reads), run_record]
        alone.append((TOUCH + "_" + table, body))
    answers = [_STALE_MEMBERS, *record]
    owe = [visibility_owing.takes_in("SELECT asset_id FROM visibility_pending"), _OWE]
    return [
        (TOUCH, touch),
        (RECORD, record),
        (ANSWERS, answers),
        *alone,
        (ROWS, rows),
        (OWE, owe),
        (visibility_owing.CATCH_UP, list(visibility_owing.CATCH_UP_BODY)),
        (visibility_owing.TOTAL, list(visibility_owing.TOTAL_BODY)),
        *_read_steps(groups, _own(kinds, pairs)),
        *_fold_steps(kinds, pairs),
        (GOING, going),
        *visibility_moving.steps(),
    ]


def _fold_steps(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]]
) -> list[tuple[str, list[str]]]:
    def moved(some: Sequence[Counted], of: Sequence[tuple[Counted, Counted]] = ()) -> list[str]:
        named = visibility_sources.all_named(some)
        return _answers_moved(
            visibility_sums.answers_summed(named, of, _ANSWER_MOVED, file=bool(of))
        )

    by_size = sorted(kinds, key=lambda one: not one.sized)
    answers = [
        (f"{FOLD_ANSWERS}_{at // ANSWERS_A_STEP + 1}", moved(by_size[at : at + ANSWERS_A_STEP]))
        for at in range(0, len(by_size), ANSWERS_A_STEP)
    ]
    whole = [*(RUN.replace("<<STEP>>", step) for step, _moved in answers), *moved((), pairs)]
    return [
        (FOLD_ANSWERS, [*whole, CLEAR_MOVED]),
        *answers,
        (FOLD, [*_WAS_TOUCHED, *fold(pairs, _TOUCHED)]),
        (FOLD_PAGE, [RUN_FOLD]),
    ]


_WAS_STAGED = (visibility_moving.LIST_STAGED, visibility_moving.RUN_WAS)
_WAS_TOUCHED = (visibility_moving.LIST_TOUCHED, visibility_moving.RUN_WAS)
_RUN_READ = "INSERT INTO visibility_step_<<STEP>> (side) VALUES (<<SIDE>>)"


def _read_steps(groups: Sequence[_Group], own: frozenset[str]) -> list[tuple[str, list[str]]]:
    def run(step: str, side: str) -> str:
        return vt._filled(_RUN_READ, STEP=step, SIDE=side)

    def was(group: _Group) -> str:
        return visibility_moving.WAS + group.name.removeprefix(READ)

    listed = visibility_moving.as_listed
    then = [run(was(one) if one.moved else one.name, str(_BEFORE)) for one in groups]
    return [
        (READ, [run(one.name, "NEW.side") for one in groups]),
        *((one.name, [_read_members(one.kinds, own, file=one.with_the_file)]) for one in groups),
        (
            visibility_moving.WAS,
            visibility_moving.was_body([_LIST + visibility_moving.LISTED, *then, CLEAR_READ]),
        ),
        *((was(one), [_read_members(listed(one.kinds), own)]) for one in groups if one.moved),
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
            if step == READ or step.startswith((READ + "_", visibility_moving.WAS + "_")):
                create = CREATE_READ_STEP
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
