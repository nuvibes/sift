# SPDX-License-Identifier: AGPL-3.0-or-later
"""How far the kept counts are from the rows for a reader who lost many files at once.

A large loss moves the rows in its own write and leaves the counts to the pages after it
(`visibility_settled`), its reader named in `visibility_owing`. These views are what the pages
still owe that reader, by thing and by pair: `kept_counts` adds them to every read, so
no count is above its rows and none starts again from nothing. They read as the fold does: a file
whose members were read before they changed, or that waits on a move, gives back what the counts
hold for it. The files already added up (`visibility_sums`) are one row a thing.

A view may give a thing several rows, for the read to add up under its own reader and kind: the
engine takes neither into a sum over another query, so a view summed here would be read whole for
everybody. Each is as few SELECTs as it can be: the engine takes about a thousand in one statement, views
and all, and a page of History reads fifty counts."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sift.kernel.access import visibility_moving, visibility_sums
from sift.kernel.access import visibility_tables as vt

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted
    from sift.kernel.db import Connection

#: What every view here is named from: the views are dropped by it.
PREFIX = "visibility_due_"
LIBRARY = PREFIX + "library"
#: Of every pair, and of the pairs one kind is a side of, by that kind.
PAIRS = PREFIX + "of_pairs"
PAIRS_WITH = PREFIX + "pairs_with_"
ANY_KIND = PREFIX + "of_any"
#: Of the things with a page, for a statement naming the kind by a row it reads; and of all of them
#: but the folders, for one that goes over every thing in Hidden.
THINGS = PREFIX + "of_things"
NAMED = PREFIX + "of_named"

#: The kinds a statement names by a value it binds or a row it reads (`kept_counts`): each thing
#: with a page, a file's kind, and whether it carries one of anything.
WITH_A_PAGE = frozenset(
    {"tag", "person", "collection", "photo_set", "song", "username", "site", "folder"}
)
PRESENCE = "has_"


def by_value(kind: str) -> bool:
    """Whether a statement may name this kind by a value."""
    return kind in WITH_A_PAGE or kind == "media" or kind.startswith(PRESENCE)


#: The files owed to each owing reader (`o`); or, for a reader the write left fewer files than it
#: owes (`visibility_owing.theirs`), every file still theirs (`o`). One read of what is owed,
#: theirs or nearly all of it: the + keeps the engine from sorting it into an index first.
OWED = (
    "visibility_owing g CROSS JOIN visibility_owed o ON +o.user_id = g.user_id AND +o.owed = 1"
    " AND g.theirs = 0"
)
THEIRS = "visibility_owing g CROSS JOIN viewer_assets o ON o.user_id = g.user_id AND g.theirs = 1"
#: The counts they have, which the files still theirs are read in place of.
KEPT_OF_THEIRS = (
    "visibility_owing g CROSS JOIN viewer_entity_counts c ON c.user_id = g.user_id AND g.theirs = 1"
)
#: The files owed already added up by thing (`visibility_sums`), for a reader read from what is owed.
SUMMED = "visibility_owing g CROSS JOIN {table} s ON s.user_id = g.user_id AND g.theirs = 0"
# Beside each file owed: the answer the counts hold and the one now (`v`), and whether a touch read
# its members before they changed (`r`).
_FILES = OWED + (" LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id")
_SIZED_FILES = _FILES + " LEFT JOIN assets a ON a.id = o.asset_id"
_MARKED = (
    " LEFT JOIN visibility_members r ON r.asset_id = o.asset_id AND r.side = 0"
    " AND r.object_id = '' AND r.kind = <<MARK>>"
)
_WAITS = " LEFT JOIN visibility_move_files w ON w.asset_id = o.asset_id"
_IS_READ = "r.asset_id IS NOT NULL"
_IS_APART = "(r.asset_id IS NOT NULL OR w.asset_id IS NOT NULL)"

# How far one file moves the counts: a file read before gives only what it has now, and `b`, its
# members as they were read, what the counts hold.
_CHANGED = "(v.concealed IS NOT o.concealed OR <<APART>>)"
_N = "((v.asset_id IS NOT NULL) - (o.concealed IS NOT NULL AND NOT <<APART>>))"
_C = "(COALESCE(v.concealed, 0) - (NOT <<APART>>) * COALESCE(o.concealed, 0))"
_SIZE = "COALESCE(a.size_bytes, 0)"
_TIME = "COALESCE(a.duration_ms, 0)"
_BEFORE = "b.asset_id IS NOT NULL AND o.concealed IS NOT NULL"
_MEASURES = (
    "SUM(<<N>>) AS permitted, SUM(<<C>>) AS concealed, SUM(<<B>>) AS permitted_bytes,"
    " SUM(<<CB>>) AS concealed_bytes, SUM(<<T>>) AS permitted_ms, SUM(<<CT>>) AS concealed_ms"
)
_NAMES = ("N", "C", "B", "CB", "T", "CT")


def _moves(apart: str, was: str, *, sized: bool, then: str | None = None) -> dict[str, str]:
    """What one row moves of each number: as the file is, but as it was read where `was` holds, and
    as it was before a move where `then` does."""
    n, c = vt._filled(_N, APART=apart), vt._filled(_C, APART=apart)
    now = (n, c, *((f"{n} * {_SIZE}", f"{c} * {_SIZE}", f"{n} * {_TIME}", f"{c} * {_TIME}")))
    read = [f"-b.{one}{two}" for one in ("n", "bytes", "ms") for two in ("", " * o.concealed")]
    less = [f"-{one}{two}" for one in ("1", _SIZE, _TIME) for two in ("", " * o.concealed")]
    made = {}
    for at, name in enumerate(_NAMES):
        if at > 1 and not sized:
            made[name] = "0"
            continue
        moved = "" if then is None else f" WHEN {then} THEN {less[at]}"
        made[name] = f"CASE WHEN {was} THEN {read[at]}{moved} ELSE {now[at]} END"
    return made


def _quoted(kinds: Sequence[str]) -> str:
    return ", ".join(f"'{kind}'" for kind in kinds)


def _mark(one: Counted, own: frozenset[str]) -> str:
    return f"'#{one.kind if one.kind in own else ''}'"


# --- the files still theirs ------------------------------------------------------------------------

# What the counts are from the files a reader still has: each file once under each thing it is in,
# less the counts as they are kept.
_STILL = (
    " UNION ALL SELECT user_id, '<<KIND>>', object_id, 1, concealed, <<B>>, <<B>> * concealed,"
    " <<T>>, <<T>> * concealed FROM (SELECT <<DISTINCT>>g.user_id AS user_id, o.asset_id AS file,"
    " o.concealed AS concealed, m.<<COLUMN>> AS object_id<<SIZES>> FROM <<THEIRS>>"
    " CROSS JOIN <<SOURCE>> m ON m.asset_id = o.asset_id<<SIZED>>)"
)
_LESS_KEPT = (
    " UNION ALL SELECT g.user_id, c.kind, c.object_id, -c.permitted, -c.concealed,"  # noqa: S608
    " -c.permitted_bytes, -c.concealed_bytes, -c.permitted_ms, -c.concealed_ms"
    f" FROM {KEPT_OF_THEIRS} AND c.kind = '<<KIND>>'"
)


def _still(one: Counted) -> str:
    """Of one kind, for a reader read from the files still theirs."""
    return vt._filled(
        _STILL + _LESS_KEPT,
        KIND=one.kind,
        COLUMN=one.column,
        SOURCE=one.source,
        DISTINCT="DISTINCT " if one.distinct else "",
        THEIRS=THEIRS,
        SIZES=f", {_SIZE} AS size, {_TIME} AS ran" if one.sized else "",
        SIZED=" CROSS JOIN assets a ON a.id = o.asset_id" if one.sized else "",
        B="size" if one.sized else "0",
        T="ran" if one.sized else "0",
    )


# --- one kind -------------------------------------------------------------------------------------

# Of a kind kept in a table of its own: `t` 0 the members there, 1 those read before they changed.
_ONE = (
    "SELECT g.user_id AS user_id, '<<KIND>>' AS kind, COALESCE(m.<<COLUMN>>, b.object_id)"  # noqa: S608
    " AS object_id, " + _MEASURES + " FROM <<FILES>><<MARKED>> CROSS JOIN json_each('[0,1]') t"
    " LEFT JOIN <<TABLE>> m ON t.value = 0 AND m.asset_id = o.asset_id"
    " LEFT JOIN visibility_members b ON t.value = 1 AND b.asset_id = o.asset_id AND b.side = 0"
    " AND b.kind = '<<KIND>>' AND b.n != 0"
    " WHERE CASE t.value WHEN 0 THEN m.asset_id IS NOT NULL AND <<CHANGED>> ELSE <<BEFORE>> END"
    " GROUP BY 1, 3"
)
# A Site's files: `t` 2 is as they were when each began to wait. The Sites are walked up once, as
# they are (`at` 0) and as they were before each move a file waits since.
_SITES = (
    "SELECT user_id, 'site' AS kind, object_id, n AS permitted, c AS concealed,"
    " b AS permitted_bytes, cb AS concealed_bytes, t AS permitted_ms, ct AS concealed_ms FROM ("
    "WITH RECURSIVE up(at, site_id, ancestor_id) AS (SELECT s.at, p.id, p.id"
    " FROM (SELECT 0 AS at UNION ALL <<SINCE_ANY>>) s CROSS JOIN sites p"
    " UNION SELECT up.at, up.site_id, CASE WHEN ms.kind IS NULL THEN p.parent_id ELSE ms.was END"
    " FROM up JOIN sites p ON p.id = up.ancestor_id LEFT JOIN visibility_move ms"
    " ON ms.kind = 'site' AND ms.object_id = p.id AND ms.after < up.at AND ms.seq >= up.at"
    " WHERE CASE WHEN ms.kind IS NULL THEN p.parent_id ELSE ms.was END IS NOT NULL)"
    " SELECT DISTINCT g.user_id AS user_id, o.asset_id AS asset_id,"
    " COALESCE(up.ancestor_id, b.object_id) AS object_id, <<N>> AS n, <<C>> AS c, <<B>> AS b,"
    " <<CB>> AS cb, <<T>> AS t, <<CT>> AS ct"
    " FROM <<FILES>><<MARKED>><<WAITS>> CROSS JOIN json_each('[0,1,2]') t"
    " LEFT JOIN asset_usernames aa ON t.value != 1 AND aa.asset_id = o.asset_id"
    " LEFT JOIN usernames ac ON ac.id = aa.username_id"
    " LEFT JOIN visibility_move mu ON t.value = 2 AND mu.kind = 'username' AND mu.object_id = ac.id"
    " AND mu.after < w.since AND mu.seq >= w.since"
    " LEFT JOIN up ON up.at = CASE t.value WHEN 2 THEN w.since ELSE 0 END"
    " AND up.site_id = CASE WHEN mu.kind IS NULL THEN ac.site_id ELSE mu.was END"
    " LEFT JOIN visibility_members b ON t.value = 1 AND b.asset_id = o.asset_id AND b.side = 0"
    " AND b.kind = 'site' AND b.n != 0"
    " WHERE CASE t.value WHEN 0 THEN up.site_id IS NOT NULL AND <<CHANGED>> WHEN 1 THEN <<BEFORE>>"
    " ELSE up.site_id IS NOT NULL AND w.asset_id IS NOT NULL AND r.asset_id IS NULL"
    " AND o.concealed IS NOT NULL END)"
)
# Of any other kind: what each file moves by its members as they are, as they were read, and, of a
# kind a move changes, as they were before it.
_NOW = (
    "SELECT <<DISTINCT>>g.user_id AS user_id, o.asset_id AS asset_id, '<<KIND>>' AS kind,"
    " m.<<COLUMN>> AS object_id, <<N>> AS n, <<C>> AS c, <<B>> AS b, <<CB>> AS cb, <<T>> AS t,"
    " <<CT>> AS ct FROM <<FILES>><<MARKED>><<WAITS>>"
    " CROSS JOIN <<SOURCE>> m ON m.asset_id = o.asset_id WHERE <<CHANGED>>"
)
_READ_BEFORE = (
    "SELECT g.user_id, o.asset_id, b.kind, b.object_id, -b.n, -b.n * o.concealed, -b.bytes,"  # noqa: S608
    " -b.bytes * o.concealed, -b.ms, -b.ms * o.concealed FROM " + _FILES + ""
    " CROSS JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0"
    " AND b.kind IN (<<KINDS>>) WHERE o.concealed IS NOT NULL AND b.n != 0"
)
_BEFORE_THE_MOVE = (
    "SELECT <<DISTINCT>>g.user_id, o.asset_id, '<<KIND>>', m.<<COLUMN>>, <<N>>, <<C>>, <<B>>,"
    " <<CB>>, <<T>>, <<CT>> FROM <<FILES>><<MARKED>>"
    " CROSS JOIN visibility_move_files w ON w.asset_id = o.asset_id"
    " CROSS JOIN <<SOURCE>> m ON m.asset_id = o.asset_id"
    " WHERE o.concealed IS NOT NULL AND r.asset_id IS NULL"
)
_OF_EACH_FILE = (
    "SELECT user_id, kind, object_id, n AS permitted, c AS concealed, b AS permitted_bytes,"
    " cb AS concealed_bytes, t AS permitted_ms, ct AS concealed_ms FROM (<<SIDES>>)"
)

_COLUMNS = (
    "user_id, kind, object_id, permitted, concealed, permitted_bytes, concealed_bytes,"
    " permitted_ms, concealed_ms"
)


def _summed(kinds: Sequence[Counted]) -> str:
    """What is already added up of these kinds."""
    names = ", ".join("s." + name for name in _COLUMNS.split(", "))
    return (
        f" UNION ALL SELECT {names} FROM {SUMMED.format(table=visibility_sums.THINGS)}"  # noqa: S608
        f" AND s.kind IN ({_quoted([one.kind for one in kinds])})"
    )


def _is_plain(one: Counted) -> bool:
    return one.source.isidentifier() and not one.distinct


def _due_plain(one: Counted, own: frozenset[str]) -> str:
    marks = {
        "MARKED": _MARKED.replace("<<MARK>>", _mark(one, own)),
        "FILES": _SIZED_FILES if one.sized else _FILES,
        "CHANGED": _CHANGED.replace("<<APART>>", _IS_READ),
    }
    return vt._filled(
        _ONE,
        KIND=one.kind,
        COLUMN=one.column,
        TABLE=one.source,
        BEFORE=_BEFORE,
        **marks,
        **_moves(_IS_READ, "t.value = 1", sized=one.sized),
    )


def _due_sites(one: Counted, own: frozenset[str]) -> str:
    return vt._filled(
        _SITES,
        SINCE_ANY=visibility_moving.SINCE_ANY,
        FILES=_SIZED_FILES,
        MARKED=_MARKED.replace("<<MARK>>", _mark(one, own)),
        WAITS=_WAITS,
        CHANGED=_CHANGED.replace("<<APART>>", _IS_APART),
        BEFORE=_BEFORE,
        **_moves(_IS_APART, "t.value = 1", sized=True, then="t.value = 2"),
    )


def _sides(one: Counted, own: frozenset[str]) -> list[str]:
    """What each owed file moves of the things of one kind it is in, as the members are and, of a
    kind a move changes, as they were before it."""
    moved = visibility_moving.moved_by([one])
    apart = _IS_APART if moved else _IS_READ
    marks = {
        "DISTINCT": "DISTINCT " if one.distinct else "",
        "KIND": one.kind,
        "COLUMN": one.column,
        "FILES": _SIZED_FILES if one.sized else _FILES,
        "MARKED": _MARKED.replace("<<MARK>>", _mark(one, own)),
    }
    n, c = vt._filled(_N, APART=apart), vt._filled(_C, APART=apart)
    sides = [_side(_NOW, n, c, one, SOURCE=one.source, WAITS=_WAITS if moved else "", **marks)]
    if moved:
        source = visibility_moving.as_it_was([one])[0].source
        sides.append(_side(_BEFORE_THE_MOVE, "-1", "-o.concealed", one, SOURCE=source, **marks))
    return [side.replace("<<CHANGED>>", _CHANGED.replace("<<APART>>", apart)) for side in sides]


def _side(template: str, n: str, c: str, one: Counted, **marks: str) -> str:
    sizes = {"B": (n, _SIZE), "CB": (c, _SIZE), "T": (n, _TIME), "CT": (c, _TIME)}
    each = {name: f"{by} * {size}" if one.sized else "0" for name, (by, size) in sizes.items()}
    return vt._filled(template, N=n, C=c, **each, **marks)


def _due(one: Counted, own: frozenset[str]) -> str:
    """What is owed of one kind, by reader and thing."""
    return _of_what_is_owed(one, own) + _still(one) + _summed([one])


def _of_what_is_owed(one: Counted, own: frozenset[str]) -> str:
    if one.kind == "site":
        return _due_sites(one, own)
    if _is_plain(one) and not visibility_moving.moved_by([one]):
        return _due_plain(one, own)
    read = _READ_BEFORE.replace("<<KINDS>>", _quoted([one.kind]))
    return _OF_EACH_FILE.replace("<<SIDES>>", " UNION ALL ".join([*_sides(one, own), read]))


def _any_of(kinds: Sequence[Counted]) -> str:
    """What is owed of the one of these kinds a read names: the engine leaves the others unread."""
    # nosemgrep: sift-no-string-built-sql (module constants)
    return " UNION ALL ".join(f"SELECT {_COLUMNS} FROM {PREFIX}{one.kind}" for one in kinds)  # noqa: S608


def _due_of(kinds: Sequence[Counted], own: frozenset[str]) -> str:
    """What is owed of these kinds together, by reader, kind and thing."""
    plain = [one for one in kinds if _is_plain(one) and one.sized]
    others = [one for one in kinds if one not in plain]
    still = "".join(map(_still, plain))
    return _plain_together(plain, own) + still + _summed(plain) + " UNION ALL " + _any_of(others)


# --- several kinds in one SELECT ------------------------------------------------------------------

# One row of `k` a kind, or a pair of them, and the tables of those kinds alone reached through it;
# its last row is the members read before they changed. Only a plain table: the engine would read
# any other source whole, whatever the row of `k`.
_AT = " LEFT JOIN <<TABLE>> <<AS>> ON k.value IN (<<ROWS>>) AND <<AS>>.asset_id = o.asset_id"
_READ_ROW = "read"
_READ_THERE = "k.value = 'read'"
_PLAIN = (
    "SELECT g.user_id AS user_id, COALESCE(b.kind, k.value) AS kind,"  # noqa: S608
    " COALESCE(b.object_id, <<OBJECT0>>) AS object_id, "
    + _MEASURES
    + " FROM <<FILES>> CROSS JOIN <<ROWS>><<JOINS>>"
    " LEFT JOIN visibility_members b ON k.value = 'read' AND b.asset_id = o.asset_id"
    " AND b.side = 0 AND b.kind IN (<<KINDS>>) AND b.n != 0"
    " WHERE CASE k.value WHEN 'read' THEN <<BEFORE>>"
    " ELSE <<OBJECT0>> IS NOT NULL AND <<CHANGED>> END GROUP BY 1, 2, 3"
)
# The pair first and the files after it, so a read naming a side reads no file for the others.
_PAIRS = (
    "SELECT g.user_id AS user_id, <<KIND0>> AS kind_a, <<OBJECT0>> AS id_a, <<KIND1>> AS kind_b,"
    " <<OBJECT1>> AS id_b, <<N>> AS permitted, <<C>> AS concealed"
    " FROM <<ROWS>> CROSS JOIN <<FILES>><<JOINS>>"
    " WHERE <<OBJECT0>> IS NOT NULL AND <<OBJECT1>> IS NOT NULL AND <<CHANGED>>"
    " UNION ALL SELECT g.user_id, b.kind, b.object_id, bb.kind, bb.object_id, -b.n * bb.n,"
    " -b.n * bb.n * o.concealed FROM <<FILES>>"
    " CROSS JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0"
    " AND b.kind IN (<<FIRST>>)"
    " CROSS JOIN visibility_members bb ON bb.asset_id = o.asset_id AND bb.side = 0"
    " AND bb.kind IN (<<SECOND>>)"
    " WHERE b.kind || ' ' || bb.kind IN (<<PAIRED>>) AND o.concealed IS NOT NULL"
    # The files still theirs, less the counts as they are kept.
    " UNION ALL SELECT g.user_id, <<KIND0>>, <<OBJECT0>>, <<KIND1>>, <<OBJECT1>>, 1, o.concealed"
    " FROM <<ROWS>> CROSS JOIN <<THEIRS>><<TABLES>>"
    " WHERE <<OBJECT0>> IS NOT NULL AND <<OBJECT1>> IS NOT NULL"
    " UNION ALL SELECT g.user_id, c.kind_a, c.id_a, c.kind_b, c.id_b, -c.permitted, -c.concealed"
    " FROM <<ROWS>> CROSS JOIN <<KEPT>> AND c.kind_a = <<KIND0>> AND c.kind_b = <<KIND1>>"
    " UNION ALL SELECT s.user_id, s.kind_a, s.id_a, s.kind_b, s.id_b, s.permitted, s.concealed"
    " FROM <<SUMMED>><<OF_A_SIDE>>"
)


def _row(row: Sequence[Counted]) -> str:
    """How `k` names a kind, or a pair of them."""
    return " ".join(one.kind for one in row)


def _rows(rows: Sequence[Sequence[Counted]], *more: str) -> str:
    return f"json_each('{json.dumps([*(_row(row) for row in rows), *more])}') k"


def _together(rows: Sequence[Sequence[Counted]], own: frozenset[str]) -> dict[str, str]:
    """`k`'s rows with the tables of their kinds, and what each names on each side: its kind and
    the thing."""
    marks: dict[str, str] = {}
    joins = []
    for at in range(len(rows[0])):
        tables, kinds = [], []
        for kind, one in {row[at].kind: row[at] for row in rows}.items():
            alias = f"{kind}{at}"
            named = _quoted([_row(row) for row in rows if row[at].kind == kind])
            joins.append(vt._filled(_AT, TABLE=one.source, AS=alias, ROWS=named))
            tables.append(f"{alias}.{one.column}")
            kinds.append(f"WHEN k.value IN ({named}) THEN '{kind}'")
        marks[f"KIND{at}"] = f"CASE {' '.join(kinds)} END"
        marks[f"OBJECT{at}"] = "COALESCE(" + ", ".join([*tables, "NULL"]) + ")"
    read = " ".join(f"WHEN '{_row(row)}' THEN {_mark(row[0], own)}" for row in rows)
    tables_alone = "".join(joins)
    joins.append(_MARKED.replace("<<MARK>>", f"CASE k.value {read} END"))
    return marks | {
        "TABLES": tables_alone,
        "JOINS": "".join(joins),
        "ROWS": _rows(rows),
        "CHANGED": _CHANGED.replace("<<APART>>", _IS_READ),
    }


def _plain_together(plain: Sequence[Counted], own: frozenset[str]) -> str:
    rows = [[one] for one in plain]
    return vt._filled(
        _PLAIN,
        **_together(rows, own) | {"ROWS": _rows(rows, _READ_ROW)},
        **_moves(_IS_READ, _READ_THERE, sized=True),
        FILES=_SIZED_FILES,
        KINDS=_quoted([one.kind for one in plain]),
        BEFORE=_BEFORE,
    )


def _pairs_due(
    pairs: Sequence[tuple[Counted, Counted]], own: frozenset[str], side: str | None = None
) -> str:
    """What is owed of these pairs: neither side reads a fact a move changes. A pair is read whole
    or not at all (`visibility_settled.kinds_over`), so its first side's mark answers for both."""
    each = [one for pair in pairs for one in pair]
    if visibility_moving.moved_by(each) or not all(map(_is_plain, each)):  # pragma: no cover
        raise RuntimeError("a pair of these kinds is not read from two tables of its own")
    return vt._filled(
        _PAIRS,
        **_together(pairs, own),
        FILES=_FILES,
        THEIRS=THEIRS,
        KEPT=KEPT_OF_THEIRS.replace("viewer_entity_counts", "viewer_pair_counts"),
        PAIRED=_quoted([_row(pair) for pair in pairs]),
        SUMMED=SUMMED.format(table=visibility_sums.PAIRS),
        OF_A_SIDE="" if side is None else f" AND '{side}' IN (s.kind_a, s.kind_b)",
        FIRST=_quoted(sorted({pair[0].kind for pair in pairs})),
        SECOND=_quoted(sorted({pair[1].kind for pair in pairs})),
        N=vt._filled(_N, APART=_IS_READ),
        C=vt._filled(_C, APART=_IS_READ),
    )


# --- the library ----------------------------------------------------------------------------------

# A file whose size changed since the counts were made was read before it did (`b`).
_OF_LIBRARY = vt._filled(
    "SELECT g.user_id AS user_id, SUM((v.asset_id IS NOT NULL) - (o.concealed IS NOT NULL))"
    " AS permitted, SUM(COALESCE(v.concealed, 0) - COALESCE(o.concealed, 0)) AS concealed,"
    " SUM((v.asset_id IS NOT NULL) * <<SIZE>> - (o.concealed IS NOT NULL) * <<WAS>>)"
    " AS permitted_bytes, SUM(COALESCE(v.concealed, 0) * <<SIZE>>"
    " - COALESCE(o.concealed, 0) * <<WAS>>) AS concealed_bytes FROM <<FILES>>"
    " LEFT JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0 AND b.kind = ''"
    " AND b.object_id = '' GROUP BY g.user_id"
    # The files still theirs, less the counts as they are kept.
    " UNION ALL SELECT g.user_id, COUNT(*), SUM(o.concealed), SUM(<<SIZE>>),"
    " SUM(<<SIZE>> * o.concealed) FROM <<THEIRS>> CROSS JOIN assets a ON a.id = o.asset_id"
    " GROUP BY g.user_id"
    " UNION ALL SELECT g.user_id, -c.permitted, -c.concealed, -c.permitted_bytes,"
    " -c.concealed_bytes FROM <<KEPT>>"
    " UNION ALL SELECT s.user_id, s.permitted, s.concealed, s.permitted_bytes, s.concealed_bytes"
    " FROM <<SUMMED>>",
    SUMMED=SUMMED.format(table=visibility_sums.LIBRARY),
    THEIRS=THEIRS,
    KEPT=KEPT_OF_THEIRS.replace("viewer_entity_counts", "viewer_stats"),
    WAS="COALESCE(b.bytes, a.size_bytes, 0)",
    SIZE=_SIZE,
    FILES=_SIZED_FILES,
)


def views(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]], own: frozenset[str]
) -> list[tuple[str, str]]:
    """Every view by its name; `own` are the kinds a touch marks by themselves."""
    made = [(PREFIX + one.kind, _due(one, own)) for one in kinds]
    made += [
        (ANY_KIND, _any_of([one for one in kinds if by_value(one.kind)])),
        (THINGS, _due_of([one for one in kinds if one.kind in WITH_A_PAGE], own)),
        (NAMED, _due_of([one for one in kinds if one.kind in WITH_A_PAGE - {"folder"}], own)),
        (LIBRARY, _OF_LIBRARY),
        (PAIRS, _pairs_due(pairs, own)),
    ]
    for side in sorted({one.kind for pair in pairs for one in pair}):
        of = [pair for pair in pairs if side in (pair[0].kind, pair[1].kind)]
        made.append((PAIRS_WITH + side, _pairs_due(of, own, side)))
    return made


_PRESENT = "SELECT name, sql FROM sqlite_master WHERE type = 'view' AND name LIKE ? || '%'"


async def drop_views_but(connection: Connection, prefix: str, wanted: frozenset[str]) -> None:
    """Drop every view named from `prefix` that is not `wanted`: one a step of an earlier build
    sat on stays behind when its trigger is retired."""
    for row in await connection.execute_fetchall(_PRESENT, (prefix,)):
        name = str(row[0])
        if name not in wanted:
            # A name read from the schema under the caller's own prefix, quoted.
            # nosemgrep: sift-no-string-built-sql
            await connection.execute('DROP VIEW "' + name.replace('"', '""') + '"')


async def write_views(connection: Connection, wanted: Sequence[tuple[str, str]]) -> None:
    """The views as this build has them: one that differs written again, one of no kind dropped."""
    made = {name: f"CREATE VIEW {name} AS {body}" for name, body in wanted}
    held = {
        str(row[0]): str(row[1]) for row in await connection.execute_fetchall(_PRESENT, (PREFIX,))
    }
    for name in held:
        if made.get(name) != held[name]:
            # A name read from the schema under this module's own prefix, quoted.
            # nosemgrep: sift-no-string-built-sql
            await connection.execute('DROP VIEW "' + name.replace('"', '""') + '"')
    for name, statement in made.items():
        if held.get(name) != statement:
            # nosemgrep: sift-no-string-built-sql (module constants)
            await connection.execute(statement)
