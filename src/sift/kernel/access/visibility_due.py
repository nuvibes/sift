# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from sift.kernel.access import visibility_moving, visibility_sources, visibility_sums
from sift.kernel.access import visibility_tables as vt

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted
    from sift.kernel.db import Connection

PREFIX = "visibility_due_"
LIBRARY = PREFIX + "library"
PAIRS = PREFIX + "of_pairs"
PAIRS_WITH = PREFIX + "pairs_with_"
ANY_KIND = PREFIX + "of_any"
THINGS = PREFIX + "of_things"
NAMED = PREFIX + "of_named"

WITH_A_PAGE = frozenset(
    {"tag", "person", "collection", "photo_set", "song", "username", "site", "folder"}
)
PRESENCE = "has_"


def by_value(kind: str) -> bool:
    return kind in WITH_A_PAGE or kind == "media" or kind.startswith(PRESENCE)


OWED = (
    "visibility_owing g CROSS JOIN visibility_owed o ON +o.user_id = g.user_id AND +o.owed = 1"
    " AND g.theirs = 0"
)
THEIRS = "visibility_owing g CROSS JOIN viewer_assets o ON o.user_id = g.user_id AND g.theirs = 1"
KEPT_OF_THEIRS = (
    "visibility_owing g CROSS JOIN viewer_entity_counts c ON c.user_id = g.user_id AND g.theirs = 1"
)
SUMMED = "visibility_owing g CROSS JOIN {table} s ON s.user_id = g.user_id AND g.theirs = 0"

FILES, FILES_THEN, FILES_STILL = PREFIX + "files", PREFIX + "files_then", PREFIX + "files_still"
KEPT, ADDED_UP, READ = PREFIX + "kept", PREFIX + "added_up", PREFIX + "read"
_SHARED = {
    FILES: (
        "SELECT g.user_id AS user_id, o.asset_id AS asset_id, o.concealed AS was,"  # noqa: S608
        f" v.concealed AS now, v.asset_id AS there FROM {OWED}"
        " LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id"
    ),
    FILES_THEN: (
        "SELECT g.user_id AS user_id, o.asset_id AS asset_id, o.concealed AS was"  # noqa: S608
        f" FROM {OWED}"
        " CROSS JOIN visibility_move_files w ON w.asset_id = o.asset_id"
        " WHERE o.concealed IS NOT NULL"
    ),
    FILES_STILL: (
        "SELECT g.user_id AS user_id, o.asset_id AS asset_id, o.concealed AS concealed"  # noqa: S608
        f" FROM {THEIRS}"
    ),
    KEPT: (
        "SELECT g.user_id AS user_id, c.kind AS kind, c.object_id AS object_id,"  # noqa: S608
        " c.permitted AS n, c.concealed AS c, c.permitted_bytes AS b, c.concealed_bytes AS cb,"
        f" c.permitted_ms AS t, c.concealed_ms AS ct FROM {KEPT_OF_THEIRS}"
    ),
    ADDED_UP: f"SELECT s.* FROM {SUMMED.format(table=visibility_sums.THINGS)}",  # noqa: S608
    READ: (
        "SELECT g.user_id AS user_id, b.kind AS kind, b.object_id AS object_id, b.n AS n,"  # noqa: S608
        f" b.bytes AS b, b.ms AS t, o.concealed AS c FROM {OWED}"
        " CROSS JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0"
        " WHERE o.concealed IS NOT NULL AND b.n != 0"
    ),
}

_MARKED = (
    " LEFT JOIN visibility_members r ON r.asset_id = o.asset_id AND r.side = 0"
    " AND r.object_id = '' AND r.kind = <<MARK>>"
)
_WAITS = " LEFT JOIN visibility_move_files w ON w.asset_id = o.asset_id"
_MEASURED = " LEFT JOIN assets a ON a.id = o.asset_id"
_IS_READ = "r.asset_id IS NOT NULL"
_IS_APART = "(r.asset_id IS NOT NULL OR w.asset_id IS NOT NULL)"

_CHANGED = "(o.now IS NOT o.was OR <<APART>>)"
_N = "((o.there IS NOT NULL) - (o.was IS NOT NULL AND NOT <<APART>>))"
_C = "(COALESCE(o.now, 0) - (NOT <<APART>>) * COALESCE(o.was, 0))"
_SIZE = "COALESCE(a.size_bytes, 0)"
_TIME = "COALESCE(a.duration_ms, 0)"
_BEFORE = "b.asset_id IS NOT NULL AND o.was IS NOT NULL"
_NAMES = ("N", "C", "B", "CB", "T", "CT")
_MEASURES = ", ".join(f"SUM(<<{name}>>)" for name in _NAMES)


def _moves(apart: str, was: str, *, sized: bool, then: str | None = None) -> dict[str, str]:
    n, c = vt._filled(_N, APART=apart), vt._filled(_C, APART=apart)
    now = (n, c, *((f"{n} * {_SIZE}", f"{c} * {_SIZE}", f"{n} * {_TIME}", f"{c} * {_TIME}")))
    read = [f"-b.{one}{two}" for one in ("n", "bytes", "ms") for two in ("", " * o.was")]
    less = [f"-{one}{two}" for one in ("1", _SIZE, _TIME) for two in ("", " * o.was")]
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


def _read_by_kind(view: str, measures: str, one: Counted) -> str:
    return f"SELECT user_id, kind, object_id, {measures} FROM {view} WHERE kind = '{one.kind}'"  # noqa: S608


def _kept(kinds: Sequence[Counted]) -> list[str]:
    added_up = f"SELECT * FROM {ADDED_UP} WHERE kind IN ({_quoted([one.kind for one in kinds])})"  # noqa: S608
    return [added_up, *(_read_by_kind(KEPT, "-n, -c, -b, -cb, -t, -ct", one) for one in kinds)]


_EACH = "SELECT user_id, '<<KIND>>', object_id, <<MOVED>> FROM (<<FILES>>)"
_STILL = (
    "SELECT <<DISTINCT>>o.user_id AS user_id, o.asset_id, m.<<COLUMN>> AS object_id,"
    " o.concealed AS concealed<<SIZES>> FROM <<FILES_STILL>> o"
    " CROSS JOIN <<SOURCE>> m ON m.asset_id = o.asset_id<<SIZED>>"
)


def _sizes(one: Counted, n: str, c: str) -> str:
    if not one.sized:
        return f"{n}, {c}, 0, 0, 0, 0"
    by = "" if n == "1" else f"{n} * "
    return f"{n}, {c}, {by}size, {c} * size, {by}ran, {c} * ran"


def _taken_from(one: Counted) -> dict[str, str]:
    return {
        "DISTINCT": "DISTINCT " if one.distinct else "",
        "SIZES": f", {_SIZE} AS size, {_TIME} AS ran" if one.sized else "",
    }


def _still(one: Counted) -> str:
    one = visibility_sources.named(one)
    files = vt._filled(
        _STILL,
        COLUMN=one.column,
        SOURCE=one.source,
        FILES_STILL=FILES_STILL,
        SIZED=" CROSS JOIN assets a ON a.id = o.asset_id" if one.sized else "",
        **_taken_from(one),
    )
    return vt._filled(_EACH, KIND=one.kind, MOVED=_sizes(one, "1", "concealed"), FILES=files)


_ONE = (
    f"SELECT o.user_id, '<<KIND>>', COALESCE(m.<<COLUMN>>, b.object_id), {_MEASURES}"  # noqa: S608
    " FROM <<FILES>> o<<MARKED>> CROSS JOIN json_each('[0,1]') t"
    " LEFT JOIN <<TABLE>> m ON t.value = 0 AND m.asset_id = o.asset_id"
    " LEFT JOIN visibility_members b ON t.value = 1 AND b.asset_id = o.asset_id AND b.side = 0"
    " AND b.kind = '<<KIND>>' AND b.n != 0"
    " WHERE CASE t.value WHEN 0 THEN m.asset_id IS NOT NULL AND <<CHANGED>> ELSE <<BEFORE>> END"
    " GROUP BY 1, 3"
)
_SITES = (
    "SELECT user_id, 'site', object_id, n, c, b, cb, t, ct FROM ("
    "WITH RECURSIVE up(at, site_id, ancestor_id) AS (SELECT s.at, p.id, p.id"
    " FROM (SELECT 0 AS at UNION ALL <<SINCE_ANY>>) s CROSS JOIN sites p"
    " UNION SELECT up.at, up.site_id, CASE WHEN ms.kind IS NULL THEN p.parent_id ELSE ms.was END"
    " FROM up JOIN sites p ON p.id = up.ancestor_id LEFT JOIN visibility_move ms"
    " ON ms.kind = 'site' AND ms.object_id = p.id AND ms.after < up.at AND ms.seq >= up.at"
    " WHERE CASE WHEN ms.kind IS NULL THEN p.parent_id ELSE ms.was END IS NOT NULL)"
    " SELECT DISTINCT o.user_id AS user_id, o.asset_id AS asset_id,"
    " COALESCE(up.ancestor_id, b.object_id) AS object_id, <<N>> AS n, <<C>> AS c, <<B>> AS b,"
    " <<CB>> AS cb, <<T>> AS t, <<CT>> AS ct"
    " FROM <<FILES>> o<<MARKED>> CROSS JOIN json_each('[0,1,2]') t"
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
    " AND o.was IS NOT NULL END)"
)
_NOW = (
    "SELECT <<DISTINCT>>o.user_id AS user_id, o.asset_id, m.<<COLUMN>> AS object_id, <<N>> AS n,"
    " <<C>> AS c<<SIZES>> FROM <<FILES>> o<<MARKED>>"
    " CROSS JOIN <<SOURCE>> m ON m.asset_id = o.asset_id WHERE <<CHANGED>>"
)
_BEFORE_THE_MOVE = (
    " UNION ALL SELECT <<DISTINCT>>o.user_id, o.asset_id, m.<<COLUMN>>, -1, -o.was<<SIZES>>"
    " FROM <<FILES>> o<<MARKED>> CROSS JOIN <<SOURCE>> m ON m.asset_id = o.asset_id"
    " WHERE r.asset_id IS NULL"
)


def _is_plain(one: Counted) -> bool:
    return one.source.isidentifier() and not one.distinct


def _due_plain(one: Counted, own: frozenset[str]) -> str:
    marked = _MARKED.replace("<<MARK>>", _mark(one, own))
    return vt._filled(
        _ONE,
        KIND=one.kind,
        COLUMN=one.column,
        TABLE=one.source,
        BEFORE=_BEFORE,
        MARKED=(_MEASURED if one.sized else "") + marked,
        FILES=FILES,
        CHANGED=_CHANGED.replace("<<APART>>", _IS_READ),
        **_moves(_IS_READ, "t.value = 1", sized=one.sized),
    )


def _due_sites(one: Counted, own: frozenset[str]) -> str:
    return vt._filled(
        _SITES,
        SINCE_ANY=visibility_moving.SINCE_ANY,
        FILES=FILES,
        MARKED=_MEASURED + _MARKED.replace("<<MARK>>", _mark(one, own)) + _WAITS,
        CHANGED=_CHANGED.replace("<<APART>>", _IS_APART),
        BEFORE=_BEFORE,
        **_moves(_IS_APART, "t.value = 1", sized=True, then="t.value = 2"),
    )


def _by_file(one: Counted, own: frozenset[str]) -> str:
    moved = visibility_moving.moved_by([one])
    apart = _IS_APART if moved else _IS_READ
    now = visibility_sources.named(one)
    marked = (_MEASURED if one.sized else "") + _MARKED.replace("<<MARK>>", _mark(one, own))
    sides = vt._filled(
        _NOW,
        N=vt._filled(_N, APART=apart),
        C=vt._filled(_C, APART=apart),
        COLUMN=now.column,
        SOURCE=now.source,
        FILES=FILES,
        MARKED=marked + (_WAITS if moved else ""),
        CHANGED=_CHANGED.replace("<<APART>>", apart),
        **_taken_from(one),
    )
    if moved:
        then = visibility_sources.named(visibility_moving.as_it_was([one])[0])
        sides += vt._filled(
            _BEFORE_THE_MOVE,
            COLUMN=then.column,
            SOURCE=then.source,
            FILES=FILES_THEN,
            MARKED=marked,
            **_taken_from(one),
        )
    return vt._filled(_EACH, KIND=one.kind, MOVED=_sizes(one, "n", "c"), FILES=sides)


def _due(one: Counted, own: frozenset[str]) -> str:
    return " UNION ALL ".join([*_kept([one]), *_of_what_is_owed(one, own), _still(one)])


def _of_what_is_owed(one: Counted, own: frozenset[str]) -> list[str]:
    if one.kind == "site":
        return [_due_sites(one, own)]
    if _is_plain(one) and not visibility_moving.moved_by([one]):
        return [_due_plain(one, own)]
    return [_by_file(one, own), _read_by_kind(READ, "-n, -n * c, -b, -b * c, -t, -t * c", one)]


def _any_of(views: Sequence[str]) -> str:
    # nosemgrep: sift-no-string-built-sql
    return " UNION ALL ".join(f"SELECT * FROM {PREFIX}{view}" for view in views)  # noqa: S608


def _due_of(kinds: Sequence[Counted], own: frozenset[str]) -> str:
    plain = [one for one in kinds if _is_plain(one) and one.sized]
    others = [one.kind for one in kinds if one not in plain]
    return " UNION ALL ".join(
        [
            *_kept(plain),
            _plain_together(plain, own),
            *map(_still, plain),
            _any_of(others),
        ]
    )


_AT = " LEFT JOIN <<TABLE>> <<AS>> ON <<NAMED>> = '<<KIND>>' AND <<AS>>.asset_id = o.asset_id"
_READ_ROW = "read"
_PLAIN = (
    "SELECT o.user_id, COALESCE(b.kind, k.column1), COALESCE(b.object_id, <<OBJECT1>>),"  # noqa: S608
    f" {_MEASURES} FROM <<FILES>> o<<SIZED>> CROSS JOIN <<ROWS>><<JOINS>><<MARKED>>"
    " LEFT JOIN visibility_members b ON k.column1 = 'read' AND b.asset_id = o.asset_id"
    " AND b.side = 0 AND b.kind IN (<<KINDS>>) AND b.n != 0"
    " WHERE CASE k.column1 WHEN 'read' THEN <<BEFORE>>"
    " ELSE <<OBJECT1>> IS NOT NULL AND <<CHANGED>> END GROUP BY 1, 2, 3"
)
_BOTH = "<<OBJECT1>> IS NOT NULL AND <<OBJECT2>> IS NOT NULL"
_PAIRS = (
    "SELECT o.user_id AS user_id, k.column1 AS kind_a, <<OBJECT1>> AS id_a, k.column2 AS kind_b,"  # noqa: S608
    " <<OBJECT2>> AS id_b, <<N>> AS permitted, <<C>> AS concealed"
    " FROM <<ROWS>> CROSS JOIN <<FILES>> o<<JOINS>><<MARKED>>"
    f" WHERE {_BOTH} AND <<CHANGED>>"
    " UNION ALL SELECT g.user_id, b.kind, b.object_id, bb.kind, bb.object_id, -b.n * bb.n,"
    f" -b.n * bb.n * o.concealed FROM {OWED}"
    " CROSS JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0"
    " AND b.kind IN (<<FIRST>>)"
    " CROSS JOIN visibility_members bb ON bb.asset_id = o.asset_id AND bb.side = 0"
    " AND bb.kind IN (<<SECOND>>)"
    " WHERE b.kind || ' ' || bb.kind IN (<<PAIRED>>) AND o.concealed IS NOT NULL"
    " UNION ALL SELECT o.user_id, k.column1, <<OBJECT1>>, k.column2, <<OBJECT2>>, 1, o.concealed"
    f" FROM <<ROWS>> CROSS JOIN <<FILES_STILL>> o<<JOINS>> WHERE {_BOTH}"
    " UNION ALL SELECT g.user_id, c.kind_a, c.id_a, c.kind_b, c.id_b, -c.permitted, -c.concealed"
    " FROM <<ROWS>> CROSS JOIN <<KEPT>> AND c.kind_a = k.column1 AND c.kind_b = k.column2"
    " UNION ALL SELECT s.user_id, s.kind_a, s.id_a, s.kind_b, s.id_b, s.permitted, s.concealed"
    " FROM <<SUMMED>><<OF_A_SIDE>>"
)


def _rows(rows: Sequence[Sequence[str]]) -> str:
    return "(VALUES " + ", ".join(f"({_quoted(row)})" for row in rows) + ") k"


def _together(rows: Sequence[Sequence[Counted]], own: frozenset[str]) -> dict[str, str]:
    if any(row[0].kind not in own for row in rows):  # pragma: no cover
        raise RuntimeError("a kind read together with others is marked by itself")
    marks: dict[str, str] = {}
    joins = ""
    for at, side in enumerate(zip(*rows, strict=True), 1):
        objects = []
        for kind, one in {one.kind: one for one in side}.items():
            alias = f"{kind}{at}"
            joins += vt._filled(_AT, TABLE=one.source, AS=alias, NAMED=f"k.column{at}", KIND=kind)
            objects.append(f"{alias}.{one.column}")
        marks[f"OBJECT{at}"] = "COALESCE(" + ", ".join([*objects, "NULL"]) + ")"
    return marks | {
        "JOINS": joins,
        "MARKED": _MARKED.replace("<<MARK>>", "'#' || k.column1"),
        "CHANGED": _CHANGED.replace("<<APART>>", _IS_READ),
    }


def _plain_together(plain: Sequence[Counted], own: frozenset[str]) -> str:
    return vt._filled(
        _PLAIN,
        **_together([[one] for one in plain], own),
        **_moves(_IS_READ, f"k.column1 = '{_READ_ROW}'", sized=True),
        ROWS=_rows([*([one.kind] for one in plain), [_READ_ROW]]),
        FILES=FILES,
        SIZED=_MEASURED,
        KINDS=_quoted([one.kind for one in plain]),
        BEFORE=_BEFORE,
    )


def _pairs_due(
    pairs: Sequence[tuple[Counted, Counted]], own: frozenset[str], side: str | None = None
) -> str:
    each = [one for pair in pairs for one in pair]
    if visibility_moving.moved_by(each) or not all(map(_is_plain, each)):  # pragma: no cover
        raise RuntimeError("a pair of these kinds is not read from two tables of its own")
    return vt._filled(
        _PAIRS,
        **_together(pairs, own),
        ROWS=_rows([[one.kind for one in pair] for pair in pairs]),
        FILES=FILES,
        FILES_STILL=FILES_STILL,
        KEPT=KEPT_OF_THEIRS.replace("viewer_entity_counts", "viewer_pair_counts"),
        PAIRED=_quoted([" ".join(one.kind for one in pair) for pair in pairs]),
        SUMMED=SUMMED.format(table=visibility_sums.PAIRS),
        OF_A_SIDE="" if side is None else f" AND '{side}' IN (s.kind_a, s.kind_b)",
        FIRST=_quoted(sorted({pair[0].kind for pair in pairs})),
        SECOND=_quoted(sorted({pair[1].kind for pair in pairs})),
        N=vt._filled(_N, APART=_IS_READ),
        C=vt._filled(_C, APART=_IS_READ),
    )


_OF_LIBRARY = vt._filled(
    "SELECT g.user_id AS user_id, COUNT(*) AS permitted, SUM(o.concealed) AS concealed,"
    " SUM(<<SIZE>>) AS permitted_bytes, SUM(<<SIZE>> * o.concealed) AS concealed_bytes"
    " FROM visibility_refill f CROSS JOIN <<THEIRS>> AND g.user_id = f.user_id"
    " AND o.asset_id > f.after CROSS JOIN assets a ON a.id = o.asset_id GROUP BY g.user_id",
    THEIRS=THEIRS,
    SIZE=_SIZE,
)


def views(
    kinds: Sequence[Counted], pairs: Sequence[tuple[Counted, Counted]], own: frozenset[str]
) -> list[tuple[str, str]]:
    made = [(PREFIX + one.kind, _due(one, own)) for one in kinds]
    made += [
        *_SHARED.items(),
        (ANY_KIND, _any_of([one.kind for one in kinds if by_value(one.kind)])),
        (THINGS, _due_of([one for one in kinds if one.kind in WITH_A_PAGE], own)),
        (NAMED, _due_of([one for one in kinds if one.kind in WITH_A_PAGE - {"folder"}], own)),
        (LIBRARY, _OF_LIBRARY),
        (PAIRS, _pairs_due(pairs, own)),
    ]
    for side in sorted({one.kind for pair in pairs for one in pair}):
        of = [pair for pair in pairs if side in (pair[0].kind, pair[1].kind)]
        made.append((PAIRS_WITH + side, _pairs_due(of, own, side)))
    return [(name, f"CREATE VIEW {name} AS {body}") for name, body in made]


_PRESENT = "SELECT name, sql FROM sqlite_master WHERE type = 'view' AND name LIKE ? || '%'"


async def drop_views_but(connection: Connection, prefix: str, wanted: frozenset[str]) -> None:
    for row in await connection.execute_fetchall(_PRESENT, (prefix,)):
        name = str(row[0])
        if name not in wanted:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute('DROP VIEW "' + name.replace('"', '""') + '"')


async def _held(connection: Connection, prefix: str) -> dict[str, str]:
    rows = await connection.execute_fetchall(_PRESENT, (prefix,))
    return {str(row[0]): str(row[1]) for row in rows}


async def out_of_step(
    connection: Connection, wanted: Sequence[tuple[str, str]], prefix: str
) -> list[str]:
    made, held = dict(wanted), await _held(connection, prefix)
    return sorted(name for name in made.keys() | held.keys() if made.get(name) != held.get(name))


async def write_views(
    connection: Connection, wanted: Sequence[tuple[str, str]], prefix: str = PREFIX
) -> None:
    made, held = dict(wanted), await _held(connection, prefix)
    for name in held:
        if made.get(name) != held[name]:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute('DROP VIEW "' + name.replace('"', '""') + '"')
    for name, statement in made.items():
        if held.get(name) != statement:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(statement)
