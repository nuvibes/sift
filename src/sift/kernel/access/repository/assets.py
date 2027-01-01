# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import wraps
from typing import Any, cast

from sift.kernel.access.constraints import SEES_EVERY_FILE
from sift.kernel.access.default_covers import ART_MARKS
from sift.kernel.access.filter_parts import from_theirs
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_facets import ADMIN_FACETS as ADMIN_FACETS
from sift.kernel.access.repository.asset_facets import FACET_HAS, FACET_PRESENCE
from sift.kernel.access.repository.asset_facets import FACET_LABELS as FACET_LABELS
from sift.kernel.access.repository.asset_facets import FACETS as FACETS
from sift.kernel.access.repository.asset_facets import FACETS_RENAMED as FACETS_RENAMED
from sift.kernel.access.repository.asset_facets import concealed_value as concealed_value
from sift.kernel.access.repository.asset_orders import _ORDER_TAILS as _ORDER_TAILS
from sift.kernel.access.repository.asset_orders import (
    _SEEK_CLOSE,
    _SEEK_OPEN,
    THEIR_DRIVES,
    THEIR_WALKS,
    order_tail,
    outer_order,
)
from sift.kernel.access.repository.asset_orders import DEFAULT_SORT as DEFAULT_SORT
from sift.kernel.access.repository.asset_orders import KEYED_FIRST as KEYED_FIRST
from sift.kernel.access.repository.asset_orders import MINE_ORDERED as MINE_ORDERED
from sift.kernel.access.repository.asset_orders import ORDER_DRIVES as ORDER_DRIVES
from sift.kernel.access.repository.asset_orders import ORDER_INDEXES as ORDER_INDEXES
from sift.kernel.access.repository.asset_orders import RELEVANCE as RELEVANCE
from sift.kernel.access.repository.asset_orders import SEEKABLE_SORTS as SEEKABLE_SORTS
from sift.kernel.access.repository.asset_orders import SHUFFLE_MODULUS as SHUFFLE_MODULUS
from sift.kernel.access.repository.asset_orders import SIMILARITY as SIMILARITY
from sift.kernel.access.repository.asset_orders import SORT_KEYS as SORT_KEYS
from sift.kernel.access.repository.asset_orders import library_of_width as library_of_width
from sift.kernel.access.repository.asset_orders import seek_anchor as seek_anchor
from sift.kernel.access.repository.asset_orders import seek_sides as seek_sides
from sift.kernel.access.repository.asset_orders import shuffle_binds as shuffle_binds
from sift.kernel.access.repository.asset_orders import shuffle_bits as shuffle_bits
from sift.kernel.access.repository.asset_orders import shuffle_of as shuffle_of
from sift.kernel.access.repository.their_facets import THEIR_FACETS
from sift.kernel.access.sites import concealed_from_above
from sift.kernel.access.visibility import WAITING_FACES_KIND
from sift.kernel.access.visibility_verdict import ANY_COPY_MISSING, CONCEALED_BY_THIS_FILE
from sift.kernel.db import HeldRead, point_read
from sift.kernel.sql_splice import splice

_VISIBLE_ASSETS_HEAD = splice(
    """
WITH RECURSIVE
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
relevance(asset_id, score) AS (
  SELECT assets_fts.asset_id, bm25(assets_fts)
    FROM users u CROSS JOIN json_each(:text_rank) rank
    JOIN assets_fts ON assets_fts MATCH rank.value
   WHERE {{SEES_EVERY_FILE}}
),
semantic(asset_id, score) AS (
  SELECT json_extract(near.value, '$[0]'), json_extract(near.value, '$[1]')
    FROM json_each(:semantic_rank) near
)
SELECT a.*,
       {{ANY_COPY_MISSING}} AS unreachable,
       v.concealed AS concealed,
       {{CONCEALED_BY_THIS_FILE}} AS concealed_here,
       EXISTS (SELECT 1 FROM derivatives d
                WHERE d.asset_id = a.id AND d.kind = 'thumb') AS has_thumb,
       (SELECT v.reason FROM file_verdicts v
         WHERE v.asset_id = a.id AND v.product = 'thumbnails' AND v.transient = 0)
         AS picture_verdict,
       (SELECT v.code FROM file_verdicts v
         WHERE v.asset_id = a.id AND v.product = 'thumbnails' AND v.transient = 0)
         AS picture_verdict_code,
       {{ART_MARKS}} AS art_marks,
       COALESCE(mine.pinned, 0) AS pinned,
       COUNT(*) OVER () AS total_count
  FROM assets a
  JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer
  LEFT JOIN relevance     rl ON rl.asset_id = a.id
  LEFT JOIN semantic      sm ON sm.asset_id = a.id
  LEFT JOIN asset_user_state mine ON mine.asset_id = a.id AND mine.user_id = :viewer
 WHERE (:asset_id IS NULL OR a.id = :asset_id)
   AND (:tag_id IS NULL
        OR EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = a.id AND t.tag_id = :tag_id))
   AND (:collection_id IS NULL
        OR EXISTS (SELECT 1 FROM collection_items ci
                    WHERE ci.asset_id = a.id AND ci.collection_id = :collection_id))
   AND (
""",
    ANY_COPY_MISSING=ANY_COPY_MISSING,
    CONCEALED_BY_THIS_FILE=CONCEALED_BY_THIS_FILE,
    SEES_EVERY_FILE=SEES_EVERY_FILE,
    ART_MARKS=ART_MARKS.format(asset="a.id"),
)

_VISIBLE_ASSETS_ACCESS = """)
   AND (:reveal = 1 OR v.concealed = 0)
   AND (:hidden_only = 0 OR v.concealed = 1)
 -- What stands in front of the sort: the pin, then a photo set's own order. Neither asked, every
 ORDER BY
          CASE WHEN :pinned_first = 1 THEN COALESCE(mine.pinned, 0) ELSE 0 END DESC,
          CASE WHEN :photo_set_id IS NULL THEN NULL ELSE
            (SELECT psi.position FROM photo_set_items psi
              WHERE psi.photo_set_id = :photo_set_id AND psi.asset_id = a.id) END ASC NULLS LAST,
"""

_PAGE_TAIL = "\n LIMIT :limit OFFSET :offset\n"

_TOTAL_COLUMN = ",\n       COUNT(*) OVER () AS total_count"

if _VISIBLE_ASSETS_HEAD.count(_TOTAL_COLUMN) != 1:  # pragma: no cover
    raise RuntimeError("the visible-assets statement no longer carries one window count")

_COLUMNS_AT = "\nSELECT a.*,"
_FROM_AT = "\n  FROM assets a"
_WHERE_AT = "\n WHERE (:asset_id IS NULL OR a.id = :asset_id)"
_ORDER_AT = "\n -- What stands in front of the sort"

_CTES, _after_ctes = _VISIBLE_ASSETS_HEAD.split(_COLUMNS_AT, 1)
_COLUMNS, _after_columns = _after_ctes.split(_FROM_AT, 1)
_JOINS, _WHERE_OPEN = _after_columns.split(_WHERE_AT, 1)
_CONDITIONS, _ARRANGED_ORDER = _VISIBLE_ASSETS_ACCESS.split(_ORDER_AT, 1)

if (
    _CTES + _COLUMNS_AT + _COLUMNS + _FROM_AT + _JOINS + _WHERE_AT + _WHERE_OPEN
    != _VISIBLE_ASSETS_HEAD
    or _CONDITIONS + _ORDER_AT + _ARRANGED_ORDER != _VISIBLE_ASSETS_ACCESS
):  # pragma: no cover
    raise RuntimeError("the visible-assets statement no longer splits where the facet read cuts it")

RANKED_LIST = "json_each(:word_ranked)"

_RELEVANCE_AT = "relevance(asset_id, score) AS ("
_RELEVANCE_BY_INDEX = _CTES[
    _CTES.index(_RELEVANCE_AT) : _CTES.index("\n),", _CTES.index(_RELEVANCE_AT))
]
_RELEVANCE_BY_LIST = (
    _RELEVANCE_AT + f"\n  SELECT ranked.value, ranked.key FROM {RANKED_LIST} ranked"  # noqa: S608
)


def _by_its_list(statement: str) -> str:
    return statement.replace(_RELEVANCE_BY_INDEX, _RELEVANCE_BY_LIST)


def ranked_by_its_list[**Asked, Built: str | HeldRead](
    build: Callable[Asked, Built],
) -> Callable[Asked, Built]:

    @wraps(build)
    def built(*args: Asked.args, **kwargs: Asked.kwargs) -> Built:
        one: Any = build(*args, **kwargs)
        if isinstance(one, HeldRead):
            if RANKED_LIST in one.select:
                one = replace(one, given=_by_its_list(one.given), read=_by_its_list(one.read))
        elif RANKED_LIST in one:
            one = _by_its_list(one)
        return cast(Built, one)

    return built


_POINT_WHERE_AT = "\n WHERE a.id = :asset_id"

# quirk: SQLite honours CROSS JOIN as an order to walk the left table first
_VERDICT_JOIN = "\n  JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer"

if _JOINS.count(_VERDICT_JOIN) != 1:  # pragma: no cover
    raise RuntimeError(
        "the visible-assets statement no longer joins the verdict where the page expects"
    )

_RANKED_JOINS = (
    "\n  LEFT JOIN relevance     rl ON rl.asset_id = a.id"
    "\n  LEFT JOIN semantic      sm ON sm.asset_id = a.id"
)

if _JOINS.count(_RANKED_JOINS) != 1:  # pragma: no cover
    raise RuntimeError("the visible-assets statement no longer joins the rankings in one place")

_COUNTED_JOINS = _JOINS.replace(_RANKED_JOINS, "")

DRIVE_LIBRARY = "library"
DRIVE_VERDICT = "verdict"

LIBRARY_WALK_PINNED = " AND likelihood(COALESCE(a.added_at, 0) = COALESCE(a.added_at, 0), 0.0001)"

_DRIVES = {
    DRIVE_LIBRARY: (
        _FROM_AT,
        _JOINS.replace(
            _VERDICT_JOIN,
            "\n  CROSS JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer"
            + LIBRARY_WALK_PINNED,
        ),
    ),
    DRIVE_VERDICT: (
        "\n  FROM viewer_assets v",
        _JOINS.replace(
            _VERDICT_JOIN,
            "\n  CROSS JOIN assets a ON a.id = v.asset_id AND v.user_id = :viewer"
            + LIBRARY_WALK_PINNED,
        ),
    ),
}

DRIVE_CONCEALED = "concealed"

_DRIVES[DRIVE_CONCEALED] = (
    "\n  FROM viewer_assets v INDEXED BY ix_viewer_assets_concealed",
    _JOINS.replace(
        _VERDICT_JOIN,
        "\n  CROSS JOIN assets a ON a.id = v.asset_id AND v.user_id = :viewer AND v.concealed = 1"
        + LIBRARY_WALK_PINNED,
    ),
)


_MINE_JOIN = (
    "\n  LEFT JOIN asset_user_state mine ON mine.asset_id = a.id AND mine.user_id = :viewer"
)

if _JOINS.count(_MINE_JOIN) != 1:  # pragma: no cover
    raise RuntimeError("the visible-assets statement no longer joins the viewer's row in one place")

_DRIVES.update(
    {
        "mine:" + sort: (
            "\n  FROM asset_user_state mine",
            _JOINS.replace(_MINE_JOIN, "").replace(
                _VERDICT_JOIN,
                "\n  CROSS JOIN assets a ON a.id = mine.asset_id AND mine.user_id = :viewer AND "
                + keyed
                + "\n  CROSS JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer",
            ),
        )
        for sort, (_, keyed) in MINE_ORDERED.items()
    }
)

_DRIVES["edits:edited"] = (
    "\n  FROM asset_edits e",
    _JOINS.replace(
        _VERDICT_JOIN,
        "\n  CROSS JOIN assets a ON a.id = e.asset_id"
        "\n  CROSS JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer",
    ),
)

_DRIVES.update(
    {
        drive: (
            "\n  FROM viewer_order_keys k INDEXED BY " + index,
            _JOINS.replace(
                _VERDICT_JOIN,
                "\n  CROSS JOIN assets a ON a.id = k.asset_id AND k.user_id = :viewer"
                + keyed
                + "\n  CROSS JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer",
            ),
        )
        for drive, (index, keyed) in THEIR_DRIVES.items()
    }
)


def drive_for(permitted: int, library: int) -> str:
    return DRIVE_VERDICT if permitted * permitted < 25 * max(library, 1) else DRIVE_LIBRARY


def hidden_drive_for(shown: int, library: int) -> str:
    return DRIVE_CONCEALED if drive_for(shown, library) == DRIVE_VERDICT else DRIVE_LIBRARY


_ORDERING = _ORDER_AT + _ARRANGED_ORDER


def _ordered_by(sort: str, *, arranged: bool = True) -> str:
    tail = order_tail(sort)
    return (_ORDERING + tail) if arranged else "\n ORDER BY\n" + tail


_THEIR_FILES = (
    "\n  FROM json_each('[0]') lead CROSS JOIN viewer_assets v",
    _DRIVES[DRIVE_VERDICT][1].replace(_RANKED_JOINS, "").replace(LIBRARY_WALK_PINNED, ""),
)


def _from_the_file(joins: str) -> str:
    return joins.replace("\n  JOIN ", "\n  CROSS JOIN ")


def facet_query(
    where: str,
    *,
    joins: str,
    value: str,
    label: str = "",
    extra: str = "",
    start: str = "",
    theirs: bool = False,
) -> str:
    from_at, counted = (start or _FROM_AT), _COUNTED_JOINS
    if theirs and not start:
        (from_at, counted), joins = _THEIR_FILES, from_theirs(joins)
        extra = concealed_from_above(extra)
    return (
        _CTES
        + "\nSELECT "
        + value
        + " AS facet_value, COUNT(DISTINCT a.id) AS files"
        + ((", " + label + " AS facet_label") if label else "")
        + from_at
        + counted
        + joins
        + _WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
        + extra
        # quirk: Older SQLite refuses a HAVING over an output alias
        + "\n   AND ("
        + value
        + ") IS NOT NULL AND ("
        + value
        + ") <> ''"
        + "\n GROUP BY facet_value"
        + (", facet_label" if label else "")
        + "\n ORDER BY files DESC, facet_value ASC"
        + "\n LIMIT :limit"
    )


_FILE_COLUMN = re.compile(r"\ba\.(\w+)")
_VERDICT_COLUMN = re.compile(r"\bv\.")


def _reads_kept_only(*parts: str) -> bool:
    return not _VERDICT_COLUMN.search(" ".join(parts))


def kept_columns(arms: Sequence[tuple[str, str, str, str]]) -> tuple[str, ...]:
    read = {
        column
        for arm in arms
        if _reads_kept_only(*arm)
        for column in _FILE_COLUMN.findall(" ".join(arm))
    }
    return ("id", *sorted(read - {"id"}))


KEPT_TABLE = kept_columns(
    [
        (joins, value, FACET_LABELS.get(facet, ""), concealed_value(facet))
        for facets in (FACETS, THEIR_FACETS)
        for facet, (joins, value) in facets.items()
    ]
    + [("", "", "", has) for has in FACET_HAS.values()]
    + [("", "", "", kept) for _, kept in FACET_PRESENCE.values()]
)


def _counts_rows(joins: str, value: str, label: str, extra: str) -> bool:
    return not joins and _reads_kept_only(value, label, extra)


def _kept_arm(joins: str, extra: str, theirs: bool = False) -> str:
    if theirs:
        return "\n  FROM kept a" + from_theirs(joins) + "\n WHERE 1" + concealed_from_above(extra)
    return "\n  FROM kept a" + _from_the_file(joins) + "\n WHERE 1" + extra


_THEIR_KEPT_JOINS = _COUNTED_JOINS.replace(_VERDICT_JOIN, "\n  CROSS" + _VERDICT_JOIN[2:])


def _rejoined_arm(joins: str, extra: str, theirs: bool = False) -> str:
    return (
        "\n  FROM kept CROSS JOIN assets a ON a.id = kept.id"
        + (_THEIR_KEPT_JOINS + from_theirs(joins) if theirs else _COUNTED_JOINS + joins)
        + _WHERE_AT
        + _WHERE_OPEN
        + "1"
        + _CONDITIONS
        + (concealed_from_above(extra) if theirs else extra)
    )


def facet_columns_query(
    where: str,
    arms: Sequence[tuple[str, str, str, str]],
    *,
    total: bool = False,
    theirs: bool = False,
    also: str = "",
) -> HeldRead:
    columns = kept_columns(arms)
    from_at, counted = _THEIR_FILES if theirs else (_FROM_AT, _COUNTED_JOINS)
    kept = (
        "\nSELECT "
        + ", ".join("a." + column for column in columns)
        + from_at
        + counted
        + _WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
    )
    read = [
        f"\nSELECT * FROM (SELECT :column_{n} AS facet_key, "
        + value
        + " AS facet_value, "
        + ("COUNT(*)" if _counts_rows(joins, value, label, extra) else "COUNT(DISTINCT a.id)")
        + " AS files, "
        + (label or "NULL")
        + " AS facet_label"
        + (
            _kept_arm(joins, extra, theirs)
            if _reads_kept_only(joins, value, label, extra)
            else _rejoined_arm(joins, extra, theirs)
        )
        + "\n   AND ("
        + value
        + ") IS NOT NULL AND ("
        + value
        + ") <> ''"
        + "\n GROUP BY facet_value"
        + (", facet_label" if label else "")
        + "\n ORDER BY files DESC, facet_value ASC"
        + "\n LIMIT :limit)"
        for n, (joins, value, label, extra) in enumerate(arms)
    ]
    if total:
        read.append(
            f"\nSELECT :column_{len(arms)} AS facet_key, NULL AS facet_value,"
            " COUNT(*) AS files, NULL AS facet_label FROM kept"
        )
    if also:
        read.append(also)
    return HeldRead("kept", KEPT_TABLE, columns, _CTES, kept, "\nUNION ALL".join(read))


_INDEX_ORDERED = SEEKABLE_SORTS - {"random"}

_ID_ORDERED = frozenset({"id_desc", "id_asc"})

_PAGED_IDS = "a.id IN (SELECT paged_id FROM paged)"

_MERGED_RANKINGS = (
    "\nUNION ALL SELECT asset_id, 0, NULL, score, NULL FROM relevance"
    "\nUNION ALL SELECT asset_id, 0, NULL, NULL, score FROM semantic"
)

_FROM_PAGED = "\n  FROM paged pg\n  CROSS JOIN assets a ON a.id = pg.paged_id"

KEPT_FILES_TABLE = ("id", "added_at", "shown_bytes", "score")
KEPT_FILES_READ = (
    "\nSELECT a.id, a.added_at,"
    " CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END"
)

KEPT_TOTAL = ("kept_count", "kept_bytes")
_KEPT_TOTALS = (
    ",\n       (SELECT COUNT(*) FROM kept_files) AS kept_count,"
    "\n       (SELECT COALESCE(SUM(shown_bytes), 0) FROM kept_files) AS kept_bytes"
)


def _rescored(sort: str, scores: tuple[str, str], added: str, ident: str) -> str:
    tail = _ORDER_TAILS[sort]
    olds = ("rl.score", "sm.score", "a.added_at", "a.id")
    for old, new in zip(olds, (*scores, added, ident), strict=True):
        tail = tail.replace(old, new)
    left = re.findall(r"\b(?:rl|sm|a)\.\w+", tail)
    if set(left) - {added, ident}:  # pragma: no cover
        raise RuntimeError(f"the {sort} order reads a column its ranked page does not carry")
    return tail


_MERGED_ORDERS = {
    sort: (
        _rescored(
            sort,
            ("MIN(merged.rl_score)", "MIN(merged.sm_score)"),
            "MAX(merged.added_at)",
            "merged.id",
        ),
        _rescored(sort, ("pg.rl_score", "pg.sm_score"), "a.added_at", "a.id"),
    )
    for sort in (RELEVANCE, SIMILARITY)
}


def _sorts_ids_first(sort: str, *, arranged: bool) -> bool:
    return arranged or sort not in _INDEX_ORDERED | THEIR_WALKS


def in_one_statement[**Asked](build: Callable[Asked, str | HeldRead]) -> Callable[Asked, str]:

    @wraps(build)
    def built(*args: Asked.args, **kwargs: Asked.kwargs) -> str:
        page = build(*args, **kwargs)
        return page.sql if isinstance(page, HeldRead) else page

    return built


@ranked_by_its_list
def page_query(
    sort: str,
    where: str,
    *,
    arranged: bool = True,
    counted: bool = True,
    drive: str = DRIVE_LIBRARY,
    continued: bool = False,
    outer: str | None = None,
    narrowed: bool = False,
    members: bool = False,
) -> str | HeldRead:
    columns = _COLUMNS if counted else _COLUMNS.replace(_TOTAL_COLUMN, "")
    from_at, joins = _DRIVES[drive]
    if narrowed and not (members or arranged or counted) and drive == DRIVE_LIBRARY:
        index = ORDER_INDEXES.get(sort)
        from_at = from_at if index is None else from_at + " INDEXED BY " + index
    narrowing = where + _SEEK_OPEN + seek_sides(sort)[0] + _SEEK_CLOSE if continued else where
    ordered = _ordered_by(sort, arranged=arranged)
    tail = _WHERE_AT + _WHERE_OPEN + narrowing + _CONDITIONS + ordered + _PAGE_TAIL
    if counted or not (narrowed or _sorts_ids_first(sort, arranged=arranged)):
        return _CTES + _COLUMNS_AT + columns + from_at + joins + tail
    again = "1" if narrowed or outer is None else outer
    if sort in _MERGED_ORDERS and not arranged:
        kept = from_at + joins.replace(_RANKED_JOINS, "") + _WHERE_AT + _WHERE_OPEN + narrowing
        return _ranked_page(sort, KEPT_FILES_READ + kept + _CONDITIONS, columns, again)
    walked = from_at + (
        joins.replace(LIBRARY_WALK_PINNED, "")
        if sort in _MERGED_ORDERS
        else joins.replace(_RANKED_JOINS, "")
    )
    walked += tail
    return (
        _CTES
        + ",\npaged(paged_id) AS (\nSELECT a.id"
        + walked
        + ")"
        + _COLUMNS_AT
        + columns
        + _FROM_AT
        + _JOINS
        + _WHERE_AT
        + _WHERE_OPEN
        + again
        + _SEEK_OPEN
        + _PAGED_IDS
        + _SEEK_CLOSE
        + _CONDITIONS
        + _ordered_by(outer_order(sort), arranged=arranged)
    )


assets_query = in_one_statement(page_query)


def _ranked_page(sort: str, kept: str, columns: str, again: str) -> HeldRead:
    merged = _MERGED_ORDERS[sort][0]
    return _page_off_scores(
        sort,
        kept,
        ",\npaged(paged_id, rl_score, sm_score) AS (\nSELECT merged.id,"
        " MIN(merged.rl_score), MIN(merged.sm_score) FROM ("
        + "\nSELECT id, 1 AS kept, added_at, NULL AS rl_score, NULL AS sm_score FROM kept_files"
        + _MERGED_RANKINGS
        + "\n) merged\n GROUP BY merged.id HAVING MAX(merged.kept) = 1\n ORDER BY\n"
        + merged
        + _PAGE_TAIL
        + ")",
        columns + _KEPT_TOTALS,
        again,
        given=_CTES,
        held=KEPT_FILES_TABLE[:3],
    )


_BY_THEIR_SCORES = _rescored(RELEVANCE, ("score", "NULL"), "added_at", "id")


def scored_page(kept: str, *, totals: bool, given: str = _CTES) -> str | HeldRead:
    paged = (
        ",\npaged(paged_id, rl_score, sm_score) AS (\nSELECT id, score, NULL FROM kept_files"
        "\n ORDER BY\n" + _BY_THEIR_SCORES + _PAGE_TAIL + ")"
    )
    columns = _COLUMNS.replace(_TOTAL_COLUMN, "") + (_KEPT_TOTALS if totals else "")
    held = KEPT_FILES_TABLE
    page = _page_off_scores(RELEVANCE, kept, paged, columns, "1", given=given, held=held)
    return page if totals else page.sql


def _page_off_scores(
    sort: str, kept: str, paged: str, columns: str, again: str, *, given: str, held: tuple[str, ...]
) -> HeldRead:
    read = (
        given
        + paged
        + _COLUMNS_AT
        + columns
        + _FROM_PAGED
        + _JOINS.replace(_RANKED_JOINS, "")
        + _WHERE_AT
        + _WHERE_OPEN
        + again
        + _CONDITIONS
        + "\n ORDER BY\n"
        + _MERGED_ORDERS[sort][1]
    )
    return HeldRead("kept_files", KEPT_FILES_TABLE, held, given, kept, read)


def assets_count_query(where: str, drive: str | None = None, *, theirs: bool = False) -> str:
    return (
        _CTES
        + "\nSELECT COUNT(*) AS total_count,"
        + "\n       COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0"
        + "\n                         THEN a.size_bytes END), 0) AS total_bytes"
        + _counted_rows(where, drive, theirs=theirs)
    )


def assets_reach_query(where: str, *, theirs: bool = False) -> str:
    return (
        _CTES
        + "\nSELECT COUNT(*) AS reached FROM (SELECT 1"
        + _counted_rows(where, None, theirs=theirs)
        + "\n LIMIT :most)"
    )


def _counted_rows(where: str, drive: str | None, *, theirs: bool) -> str:
    from_at, joins = (_FROM_AT, _JOINS) if drive is None else _DRIVES[drive]
    if theirs:
        from_at, joins = _THEIR_FILES
    joins = joins.replace(_RANKED_JOINS, "")
    if "mine." not in where:
        joins = joins.replace(_MINE_JOIN, "")
    return from_at + joins + _WHERE_AT + _WHERE_OPEN + where + _CONDITIONS


def point_query(where: str) -> str:
    return (
        _CTES
        + _COLUMNS_AT
        + _COLUMNS
        + _FROM_AT
        + _JOINS
        + _POINT_WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
    )


_NEWEST_FILED_FROM = (
    "\n  FROM asset_usernames filed"
    "\n  CROSS JOIN assets a ON a.id = filed.asset_id AND filed.username_id = n.value"
)
_NEWEST_FILED_JOINS = _COUNTED_JOINS.replace(_VERDICT_JOIN, "\n  CROSS" + _VERDICT_JOIN[2:])


def newest_filed_query(where: str) -> str:
    return (
        _CTES  # noqa: S608
        + "\nSELECT username_id, asset_id FROM ("
        + "\nSELECT n.value AS username_id, (SELECT a.id"
        + _NEWEST_FILED_FROM
        + _NEWEST_FILED_JOINS
        + _WHERE_AT
        + _WHERE_OPEN
        + where
        + _CONDITIONS
        + "\n ORDER BY filed.decided_at DESC, filed.asset_id DESC LIMIT 1) AS asset_id"
        + "\n  FROM json_each(:newest_of) n"
        + "\n) WHERE asset_id IS NOT NULL"
    )


_WAITING_FACES = "c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END"

_WAITING_PILES = splice(
    """
  FROM {{KEPT}} c
  JOIN face_piles fp ON fp.id = c.object_id AND fp.status = :pile_status
 WHERE c.user_id = :viewer AND c.kind = '{{KIND}}'
   AND {{FACES}} >= :pile_floor
   AND (:pile_ceiling = 0 OR {{FACES}} <= :pile_ceiling)""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'{{KIND}}'"),
    KIND=WAITING_FACES_KIND,
    FACES=_WAITING_FACES,
)

_WAITING_PILE_PAGE = splice(
    """
SELECT c.object_id AS pile_id,
       {{FACES}} AS visible,
       COUNT(*) OVER () AS total_count{{PILES}}
 ORDER BY fp.mostly_weak, visible DESC, pile_id
 LIMIT :limit OFFSET :offset
""",
    FACES=_WAITING_FACES,
    PILES=_WAITING_PILES,
)

_WAITING_PILE_POSITION = splice(
    """
SELECT position FROM (
SELECT c.object_id AS ranked_id,
       ROW_NUMBER() OVER (ORDER BY fp.mostly_weak, {{FACES}} DESC, c.object_id) AS position
       {{PILES}}
)
 WHERE ranked_id = :pile_id
""",
    FACES=_WAITING_FACES,
    PILES=_WAITING_PILES,
)


def waiting_pile_page_query() -> str:
    return _WAITING_PILE_PAGE


_WAITING_PILE_COUNT = "SELECT COUNT(*) AS total_count" + _WAITING_PILES


def waiting_pile_count_query() -> str:
    return _WAITING_PILE_COUNT


def waiting_pile_position_query() -> str:
    return _WAITING_PILE_POSITION


_LOCATIONS_OF_ASSET = "SELECT * FROM asset_locations WHERE asset_id = ? ORDER BY first_seen_at, id"

_PRESENT_LOCATIONS_OF_ASSETS = """
SELECT asset_id, rel_path FROM asset_locations
 WHERE asset_id IN (SELECT value FROM json_each(?)) AND status = 'present'
 ORDER BY first_seen_at, id
"""

_DERIVATIVE_OF_ASSET = point_read(
    "access.derivative_of_asset",
    """
SELECT * FROM derivatives
 WHERE asset_id = ? AND kind = ? AND params = ?
 ORDER BY id DESC
 LIMIT 1
""",
)

_BEST_DERIVATIVE_OF_ASSET = point_read(
    "access.best_derivative_of_asset",
    """
SELECT * FROM derivatives
 WHERE asset_id = ? AND kind = ?
 ORDER BY id DESC
 LIMIT 1
""",
)

_SET_ASSET_VAULT_MANY = """
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
SELECT value, :viewer, :hidden, :hidden_at, :now FROM json_each(:asset_ids)
WHERE :hidden <> COALESCE(
  (SELECT s.hidden FROM asset_user_state s WHERE s.asset_id = value AND s.user_id = :viewer), 0)
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = excluded.hidden, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
RETURNING asset_id
"""
