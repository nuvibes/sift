# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a wall of things is cut at checked seams: its order, its page, its position, its counts."""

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

#: What a wall of things may be ordered by, bound as a value, in the file grid's own words; the id
#: is a ULID minted in time order; `largest` counts files, `largest_total` bytes, `longest_total` time.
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

#: The Music wall's own order: by the first artist each song credits, A to Z, nobody last.
SONG_SORT_ARTIST = "artist"
SONG_SORT_KEYS: frozenset[str] = ENTITY_SORT_KEYS | {SONG_SORT_ARTIST}


#: Whether a row with nothing under it belongs on the wall: on an admin's plain wall, so it can be
#: edited; on a filtered wall, or anybody else's, never. The caller binds it.
LIST_EMPTY_ROWS = "list_empty"


def _entity_sort(sort: str) -> str:
    """The chosen order, or the ordinary one for an order this does not know."""
    return sort if sort in ENTITY_SORT_KEYS else ENTITY_SORT_SEEN


# The page, a row's position and the facet counts are one statement CUT, so a facet row returns the
# number it shows. Each marker occurs once; the alias is read out of the statement.
_SELECT_AT = "\nSELECT "
_FROM_AT = "\n  FROM "
_ORDER_AT = "\n -- The wall's chosen order"
_PAGE_AT = "\n LIMIT :limit OFFSET :offset\n"


@dataclass(frozen=True, slots=True)
class _Wall:
    """One entity statement in the pieces its readers put back together."""

    ctes: str
    columns: str
    source: str
    body: str
    order: str
    tail: str

    @property
    def from_at(self) -> str:
        """The FROM line, ready to have a facet's own joins written after it."""
        return _FROM_AT + self.source

    @property
    def alias(self) -> str:
        """What the final SELECT calls the thing the wall is a wall of."""
        return self.source.split()[1]


def _wall(statement: str, name: str) -> _Wall:
    """One statement cut at its four seams, each occurring once, proved by putting it back."""
    for marker in (_SELECT_AT, _FROM_AT, _ORDER_AT, _PAGE_AT):
        found = statement.count(marker)
        if found != 1:  # pragma: no cover (reaching this means a statement was edited)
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
    ) != statement:  # pragma: no cover (reaching this means the statement moved under a seam)
        raise RuntimeError(f"{name} no longer puts itself back together from its seams")
    return cut


def _position(wall: _Wall) -> str:
    """One wall reprojected to each row's place in the page's order; a concealed row has none."""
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


#: The columns a cover is drawn from, in the order `ShownCover` reads them.
COVER_COLUMNS = ("cover_asset_id", "cover_upload_id", "cover_at_ms", "cover_frame")

_LINE_COMMENT = re.compile(r"--[^\n]*")


def _columns_of(columns: str) -> dict[str, str]:
    """A projection's columns by the name each is given, comments dropped, split at the commas
    no parenthesis or CASE holds."""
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
    """A wall's read by ids reprojected to the row's id and its cover columns alone, in no order:
    the same rows the wall would show this viewer, each cover gated by the wall's own expression,
    without the counts, names and marks a card needs and a chip does not."""
    columns = _columns_of(_wall(statement, name).columns)
    missing = [one for one in COVER_COLUMNS if one not in columns]
    if missing:  # pragma: no cover (reaching this means a wall's projection was edited)
        raise RuntimeError(f"{name} no longer projects {', '.join(missing)}")
    return _ids_and(statement, name, *(f"{columns[one]} AS {one}" for one in COVER_COLUMNS))


def shown_by_ids(statement: str, name: str) -> str:
    """The same rows with nothing read but each one's id, for a caller that only asks which of
    its own ids this viewer may be shown."""
    return _ids_and(statement, name)


def _ids_and(statement: str, name: str, *picked: str) -> str:
    wall = _wall(statement, name)
    columns = ",\n       ".join((f"{wall.alias}.id AS id", *picked))
    return wall.ctes + _SELECT_AT + columns + wall.from_at + wall.body


#: A row only a file in the vault puts on a wall is a LOCKED TILE: every file under it this viewer
#: may see is held back (`viewer_entity_counts`), the vault is shut and placeholders are on. It
#: stays, since every card counts it, with its name and identifying columns withheld. `:by_id`
#: keeps the name on a read by id. Probed only with the vault shut: an AND stops at a false term.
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
    """The locked-tile rule for one wall: `kind` as the stored counts name it, `row` its alias."""
    return _LOCKED_TILE.format(kind=kind, row=row)


#: Anybody but an admin is matched only on what they may be shown, so hidden names cost nothing:
#: the walls test it inside a CASE, so no planner tries the name first.
_SHOWN = splice(
    "(:is_admin = 1 OR {row}.id IN (SELECT nm.object_id FROM {{KEPT}} nm"
    " WHERE nm.user_id = :viewer AND nm.kind = '{kind}' AND nm.permitted > 0))",
    KEPT=kept_counts(CountsOf.THING, "permitted", reader=":viewer", kind="'{kind}'"),
)


def shown(kind: str, row: str) -> str:
    """Where a typed name is tried: `kind` as the stored counts name it, `row` its alias."""
    return _SHOWN.format(kind=kind, row=row)


#: Whether a row carrying a tag itself is one of the tag's rows: the plain wall's rule for it (an
#: admin sees every row, anybody else one with a file they may see), so a tag names no other row.
_TAG_SHOWS = (
    "(:is_admin = 1 OR EXISTS (SELECT 1 FROM {{KEPT}} te"
    " WHERE te.user_id = :viewer AND te.kind = '{kind}' AND te.object_id = {row}"
    " AND te.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE te.concealed END > 0))"
)


def tag_shows(kind: str, row: str) -> str:
    """That rule for `kind`, `row` its id column."""
    kept = any_shown(kind, reader=":viewer")
    return splice(_TAG_SHOWS, KEPT=kept).format(kind=kind, row=row)


#: Its arm in a wall's membership test; `:own_tags` (`own_tags_of`) is NULL on every other wall.
_OWN_TAG = (
    "OR (:own_tags IS NOT NULL AND EXISTS (SELECT 1 FROM {table} ot"
    " WHERE ot.{column} = {row} AND ot.tag_id IN (SELECT value FROM json_each(:own_tags)))"
    " AND {shows})"
)


def carries_own_tag(table: str, column: str, kind: str, row: str) -> str:
    """That arm over the link `table` and its `column`."""
    return _OWN_TAG.format(table=table, column=column, row=row, shows=tag_shows(kind, row))


def only_values_of(asset_filter: AssetFilter, key: str) -> str | None:
    """What a filter names under `key` as a JSON array, when one such condition is all it is; else
    None, and the wall falls back to files, which can only show fewer rows."""
    node = asset_filter.where
    leaf = node.parts[0] if isinstance(node, AllOf) and len(node.parts) == 1 else node
    if not (isinstance(leaf, Where) and leaf.key == key and leaf.values):
        return None
    if asset_filter != AssetFilter(where=node):
        return None
    return json.dumps([str(one) for one in leaf.values])


def own_tags_of(asset_filter: AssetFilter) -> str | None:
    """The one tag a wall is narrowed to (`tag_shows`)."""
    return only_values_of(asset_filter, "tags")


# The filter seam narrows a wall to a set of files after every rule: it cannot widen it.
_FILTER_AT = "\n     -- The wall's own narrowing is spliced in here. See `_filtered`.\n"


def _cut(statement: str, name: str) -> tuple[str, str]:
    """A statement split at its one filter seam; a second seam fails the import."""
    found = statement.count(_FILTER_AT)
    if found != 1:  # pragma: no cover (reaching this means a statement was edited across the cut)
        raise RuntimeError(f"{name} has {found} filter seams, expected exactly one")
    head, rest = statement.split(_FILTER_AT, 1)
    return head, rest


#: What `AssetFilter.predicate()` writes for a wall that filters nothing, compared whitespace-folded.
_NOTHING = "1"

#: An unfiltered wall's counts, off `viewer_entity_counts`. A filtered wall counts live, since no
#: stored number knows a filter on files; unfiltered the two agree.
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

#: Which stored kind each wall counts; a Site's walks `lineage` as its statement does.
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
    """The same wall with its two count CTEs read off the stored counts."""
    kind = _COUNTED_KIND[name]
    found = _COUNT_BLOCK.search(statement)
    if found is None:  # pragma: no cover (an edit across the seam)
        raise RuntimeError(f"{name} no longer carries its two count CTEs where the seam expects")
    key, col, size, length = found.group(1), found.group(2), found.group(3), found.group(4)
    stored = _STORED_COUNTS.format(key=key, col=col, size=size, length=length, kind=kind)
    return statement.replace(found.group(0), stored, 1)


def _filtered(head: str, rest: str, where: str) -> str:
    """The two halves with a filter between them in a SECOND pair of parentheses, on a
    `WHERE 1 = 1`: the line between what was asked for and what may be shown is held twice."""
    return head + "\n     AND (" + where + ")\n" + rest


def _position_in(live: str, stored: str, where: str, rows: str = _NOTHING) -> str:
    """A position in the wall a page is taken from: off the stored counts until files narrow it,
    as the page is. Spliced after `_position`, since a filter may hold a seam's text of its own."""
    if not _narrowed(where):
        return _row_narrowed(stored, rows)
    head, rest = _cut(live, "a wall's position")
    return _row_narrowed(_filtered(head, rest, where), rows)


#: A filter of named files and nothing else (`related_filter(asset=...)`), its parameter caught.
_PICKED = re.compile(r"\(" + re.escape(PREDICATES["assets"]).replace(r"\{\}", r"(:p\d+)") + r"\)")


def _picked(statement: str, link: str, where: str) -> str:
    """The statement's narrowed count read from the files a filter of named files picks, each
    looked up in `link`'s index, where a planner told of few link rows walks the link table end
    to end in its own order instead. The filter still applies; any other leaves it as it is."""
    found = _PICKED.fullmatch(where)
    if found is None:
        return statement
    alias = link.split()[-1]
    # A generated parameter's name (`:p0`), never a value.
    picked = (
        f"FROM (SELECT DISTINCT value FROM json_each({found.group(1)})) pick"  # noqa: S608
        f" CROSS JOIN {link} ON {alias}.asset_id = pick.value"
    )
    return _one_seam(statement, link, "FROM " + link + "\n", picked + "\n")


#: The one line a ROW filter replaces: it filters the THINGS, where the filter seam filters their
#: files. One conjunct of fixed text, every value bound; a comment after `AND 1 = 1`.
_ROW_AT = "\n   -- The wall's own ROW narrowing is spliced in here. See `_row_narrowed`.\n"


def _row_narrowed(statement: str, rows: str) -> str:
    """The statement filtered to the rows asked for, or untouched when nothing filters."""
    if not _narrowed(rows):
        return statement
    found = statement.count(_ROW_AT)
    if found != 1:  # pragma: no cover (reaching this means a statement was edited across the cut)
        raise RuntimeError(f"a wall has {found} row seams, expected exactly one")
    return statement.replace(_ROW_AT, "\n   AND (" + rows + ")\n", 1)


def _one_seam(statement: str, name: str, seam: str, replacement: str, *, expected: int = 1) -> str:
    """`statement` with each copy of `seam` replaced, after checking there are `expected` of them."""
    found = statement.count(seam)
    if found != expected:  # pragma: no cover (reaching this means a statement was edited across it)
        raise RuntimeError(f"{name} has {found} copies of a by-id seam, expected {expected}")
    return statement.replace(seam, replacement)


def one_row(stored: str, name: str, kind: str, row: str, key: str) -> PointRead:
    """An unfiltered wall read for the one row `:key` names, declared a point read: the row is
    sought by its id, so the cost is one row's at any size."""
    text = _one_seam(stored, name, f"(:{key} IS NULL OR {row}.id = :{key})", f"{row}.id = :{key}")
    return point_read(f"access.{kind}_by_id", text)


def _narrowed(where: str) -> bool:
    """Whether a filter filters anything. The empty filter is the one word `1`."""
    return " ".join(where.split()) != _NOTHING


#: A plain wall's total off the stored totals rather than a window over every row: the whole table
#: on an admin's plain wall, else the things with a file this viewer may see, less the ones this
#: viewer hid where those are kept off. `{hidden}` selects the hidden ids, `{state}` holds the flag.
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
    """The ids this viewer hid themselves, off one state table's flag."""
    return _HIDDEN_BY.format(state=state, column=column)


#: The Sites this viewer has concealed: each one hidden and everything under it.
HIDDEN_SITES = (
    "SELECT DISTINCT reach.site_id AS id FROM site_user_state hl"  # noqa: S608
    " JOIN (" + SITE_REACH + ") reach ON reach.ancestor_id = hl.site_id"
    " WHERE hl.user_id = :viewer AND hl.hidden = 1"
)


#: What a wall's stored total counts and the wall leaves out while a merge runs: the ones going,
#: less any this viewer hid, which `_STORED_TOTAL` has taken off.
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
    """The `adjust` of a wall whose things can be merged away; `hidden` as `plain_total` has it."""
    return _LESS_GOING.format(going=going(f"'{kind}'"), table=table, kind=kind, hidden=hidden)


def plain_total(
    stored: str, name: str, kind: str, table: str, hidden: str, state: str, adjust: str = ""
) -> str:
    """The unfiltered wall with its total read off `viewer_wall_totals`: the form for a wall that
    nothing narrows (no filter, no typed word, no id), whose rows are exactly the counted ones,
    `adjust` added for any the wall keeps or drops beside the count."""
    total = _STORED_TOTAL.format(table=table, kind=kind, hidden=hidden, state=state)
    return _one_seam(stored, name, _WINDOW_TOTAL, f"({total}{adjust})" if adjust else total)


def plain_order(params: dict[str, object], *scoping: str) -> str | None:
    """The order a wall is asked in when its binds narrow nothing (no typed word and none of its
    scoping ids), or None when they narrow it."""
    if params["prefix"] != "" or any(params[key] is not None for key in scoping):
        return None
    return str(params["entity_sort"])


#: One term of a wall's order that only one order asks for, as `CASE` leaves it for the rest.
_ONE_ORDERS = re.compile(
    r"CASE :entity_sort WHEN '(\w+)' THEN (.*) END( (?:ASC|DESC)(?: NULLS (?:LAST|FIRST))?)", re.S
)


def _terms(order: str) -> list[str]:
    """The ORDER BY terms of a wall's order seam, comments dropped, split at its own commas."""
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
    """The statement once per order, its ORDER BY holding only the terms that order reads: every
    other `CASE :entity_sort` term is NULL on every row, so the rows come back in the same order
    without each row working out a dozen orders it was not asked for."""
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
