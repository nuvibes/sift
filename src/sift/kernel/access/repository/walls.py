# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from sift.kernel.access.constraints import PREDICATES, AllOf, AssetFilter, Where
from sift.kernel.access.kept_counts import BYTES, FILES, LENGTHS, CountsOf, any_shown, kept_counts
from sift.kernel.access.merging import going
from sift.kernel.access.sites import SITE_REACH
from sift.kernel.db import PointRead, point_read
from sift.kernel.sql_splice import splice

ENTITY_SORT_SEEN = "seen"
ENTITY_SORT_KEYS: frozenset[str] = frozenset(
    {
        ENTITY_SORT_SEEN,
        "favorite",
        "rating",
        "name_az",
        "name_za",
        "newest",
        "oldest",
        "edited",
        "largest",
        "smallest",
        "largest_total",
        "smallest_total",
        "longest_total",
        "shortest_total",
    }
)

SONG_SORT_ARTIST = "artist"
SONG_SORT_KEYS: frozenset[str] = ENTITY_SORT_KEYS | {SONG_SORT_ARTIST}


LIST_EMPTY_ROWS = "list_empty"


def _entity_sort(sort: str) -> str:
    return sort if sort in ENTITY_SORT_KEYS else ENTITY_SORT_SEEN


_SELECT_AT = "\nSELECT "
_FROM_AT = "\n  FROM "
_ORDER_AT = "\n -- The wall's chosen order"
_PAGE_AT = "\n LIMIT :limit OFFSET :offset\n"


@dataclass(frozen=True, slots=True)
class _Wall:
    ctes: str
    columns: str
    source: str
    body: str
    order: str
    tail: str

    @property
    def from_at(self) -> str:
        return _FROM_AT + self.source

    @property
    def alias(self) -> str:
        return self.source.split()[1]


def _wall(statement: str, name: str) -> _Wall:
    for marker in (_SELECT_AT, _FROM_AT, _ORDER_AT, _PAGE_AT):
        found = statement.count(marker)
        if found != 1:  # pragma: no cover
            raise RuntimeError(f"{name} has {found} of {marker!r}, expected exactly one")
    ctes, rest = statement.split(_SELECT_AT, 1)
    columns, rest = rest.split(_FROM_AT, 1)
    source, rest = rest.split("\n", 1)
    body, rest = ("\n" + rest).split(_ORDER_AT, 1)
    order, tail = rest.split(_PAGE_AT, 1)
    cut = _Wall(ctes=ctes, columns=columns, source=source, body=body, order=order, tail=tail)
    if (
        cut.ctes
        + _SELECT_AT
        + cut.columns
        + cut.from_at
        + cut.body
        + _ORDER_AT
        + cut.order
        + _PAGE_AT
        + cut.tail
    ) != statement:  # pragma: no cover
        raise RuntimeError(f"{name} no longer puts itself back together from its seams")
    return cut


def _position(wall: _Wall) -> str:
    return (
        wall.ctes
        + "\nSELECT position FROM ("
        + f"\nSELECT {wall.alias}.id AS ranked_id,"
        + "\n       ROW_NUMBER() OVER ("
        + _ORDER_AT
        + wall.order
        + "\n       ) AS position"
        + wall.from_at
        + wall.body
        + "\n)\n WHERE ranked_id = :position_of\n"
    )


COVER_COLUMNS = ("cover_asset_id", "cover_upload_id", "cover_at_ms", "cover_frame")

_LINE_COMMENT = re.compile(r"--[^\n]*")


def _columns_of(columns: str) -> dict[str, str]:
    text = _LINE_COMMENT.sub("", columns)
    found: dict[str, str] = {}
    depth, start = 0, 0
    for at, char in enumerate(text + ","):
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            one = " ".join(text[start:at].split())
            named = re.fullmatch(r"(.+) AS (\w+)", one)
            if named is not None:
                found[named.group(2)] = named.group(1)
            start = at + 1
    return found


def covers_by_ids(statement: str, name: str) -> str:
    columns = _columns_of(_wall(statement, name).columns)
    missing = [one for one in COVER_COLUMNS if one not in columns]
    if missing:  # pragma: no cover
        raise RuntimeError(f"{name} no longer projects {', '.join(missing)}")
    return _ids_and(statement, name, *(f"{columns[one]} AS {one}" for one in COVER_COLUMNS))


def shown_by_ids(statement: str, name: str) -> str:
    return _ids_and(statement, name)


def _ids_and(statement: str, name: str, *picked: str) -> str:
    wall = _wall(statement, name)
    columns = ",\n       ".join((f"{wall.alias}.id AS id", *picked))
    return wall.ctes + _SELECT_AT + columns + wall.from_at + wall.body


_LOCKED_TILE = splice(
    "(:by_id = 0 AND :reveal = 1 AND :reveal_named = 0"
    " AND EXISTS (SELECT 1 FROM {{KEPT}} lk"
    " WHERE lk.user_id = :viewer AND lk.kind = '{kind}' AND lk.object_id = {row}.id"
    " AND lk.permitted > 0 AND lk.concealed = lk.permitted))",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, reader=":viewer", kind="'{kind}'", object_id="{row}.id"
    ),
)


def locked_tile(kind: str, row: str) -> str:
    return _LOCKED_TILE.format(kind=kind, row=row)


_SHOWN = splice(
    "(:is_admin = 1 OR {row}.id IN (SELECT nm.object_id FROM {{KEPT}} nm"
    " WHERE nm.user_id = :viewer AND nm.kind = '{kind}' AND nm.permitted > 0))",
    KEPT=kept_counts(CountsOf.THING, "permitted", reader=":viewer", kind="'{kind}'"),
)


def shown(kind: str, row: str) -> str:
    return _SHOWN.format(kind=kind, row=row)


_TAG_SHOWS = (
    "(:is_admin = 1 OR EXISTS (SELECT 1 FROM {{KEPT}} te"
    " WHERE te.user_id = :viewer AND te.kind = '{kind}' AND te.object_id = {row}"
    " AND te.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE te.concealed END > 0))"
)


def tag_shows(kind: str, row: str) -> str:
    kept = any_shown(kind, reader=":viewer")
    return splice(_TAG_SHOWS, KEPT=kept).format(kind=kind, row=row)


_OWN_TAG = (
    "OR (:own_tags IS NOT NULL AND EXISTS (SELECT 1 FROM {table} ot"
    " WHERE ot.{column} = {row} AND ot.tag_id IN (SELECT value FROM json_each(:own_tags)))"
    " AND {shows})"
)


def carries_own_tag(table: str, column: str, kind: str, row: str) -> str:
    return _OWN_TAG.format(table=table, column=column, row=row, shows=tag_shows(kind, row))


def only_values_of(asset_filter: AssetFilter, key: str) -> str | None:
    node = asset_filter.where
    leaf = node.parts[0] if isinstance(node, AllOf) and len(node.parts) == 1 else node
    if not (isinstance(leaf, Where) and leaf.key == key and leaf.values):
        return None
    if asset_filter != AssetFilter(where=node):
        return None
    return json.dumps([str(one) for one in leaf.values])


def own_tags_of(asset_filter: AssetFilter) -> str | None:
    return only_values_of(asset_filter, "tags")


_FILTER_AT = "\n     -- The wall's own narrowing is spliced in here. See `_filtered`.\n"


def _cut(statement: str, name: str) -> tuple[str, str]:
    found = statement.count(_FILTER_AT)
    if found != 1:  # pragma: no cover
        raise RuntimeError(f"{name} has {found} filter seams, expected exactly one")
    head, rest = statement.split(_FILTER_AT, 1)
    return head, rest


_NOTHING = "1"

_STORED_COUNTS = splice(
    """counted({key}, {col}, {size}, {length}) AS (
  SELECT c.object_id, c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END,
         c.permitted_bytes - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_bytes END,
         c.permitted_ms - CASE WHEN :reveal_named = 1 THEN 0 ELSE c.concealed_ms END
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = '{kind}'
),
whole({key}, {col}, {size}, {length}) AS (
  SELECT {key}, {col}, {size}, {length} FROM counted
)
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, *BYTES, *LENGTHS, reader=":viewer", kind="'{kind}'"),
)

_COUNT_BLOCK = re.compile(
    r"^counted\((\w+), (\w+), (\w+), (\w+)\) AS \(\n.*?^\),\n(?:^--[^\n]*\n)*^whole\(\1, \2, \3, \4\) AS \(\n.*?^\)\n",
    re.M | re.S,
)

_COUNTED_KIND = {
    "_VISIBLE_TAGS": "tag",
    "_VISIBLE_PEOPLE": "person",
    "_VISIBLE_COLLECTIONS": "collection",
    "_VISIBLE_PHOTO_SETS": "photo_set",
    "_VISIBLE_SONGS": "song",
    "_VISIBLE_USERNAMES": "username",
    "_VISIBLE_SITES": "site",
}


def _with_stored_counts(statement: str, name: str) -> str:
    kind = _COUNTED_KIND[name]
    found = _COUNT_BLOCK.search(statement)
    if found is None:  # pragma: no cover
        raise RuntimeError(f"{name} no longer carries its two count CTEs where the seam expects")
    key, col, size, length = found.group(1), found.group(2), found.group(3), found.group(4)
    stored = _STORED_COUNTS.format(key=key, col=col, size=size, length=length, kind=kind)
    return statement.replace(found.group(0), stored, 1)


def _filtered(head: str, rest: str, where: str) -> str:
    return head + "\n     AND (" + where + ")\n" + rest


def _position_in(live: str, stored: str, where: str, rows: str = _NOTHING) -> str:
    if not _narrowed(where):
        return _row_narrowed(stored, rows)
    head, rest = _cut(live, "a wall's position")
    return _row_narrowed(_filtered(head, rest, where), rows)


_PICKED = re.compile(r"\(" + re.escape(PREDICATES["assets"]).replace(r"\{\}", r"(:p\d+)") + r"\)")


def _picked(statement: str, link: str, where: str) -> str:
    found = _PICKED.fullmatch(where)
    if found is None:
        return statement
    alias = link.split()[-1]
    picked = (
        f"FROM (SELECT DISTINCT value FROM json_each({found.group(1)})) pick"  # noqa: S608
        f" CROSS JOIN {link} ON {alias}.asset_id = pick.value"
    )
    return _one_seam(statement, link, "FROM " + link + "\n", picked + "\n")


_ROW_AT = "\n   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.\n"


def _row_narrowed(statement: str, rows: str) -> str:
    if not _narrowed(rows):
        return statement
    found = statement.count(_ROW_AT)
    if found != 1:  # pragma: no cover
        raise RuntimeError(f"a wall has {found} row seams, expected exactly one")
    return statement.replace(_ROW_AT, "\n   AND (" + rows + ")\n", 1)


def _one_seam(statement: str, name: str, seam: str, replacement: str, *, expected: int = 1) -> str:
    found = statement.count(seam)
    if found != expected:  # pragma: no cover
        raise RuntimeError(f"{name} has {found} copies of a by-id seam, expected {expected}")
    return statement.replace(seam, replacement)


def one_row(stored: str, name: str, kind: str, row: str, key: str) -> PointRead:
    text = _one_seam(stored, name, f"(:{key} IS NULL OR {row}.id = :{key})", f"{row}.id = :{key}")
    return point_read(f"access.{kind}_by_id", text)


def _narrowed(where: str) -> bool:
    return " ".join(where.split()) != _NOTHING


_STORED_TOTAL = splice(
    """(CASE WHEN :list_empty = 1 THEN (SELECT COUNT(*) FROM {table})
       ELSE COALESCE((SELECT CASE WHEN :reveal = 1 THEN wt.permitted ELSE wt.shown END
                        FROM {{TOTAL}} wt
                       WHERE wt.user_id = :viewer AND wt.kind = '{kind}'), 0) END
     - CASE WHEN :reveal_named = 1 OR NOT EXISTS (SELECT 1 FROM {state} hx
                                                   WHERE hx.user_id = :viewer AND hx.hidden = 1)
       THEN 0 ELSE (SELECT COUNT(*) FROM ({hidden}) hx JOIN {table} he ON he.id = hx.id
                     WHERE :list_empty = 1 OR EXISTS (SELECT 1 FROM {{KEPT}} hn
                       WHERE hn.user_id = :viewer AND hn.kind = '{kind}' AND hn.object_id = hx.id
                         AND hn.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE hn.concealed END > 0))
       END)""",
    TOTAL=kept_counts(CountsOf.WALL, "permitted", "shown", reader=":viewer", kind="'{kind}'"),
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'{kind}'", object_id="hx.id"),
)

_WINDOW_TOTAL = "COUNT(*) OVER ()"


_HIDDEN_BY = "SELECT {column} AS id FROM {state} WHERE user_id = :viewer AND hidden = 1"


def hidden_by(state: str, column: str) -> str:
    return _HIDDEN_BY.format(state=state, column=column)


HIDDEN_SITES = (
    "SELECT DISTINCT reach.site_id AS id FROM site_user_state hl"  # noqa: S608
    " JOIN (" + SITE_REACH + ") reach ON reach.ancestor_id = hl.site_id"
    " WHERE hl.user_id = :viewer AND hl.hidden = 1"
)


_LESS_GOING = splice(
    """
     - (SELECT COUNT(*) FROM ({going}) gx JOIN {table} ge ON ge.id = gx.id
         WHERE (:reveal_named = 1 OR gx.id NOT IN ({hidden}))
           AND (:list_empty = 1 OR EXISTS (SELECT 1 FROM {{KEPT}} gn
             WHERE gn.user_id = :viewer AND gn.kind = '{kind}' AND gn.object_id = gx.id
               AND gn.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE gn.concealed END > 0)))""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'{kind}'", object_id="gx.id"),
)


def less_going(kind: str, table: str, hidden: str) -> str:
    return _LESS_GOING.format(going=going(f"'{kind}'"), table=table, kind=kind, hidden=hidden)


def plain_total(
    stored: str, name: str, kind: str, table: str, hidden: str, state: str, adjust: str = ""
) -> str:
    total = _STORED_TOTAL.format(table=table, kind=kind, hidden=hidden, state=state)
    return _one_seam(stored, name, _WINDOW_TOTAL, f"({total}{adjust})" if adjust else total)


def plain_order(params: dict[str, object], *scoping: str) -> str | None:
    if params["prefix"] != "" or any(params[key] is not None for key in scoping):
        return None
    return str(params["entity_sort"])


_ONE_ORDERS = re.compile(
    r"CASE :entity_sort WHEN '(\w+)' THEN (.*) END( (?:ASC|DESC)(?: NULLS (?:LAST|FIRST))?)", re.S
)


def _terms(order: str) -> list[str]:
    body = "\n".join(line for line in order.split("\n") if not line.strip().startswith("--"))
    terms, depth, term = [], 0, ""
    for char in body.split("ORDER BY", 1)[1]:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            terms.append(" ".join(term.split()))
            term = ""
        else:
            term += char
    return [*terms, " ".join(term.split())]


def ordered(statement: str, name: str) -> dict[str, str]:
    cut = _wall(statement, name)
    forms = {}
    for sort in SONG_SORT_KEYS:
        kept = []
        for term in _terms(cut.order):
            one = _ONE_ORDERS.fullmatch(term)
            if one is None and term.startswith("CASE :entity_sort"):  # pragma: no cover
                raise RuntimeError(f"{name} has an order term this cannot read: {term[:60]}")
            if one is None:
                kept.append(term)
            elif one.group(1) == sort:
                kept.append(one.group(2) + one.group(3))
        order = "\n ORDER BY " + ",\n          ".join(kept)
        forms[sort] = statement.replace(_ORDER_AT + cut.order, _ORDER_AT + order, 1)
    return forms
