# SPDX-License-Identifier: AGPL-3.0-or-later
"""The statement that lists what a viewer may see, and the questions asked of it.

Who may see which file is a stored fact, one row per user and file in `viewer_assets` kept true
by the database (`sift.kernel.access.visibility`); every statement here joins it. There is ONE
statement: the grid, the one-file fetch, the count, the facets and a position are it cut at
checked seams, because an unauthorized read is served where two reads disagree about who may see
what. A cut that no longer puts the statement back together fails the import.
"""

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

# The statement: fixed text, the filter, then the concealment rules and the order. Only the
# filter varies.
_VISIBLE_ASSETS_HEAD = splice(
    """
WITH RECURSIVE
-- Each `in:` folder expanded to its subtree, one group per term. UNION, not UNION ALL, so a parent
-- loop runs out of new rows; a depth column would defeat that, hence a yes or no to descend.
in_scope(grp, folder_id) AS (
  SELECT g.key, v.value FROM json_each(:folder_ids_groups) g, json_each(g.value) v
  UNION
  SELECT s.grp, f.id FROM folders f JOIN in_scope s ON f.parent_id = s.folder_id
    WHERE :folder_depth_direct = 0
),
-- How well each file matches the words, for a viewer who sees every file: bm25 reads every match.
-- From `json_each`, empty when nothing was typed, as FTS5 refuses a NULL match.
relevance(asset_id, score) AS (
  SELECT assets_fts.asset_id, bm25(assets_fts)
    FROM users u CROSS JOIN json_each(:text_rank) rank
    JOIN assets_fts ON assets_fts MATCH rank.value
   WHERE {{SEES_EVERY_FILE}}
),
-- How near each file sat to what was typed, when a model was asked rather than the word index.
--
-- **This is a list of answers, not a question.** The nearest-neighbour lookup happens in the
-- feature that owns the vector index, before this statement runs, and its result arrives here as
-- pairs of an id and a distance. So nothing in the read that decides who may see what mentions
-- that index, the table type it lives in, or the syntax it is queried with, which is what makes
-- the thing underneath it replaceable without touching this file.
--
-- It narrows nothing. A search by meaning returns the same files the same query returns without
-- it, in a different order; every rule below still decides what may be seen, on the whole set.
-- Ordering by a model's opinion cannot reveal a file, only move one somebody could already see.
--
-- Driven from `json_each` for the same reason the ranking above is: over NULL it yields no rows,
-- so with nothing to order by every file scores NULL and ties, and the tie falls through.
semantic(asset_id, score) AS (
  SELECT json_extract(near.value, '$[0]'), json_extract(near.value, '$[1]')
    FROM json_each(:semantic_rank) near
)
SELECT a.*,
       -- Whether ANY copy of this file is where Sift last saw it.
       --
       -- Derivatives live beside the library rather than inside it, so a file whose bytes have
       -- gone keeps its thumbnail: it draws on the wall, opens, and reports a size and dimensions
       -- off this row. Without this, a deleted file would go on looking present until somebody
       -- opened it and got a torn-page glyph.
       --
       -- One subquery over the locations rather than a join, so an asset with four copies is still
       -- one row. `NOT EXISTS ... present` rather than counting: the question is whether there is
       -- one readable copy, and stopping at the first is the cheap way to ask it.
       {{ANY_COPY_MISSING}} AS unreachable,
       -- The vault's answer for this viewer, off the stored row: hidden itself, hidden by a folder
       -- or root above any copy, or hidden by something it belongs to.
       v.concealed AS concealed,
       -- Concealed BY THIS FILE, as against by something it is in or is of. The same split
       -- `shared_here` and `restricted_here` draw for the other axis, and it exists for the same
       -- reason: one is something you did and can undo where you are standing, the other is a
       -- consequence of something further up.
       --
       -- Without it a tile knows only THAT it is concealed, and the mark it draws would have to pick
       -- one fill for every case. Solid, in this app's own language, means "the switch is here", so
       -- every file concealed by a person or a folder would wear a badge asserting somebody had
       -- hidden that file, and pressing it would open a panel that immediately said otherwise.
       {{CONCEALED_BY_THIS_FILE}} AS concealed_here,
       -- Whether the still exists yet. The grid draws a tile the instant an asset is indexed, long
       -- before its thumbnail is built, so it needs to tell "the picture is on its way" from "there
       -- is no picture": one is a shimmer, the other is the empty-frame glyph. Without this the
       -- tile can only find out by requesting the address and watching it 404, which makes every
       -- not-yet-built thumbnail look like a broken one. The kind is filtered so a preview or sprite
       -- for an asset with no thumbnail does not read as one.
       EXISTS (SELECT 1 FROM derivatives d
                WHERE d.asset_id = a.id AND d.kind = 'thumb') AS has_thumb,
       -- Why there is no still, when the answer is "there never will be": the standing verdict
       -- the picture pass recorded. A tile with no still and no verdict is waiting; one with a
       -- verdict says the reason on hover rather than shimmering for ever.
       --
       -- Filed under 'thumbnails', the still's own product: each of the three pictures is a
       -- product with a verdict of its own. The code rides beside the reason because the code is
       -- what the words a person reads are chosen by (`failure_words.why_left_out`).
       (SELECT v.reason FROM file_verdicts v
         WHERE v.asset_id = a.id AND v.product = 'thumbnails' AND v.transient = 0)
         AS picture_verdict,
       (SELECT v.code FROM file_verdicts v
         WHERE v.asset_id = a.id AND v.product = 'thumbnails' AND v.transient = 0)
         AS picture_verdict_code,
       -- What this asset's generated pictures currently are, as one string. It is turned into the
       -- short token that goes on the end of every picture address for this asset, so a browser
       -- may keep them without asking (see `art_version`).
       --
       -- All of them together rather than one per kind, deliberately. Rebuilding a preview changes
       -- the address of the thumbnail beside it, which costs that one asset a re-fetch of pictures
       -- it already had; three separate tokens would cost three fields on every row of every grid,
       -- every wall and every search result, for an economy nobody could measure. A rebuild is rare
       -- and a grid row is not.
       --
       -- Ordered inside a subselect because `group_concat` has no ordering of its own: left to the
       -- order rows happen to come back in, the same three pictures could produce two different
       -- strings and an address would change for no reason.
       {{ART_MARKS}} AS art_marks,
       -- Kept at the top of this wall by the person asking, and by nobody else. The sixth opinion
       -- on `asset_user_state`, and the file half of the pin the five named kinds already carry.
       -- COALESCE because most files have no row here at all: an absent opinion is "not pinned".
       COALESCE(mine.pinned, 0) AS pinned,
       COUNT(*) OVER () AS total_count
  FROM assets a
  -- The stored verdict. An inner join: a file this viewer may not see has no row, and a file that
  -- is nowhere has no row for anybody. Everything about permission is in whether the row exists.
  JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer
  LEFT JOIN relevance     rl ON rl.asset_id = a.id
  LEFT JOIN semantic      sm ON sm.asset_id = a.id
  -- THIS VIEWER'S own opinion row, for the pin. One index seek on the primary key per row, and a
  -- LEFT join because most files have no row here: an inner one would return only the files
  -- somebody has already formed an opinion about, which is a fraction of any library.
  LEFT JOIN asset_user_state mine ON mine.asset_id = a.id AND mine.user_id = :viewer
 WHERE (:asset_id IS NULL OR a.id = :asset_id)
   -- Filtering by tag rides inside the statement rather than in front of it, so the page, the
   -- total and the permission check all narrow together. Applied outside, the count would describe
   -- the tag and the rows would describe the tag intersected with what this viewer may see, and
   -- the two would disagree on exactly the assets the filter exists to hide.
   AND (:tag_id IS NULL
        OR EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = a.id AND t.tag_id = :tag_id))
   -- Narrowing to one collection rides inside for the same reason narrowing to a tag does, and
   -- the count is the reason it matters here more: a collection is a thing somebody curated, so
   -- the difference between its size and what a viewer is shown of it is a number somebody would
   -- notice.
   AND (:collection_id IS NULL
        OR EXISTS (SELECT 1 FROM collection_items ci
                    WHERE ci.asset_id = a.id AND ci.collection_id = :collection_id))
   -- What a search narrowed to, applied here for the reason the two predicates above are applied
   -- here: inside the statement, so the page and the total describe the same set. A search that
   -- filtered afterwards would report a count of everything the term matched and show only the
   -- part this viewer may see, and the difference between those two numbers is a way to ask
   -- whether a named file exists without ever being shown it.
   --
   -- THIS IS THE ONE PART OF THIS STATEMENT THAT IS NOT FIXED TEXT. A filter is a tree now
   -- (all of these, any of these, not that), so its shape is decided per request and written by
   -- `AssetFilter.predicate`, which builds it only from conditions spelled out in full there and
   -- binds every value it carries. Nothing a person typed reaches the text.
   --
   -- The seam is the point, and the parentheses are what make it hold. Whatever comes back is ONE
   -- conjunct of the fixed AND chain below, so the concealment rules that follow are applied to
   -- whatever it left, and no arrangement of ORs inside it can reach outside it. A filter asks a
   -- question about an asset; it never answers who may see one. The permission answer is the join
   -- above, and nothing that builds a filter can reach that either.
   --
   -- These parentheses are the SECOND of two: the writer already wraps every group in its own, so
   -- removing either one alone changes nothing. That is deliberate rather than an oversight worth
   -- tidying: this is the line between a filter and a permission rule, and it is worth holding
   -- twice. The grouping WITHIN a filter is what the writer's own parentheses carry, and that one
   -- is load-bearing on its own.
   AND (
""",
    ANY_COPY_MISSING=ANY_COPY_MISSING,
    CONCEALED_BY_THIS_FILE=CONCEALED_BY_THIS_FILE,
    SEES_EVERY_FILE=SEES_EVERY_FILE,
    ART_MARKS=ART_MARKS.format(asset="a.id"),
)

# Everything from the concealment rules down: what decides which rows a viewer is SHOWN is fixed
# text with nothing spliced into it.
_VISIBLE_ASSETS_ACCESS = """)
   AND (:reveal = 1 OR v.concealed = 0)
   -- The Hidden screen: the same set, turned inside out.
   --
   -- Exactly the negation of the line above, which is what makes it safe to have at all. It is an
   -- AND, so it can only ever NARROW what the join already permitted: there is no arrangement of
   -- it that hands back a row the join refused. With the vault locked, `:reveal` is 0 and that line
   -- already excludes every concealed row, so asking for hidden-only returns nothing at all: the
   -- screen is empty until the PIN is entered, without needing a rule of its own to say so.
   AND (:hidden_only = 0 OR v.concealed = 1)
 -- What stands in front of the sort: the pin, then a photo set's own order. Neither asked, every
 -- row sorts equal here and the sort falls through unchanged.
 ORDER BY
          -- PINNED FIRST, on the walls that HONOUR the pin, and nowhere else.
          --
          -- Which walls those are is the caller's to say, and it is the same fact that decides
          -- whether the Pin verb appears at all: a wall somebody curates orders by the pin and
          -- offers it; the whole library and the log of what has been watched do neither. One fact,
          -- one parameter, so a wall cannot come to offer a verb that does not affect it or float
          -- rows for a reason it never mentions.
          --
          -- It sits above `_ORDER_TAILS` because a pin buried under the chosen sort stops working
          -- the moment anybody changes the sort.
          CASE WHEN :pinned_first = 1 THEN COALESCE(mine.pinned, 0) ELSE 0 END DESC,
          -- A photo set is a sequence for the same reason and is ordered the same way. It was
          -- numbered, and showing it newest-first is showing something else.
          --
          -- Guarded by the same CASE, which is what keeps it free rather than merely correct: with
          -- no set named the planner skips the subquery entirely and the plain grid costs what it
          -- always cost. NULLS LAST for the same reason too.
          CASE WHEN :photo_set_id IS NULL THEN NULL ELSE
            (SELECT psi.position FROM photo_set_items psi
              WHERE psi.photo_set_id = :photo_set_id AND psi.asset_id = a.id) END ASC NULLS LAST,
"""

_PAGE_TAIL = "\n LIMIT :limit OFFSET :offset\n"

#: The running total, which the page statement cuts out (`assets_count_query`): a window function
#: sees every row, so on the page it would evaluate every column for every permitted file.
_TOTAL_COLUMN = ",\n       COUNT(*) OVER () AS total_count"

if _VISIBLE_ASSETS_HEAD.count(_TOTAL_COLUMN) != 1:  # pragma: no cover (an edit across the seam)
    raise RuntimeError("the visible-assets statement no longer carries one window count")

# The statement taken apart at four seams, so a different question is asked of the same rows. A
# count is a disclosure in its own right, so it may never come from a second copy of the rule.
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
):  # pragma: no cover (reaching this means the statement was edited across a seam)
    raise RuntimeError("the visible-assets statement no longer splits where the facet read cuts it")

#: A viewer's own matches as a list, best first, in a filter (`read_file_counts._narrowed`).
RANKED_LIST = "json_each(:word_ranked)"

_RELEVANCE_AT = "relevance(asset_id, score) AS ("
_RELEVANCE_BY_INDEX = _CTES[
    _CTES.index(_RELEVANCE_AT) : _CTES.index("\n),", _CTES.index(_RELEVANCE_AT))
]
#: The same ranking read off that list: each file scored by its place in it.
_RELEVANCE_BY_LIST = (
    _RELEVANCE_AT + f"\n  SELECT ranked.value, ranked.key FROM {RANKED_LIST} ranked"  # noqa: S608
)


def _by_its_list(statement: str) -> str:
    return statement.replace(_RELEVANCE_BY_INDEX, _RELEVANCE_BY_LIST)


def ranked_by_its_list[**Asked, Built: str | HeldRead](
    build: Callable[Asked, Built],
) -> Callable[Asked, Built]:
    """A statement whose filter reads a viewer's ranked matches takes its relevance from them:
    the word index's own ranking reads every match in the library, theirs only their own."""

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


#: The point form's row filter: the id is never absent, so the planner seeks the primary key
#: rather than meeting the set form's guard.
_POINT_WHERE_AT = "\n WHERE a.id = :asset_id"

#: The one join every read makes. Which side is walked first is the caller's choice
#: (`drive_for`): the planner picks the verdict side whatever the user may see, and statistics do
#: not move it; a CROSS JOIN does, because SQLite honours it as an ordering.
_VERDICT_JOIN = "\n  JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer"

if _JOINS.count(_VERDICT_JOIN) != 1:  # pragma: no cover (an edit across the seam)
    raise RuntimeError(
        "the visible-assets statement no longer joins the verdict where the page expects"
    )

#: The two rankings, read only by the orders that rank: an ids-first walk under any other order
#: leaves them out, as a ranking joined per row costs every row of the walk.
_RANKED_JOINS = (
    "\n  LEFT JOIN relevance     rl ON rl.asset_id = a.id"
    "\n  LEFT JOIN semantic      sm ON sm.asset_id = a.id"
)

if _JOINS.count(_RANKED_JOINS) != 1:  # pragma: no cover (an edit across the seam)
    raise RuntimeError("the visible-assets statement no longer joins the rankings in one place")

#: The joins of a read that orders nothing, a count or a column: a ranking orders rows and keeps
#: none out, and joined it scores every match the filter keeps.
_COUNTED_JOINS = _JOINS.replace(_RANKED_JOINS, "")

#: Walk the sort index, probe the verdict. For a user who may see most of the library.
DRIVE_LIBRARY = "library"
#: Walk the user's verdict rows, then sort them. For a user who may see little of it.
DRIVE_VERDICT = "verdict"

#: Always true; it tells the planner a library walk keeps few rows per file walked. Without it, a
#: count of `assets` fresher than that of `viewer_assets` makes a page of sixty build a Bloom filter
#: over every verdict the viewer has (the planner does so when the rows walked outnumber the
#: table's), a pass over the library per page. COALESCE, so no rule folds it away. Both walks carry
#: it, so the two differ in their join alone: the walk the verdict leads is joined in that order
#: already, and the hint changes no row of either.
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

#: Walk the user's hidden files off their own index, then sort them. For a page of hidden files
#: alone where the user has few: the sort index walks every file the user sees to find them.
DRIVE_CONCEALED = "concealed"

_DRIVES[DRIVE_CONCEALED] = (
    "\n  FROM viewer_assets v INDEXED BY ix_viewer_assets_concealed",
    _JOINS.replace(
        _VERDICT_JOIN,
        "\n  CROSS JOIN assets a ON a.id = v.asset_id AND v.user_id = :viewer AND v.concealed = 1"
        + LIBRARY_WALK_PINNED,
    ),
)


#: The viewer's own state rows walked first, in the order of a `KEYED_FIRST` sort's key: by sort, a
#: drive whose index holds that order and the files it keys, so a page stops at its last row.
_MINE_JOIN = (
    "\n  LEFT JOIN asset_user_state mine ON mine.asset_id = a.id AND mine.user_id = :viewer"
)

if _JOINS.count(_MINE_JOIN) != 1:  # pragma: no cover (an edit across the seam)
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

# A file's moments, newest first off their index: the Edited sort's keyed files.
_DRIVES["edits:edited"] = (
    "\n  FROM asset_edits e",
    _JOINS.replace(
        _VERDICT_JOIN,
        "\n  CROSS JOIN assets a ON a.id = e.asset_id"
        "\n  CROSS JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :viewer",
    ),
)

# A viewer's own kept keys in an order's index, each file and its verdict read after its key: the
# walk of anybody but an admin, which passes no file they are not shown.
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
    """Which side a page should walk first, from how much of the library the user may see.

    The sort index costs about `50 * library / permitted` probes for a page of fifty; the verdict
    about `2 * permitted`. So the verdict only while `permitted * permitted < 25 * library`.
    `library` is an upper bound, since an exact count is a pass over the table.
    """
    return DRIVE_VERDICT if permitted * permitted < 25 * max(library, 1) else DRIVE_LIBRARY


def hidden_drive_for(shown: int, library: int) -> str:
    """Which side a page of hidden files alone walks first, from how many of them the user is
    shown: their own hidden files while those are few (`drive_for`), else the sort index."""
    return DRIVE_CONCEALED if drive_for(shown, library) == DRIVE_VERDICT else DRIVE_LIBRARY


# The arranged order that comes first whatever sort was named, read by the page and its position.
_ORDERING = _ORDER_AT + _ARRANGED_ORDER


def _ordered_by(sort: str, *, arranged: bool = True) -> str:
    """The complete ORDER BY for one sort, the one every ordering statement reads, so a page and a
    position on it cannot disagree. An unknown key is the default: a sort is a display preference.

    `arranged` LEAVES OUT the two arms in front of the sort (the pin, a photo set's position) for
    a read that named neither: they sort every row equal, but an expression cannot
    be answered from an index, so their presence alone makes every page a full sort.
    """
    tail = order_tail(sort)
    # The `ORDER BY` keyword lives inside the arranged block, so leaving that out puts it back.
    return (_ORDERING + tail) if arranged else "\n ORDER BY\n" + tail


#: A read of every file a filter keeps for anybody but an admin: their own files first, each
#: file's row read after its verdict. Without the page's hint, which says a walk keeps few rows:
#: a column joined to a list would then be scanned once per file.
_THEIR_FILES = (
    # No table's rows are filtered through a list of the whole table (`THEIR_FILES`).
    "\n  FROM json_each('[0]') lead CROSS JOIN viewer_assets v",
    _DRIVES[DRIVE_VERDICT][1].replace(_RANKED_JOINS, "").replace(LIBRARY_WALK_PINNED, ""),
)


def _from_the_file(joins: str) -> str:
    """A column's links each walked from the file: CROSS JOIN, as SQLite never puts the table to
    the right of one before the file it hangs from."""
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
    """How many of the files this query reaches carry each value of one dimension.

    The page's own CTEs, joins, filter and permission rules with another projection, so a count
    describes exactly what is on screen. `joins` and `value` come from `FACETS` by a validated key.
    `extra` keeps a concealed name out before the grouping. `label` names an ID value and is grouped
    by too, since a bare column under an aggregate picks an arbitrary row. `COUNT(DISTINCT a.id)`,
    since a dimension join multiplies rows. `start`, where given, is the FROM the files are reached
    by, ending in the join to `a`: a column whose values name fewer files than the library.
    `theirs` reads the viewer's own files first and every link from the file (`_THEIR_FILES`).
    """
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
        # Nothing in the dimension is not a value of it. In the WHERE chain with the expression
        # repeated, not a HAVING over the alias: that is an extension older SQLite refuses.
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


#: A column of the file an arm reads, and a column of its verdict, which `kept` does not hold.
_FILE_COLUMN = re.compile(r"\ba\.(\w+)")
_VERDICT_COLUMN = re.compile(r"\bv\.")


def _reads_kept_only(*parts: str) -> bool:
    """Whether an arm reads nothing of the verdict, so `kept` holds all it reads of the file."""
    return not _VERDICT_COLUMN.search(" ".join(parts))


def kept_columns(arms: Sequence[tuple[str, str, str, str]]) -> tuple[str, ...]:
    """The columns of a file the panel's walk keeps beside its id (`facet_columns_query`): those
    its arms read, so the file's row is read once, or never where the arms read only the id."""
    read = {
        column
        for arm in arms
        if _reads_kept_only(*arm)
        for column in _FILE_COLUMN.findall(" ".join(arm))
    }
    return ("id", *sorted(read - {"id"}))


#: Every column of a file any column of the panel reads: what the table `kept` is made with.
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
    """Whether an arm's rows are each a file once: the kept rows alone, nothing joined to them."""
    return not joins and _reads_kept_only(value, label, extra)


def _kept_arm(joins: str, extra: str, theirs: bool = False) -> str:
    """An arm's rows off the kept files alone, each a file once, each link walked from the file:
    CROSS JOIN, as SQLite never puts a table of one before the file it hangs from."""
    if theirs:
        return "\n  FROM kept a" + from_theirs(joins) + "\n WHERE 1" + concealed_from_above(extra)
    return "\n  FROM kept a" + _from_the_file(joins) + "\n WHERE 1" + extra


#: The joins of a kept file read again, its verdict after it.
_THEIR_KEPT_JOINS = _COUNTED_JOINS.replace(_VERDICT_JOIN, "\n  CROSS" + _VERDICT_JOIN[2:])


def _rejoined_arm(joins: str, extra: str, theirs: bool = False) -> str:
    """An arm that reads more of the file than was kept: the file and every rule again."""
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
    """Several `facet_query` columns of one filter from one walk: the files it keeps are read
    once into `kept`, held outside the statement so its filter is written in it once, not once a
    column, and each arm `(joins, value, label, extra)` groups them as `facet_query`
    would, under `:column_<n>`, its rows its own `:limit`. `total` adds how many files it keeps,
    under the next `:column_<n>`. Every rule is applied in `kept`, so an arm counts no file the
    page would not show; an arm that reads only the kept columns groups them without the file's
    row or its rules again, and with no join counts its rows, as `kept` holds each file once.
    `theirs` reads the viewer's own files first, as `facet_query` does. `also` is one more arm.
    """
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


#: The orders an index walks, so a page stops at its last row; no index holds the shuffle's key.
_INDEX_ORDERED = SEEKABLE_SORTS - {"random"}

#: The rest orders of the keyed sorts, by id alone: the primary key walks them.
_ID_ORDERED = frozenset({"id_desc", "id_asc"})

#: Where a page that sorts every row reads its columns: the ids it kept, and no others.
_PAGED_IDS = "a.id IN (SELECT paged_id FROM paged)"

#: The rankings' rows beside the kept files' in a ranked page's walk (`_ranked_page`).
_MERGED_RANKINGS = (
    "\nUNION ALL SELECT asset_id, 0, NULL, score, NULL FROM relevance"
    "\nUNION ALL SELECT asset_id, 0, NULL, NULL, score FROM semantic"
)

#: A ranked page's rows, each beside its own scores, which the page carries.
_FROM_PAGED = "\n  FROM paged pg\n  CROSS JOIN assets a ON a.id = pg.paged_id"

#: The files a ranked page's walk kept, held for the page's order and for its total.
KEPT_FILES_TABLE = ("id", "added_at", "shown_bytes", "score")
KEPT_FILES_READ = (
    "\nSELECT a.id, a.added_at,"
    " CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.size_bytes END"
)

#: A ranked page's total, each row carrying it: the count of the same files its page was sorted from.
KEPT_TOTAL = ("kept_count", "kept_bytes")
_KEPT_TOTALS = (
    ",\n       (SELECT COUNT(*) FROM kept_files) AS kept_count,"
    "\n       (SELECT COALESCE(SUM(shown_bytes), 0) FROM kept_files) AS kept_bytes"
)


def _rescored(sort: str, scores: tuple[str, str], added: str, ident: str) -> str:
    """A ranked sort's order with its scores, its date and its id read from other columns."""
    tail = _ORDER_TAILS[sort]
    olds = ("rl.score", "sm.score", "a.added_at", "a.id")
    for old, new in zip(olds, (*scores, added, ident), strict=True):
        tail = tail.replace(old, new)
    left = re.findall(r"\b(?:rl|sm|a)\.\w+", tail)
    if set(left) - {added, ident}:  # pragma: no cover (an edit of the tail)
        raise RuntimeError(f"the {sort} order reads a column its ranked page does not carry")
    return tail


#: The sorts whose order is a ranking, each as its walk sorts the merged rows and as the page's
#: second read sorts its own.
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
    """Whether a page sorts every row, so it sorts their ids and reads its own rows after."""
    return arranged or sort not in _INDEX_ORDERED | THEIR_WALKS


def in_one_statement[**Asked](build: Callable[Asked, str | HeldRead]) -> Callable[Asked, str]:
    """A read as the one statement it answers as."""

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
    """The visible-assets statement, filtered by `where` and ordered by `sort`.

    The resolve, the filter in its parentheses, then the permission rules and the window, so a
    filter can only narrow. `drive` names the side walked first (`drive_for`). `continued` starts
    after `:after_key` and `:after_id`, here so the count, which takes `where` alone, never does.
    An order no index walks, or a `narrowed` page, sorts the ids first, then reads those rows
    alone under `outer`, if anything: the first step applied all of `where`, and a filter written
    twice takes twice the engine's room. A narrowed page of the library walks its order's own
    index (`walks_order`); one of few files, `members`, is read the way the planner finds them
    and sorted. A ranked page is a held read (`_ranked_page`).
    """
    columns = _COLUMNS if counted else _COLUMNS.replace(_TOTAL_COLUMN, "")
    from_at, joins = _DRIVES[drive]
    if narrowed and not (members or arranged or counted) and drive == DRIVE_LIBRARY:
        index = ORDER_INDEXES.get(sort)
        # Named, not left to the planner: the likelihood that keeps the verdict unfiltered also
        # makes a sort of every kept file look cheap.
        from_at = from_at if index is None else from_at + " INDEXED BY " + index
    narrowing = where + _SEEK_OPEN + seek_sides(sort)[0] + _SEEK_CLOSE if continued else where
    ordered = _ordered_by(sort, arranged=arranged)
    tail = _WHERE_AT + _WHERE_OPEN + narrowing + _CONDITIONS + ordered + _PAGE_TAIL
    if counted or not (narrowed or _sorts_ids_first(sort, arranged=arranged)):
        return _CTES + _COLUMNS_AT + columns + from_at + joins + tail
    # The second read keeps every rule and the order, so it can only drop a row, never add one. The
    # ids already passed the filter, which would only build its members again.
    again = "1" if narrowed or outer is None else outer
    if sort in _MERGED_ORDERS and not arranged:
        kept = from_at + joins.replace(_RANKED_JOINS, "") + _WHERE_AT + _WHERE_OPEN + narrowing
        return _ranked_page(sort, KEPT_FILES_READ + kept + _CONDITIONS, columns, again)
    walked = from_at + (
        # A ranking is a list without an index: the walk keeps its true size before it.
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
    """A page in a ranking's order (`_MERGED_ORDERS`): the files the walk keeps and the rankings'
    rows sorted together by id, each file's scores read off its own group, so no ranking is
    searched once per file; the page's rows then read their scores off the page alone, and each
    carries the count of the kept files (`KEPT_TOTAL`), so no second walk counts them."""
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


#: A page's place in Closest match order, read off the files kept beside their scores.
_BY_THEIR_SCORES = _rescored(RELEVANCE, ("score", "NULL"), "added_at", "id")


def scored_page(kept: str, *, totals: bool, given: str = _CTES) -> str | HeldRead:
    """A page in Closest match order sorted from `kept`, a SELECT over `given` whose rows carry
    their scores and passed the filter; `totals` where they are the whole wall's, which reads
    them twice."""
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
    """The rows of a page whose ids and scores `paged` names, under every rule again. `paged` is
    read once, and the files `kept` holds are held: each use writes the whole filter in again."""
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
    """How many files this viewer may see through the same filter, and their size: the page's
    other half, from the same seams, so the two cannot describe different files. Not a window on
    the page, which would make every page cost the whole library (`_TOTAL_COLUMN`). `drive` names
    the side walked first (`_DRIVES`), where the planner is not to choose it; `theirs` counts
    over the viewer's own files, each file's row read after its verdict (`_THEIR_FILES`).
    """
    return (
        _CTES
        # A file the vault holds back adds no bytes while it is shut, even as a locked tile.
        + "\nSELECT COUNT(*) AS total_count,"
        + "\n       COALESCE(SUM(CASE WHEN :reveal_named = 1 OR v.concealed = 0"
        + "\n                         THEN a.size_bytes END), 0) AS total_bytes"
        + _counted_rows(where, drive, theirs=theirs)
    )


def assets_reach_query(where: str, *, theirs: bool = False) -> str:
    """The count's files, counted no further than `:most`: whether a filter keeps enough costs
    that many rows, not every one it keeps."""
    return (
        _CTES
        + "\nSELECT COUNT(*) AS reached FROM (SELECT 1"
        + _counted_rows(where, None, theirs=theirs)
        + "\n LIMIT :most)"
    )


def _counted_rows(where: str, drive: str | None, *, theirs: bool) -> str:
    """The rows a count reads, from its FROM on (`assets_count_query`)."""
    from_at, joins = (_FROM_AT, _JOINS) if drive is None else _DRIVES[drive]
    if theirs:
        from_at, joins = _THEIR_FILES
    joins = joins.replace(_RANKED_JOINS, "")
    # The viewer's own row adds no row to a count; joined only where the filter or a seek reads it.
    if "mine." not in where:
        joins = joins.replace(_MINE_JOIN, "")
    return from_at + joins + _WHERE_AT + _WHERE_OPEN + where + _CONDITIONS


def point_query(where: str) -> str:
    """The same statement as `assets_query`, asking about ONE file by primary key: one probe of the
    stored verdict, and no sort or window."""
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


#: The filings of one username asked about, newest first, each joined to its file and then its
#: verdict, in that order: the planner otherwise walks every verdict the viewer has on a large one.
_NEWEST_FILED_FROM = (
    "\n  FROM asset_usernames filed"
    "\n  CROSS JOIN assets a ON a.id = filed.asset_id AND filed.username_id = n.value"
)
_NEWEST_FILED_JOINS = _COUNTED_JOINS.replace(_VERDICT_JOIN, "\n  CROSS" + _VERDICT_JOIN[2:])


def newest_filed_query(where: str) -> str:
    """The newest file this viewer may see under each username in `:newest_of`, one each.

    The page's own seams with another projection, so the answer is a file the username's wall would
    draw. Newest by when the filing was made, the id breaking a tie, whatever the wall's sort. One
    seek per username, stopping at its first file this viewer may see.
    """
    return (
        _CTES  # noqa: S608 (module constants and named values only)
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


# How many of a group's waiting faces this viewer may see: the stored count, less the ones their
# vault holds back unless it is open. The same reading the grid's total makes of `viewer_stats`.
_WAITING_FACES = "c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END"

#: The groups this viewer may see faces of, of one status, with the count of those faces; the
#: page and the position read it so they agree about what "waiting" means. `:pile_floor` and
#: `:pile_ceiling` (zero is none) bound a group by the faces THIS viewer may see, and bind into the
#: statement so the page, the order and the count are decided together.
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
 ORDER BY visible DESC, pile_id
 LIMIT :limit OFFSET :offset
""",
    FACES=_WAITING_FACES,
    PILES=_WAITING_PILES,
)

_WAITING_PILE_POSITION = splice(
    """
SELECT position FROM (
SELECT c.object_id AS ranked_id,
       ROW_NUMBER() OVER (ORDER BY {{FACES}} DESC, c.object_id) AS position{{PILES}}
)
 WHERE ranked_id = :pile_id
""",
    FACES=_WAITING_FACES,
    PILES=_WAITING_PILES,
)


def waiting_pile_page_query() -> str:
    """One page of the groups waiting, each with how many of its faces this viewer may see.

    One row per group off the stored per-user counts (`viewer_entity_counts`), never a row per
    face. Ordered by the faces this viewer MAY SEE, so a group's place cannot measure what is kept
    back; the id breaks ties. `COUNT(*) OVER ()` counts the groups, the total the pager needs.
    """
    return _WAITING_PILE_PAGE


#: How many groups the wall holds, without ranking them: the line under the floor wants the
#: number alone, and the page's window and sort cost twice the steps for it.
_WAITING_PILE_COUNT = "SELECT COUNT(*) AS total_count" + _WAITING_PILES


def waiting_pile_count_query() -> str:
    """How many groups `waiting_pile_page_query` would page through, as one row."""
    return _WAITING_PILE_COUNT


def waiting_pile_position_query() -> str:
    """How far down that wall one group sits, counting from one, or no row at all: a group this
    viewer may see nothing of is not ranked, the same answer a group that does not exist gets."""
    return _WAITING_PILE_POSITION


_LOCATIONS_OF_ASSET = "SELECT * FROM asset_locations WHERE asset_id = ? ORDER BY first_seen_at, id"

# The present copies of a list of files in the order `locate` reads them, so the first per file
# is the one that opens. One statement for the list, which a page asks for fifty at a time.
_PRESENT_LOCATIONS_OF_ASSETS = """
SELECT asset_id, rel_path FROM asset_locations
 WHERE asset_id IN (SELECT value FROM json_each(?)) AND status = 'present'
 ORDER BY first_seen_at, id
"""

# The newest build wins, by id as `_BEST_DERIVATIVE_OF_ASSET` says. A point read: every picture
# runs it, and it is a seek on the derivatives key.
_DERIVATIVE_OF_ASSET = point_read(
    "access.derivative_of_asset",
    """
SELECT * FROM derivatives
 WHERE asset_id = ? AND kind = ? AND params = ?
 ORDER BY id DESC
 LIMIT 1
""",
)

# The NEWEST picture of this kind, whatever recipe built it: a recipe that changes (a hover clip's
# length) would otherwise leave every file built the old way with none until re-encoded. It needs
# no knowledge of the recipe, and a rebuild writes after the old row, so newest is built as now.
# By `id`, a ULID that never goes down, not `created_at`, a wall clock that can step backwards.
_BEST_DERIVATIVE_OF_ASSET = point_read(
    "access.best_derivative_of_asset",
    """
SELECT * FROM derivatives
 WHERE asset_id = ? AND kind = ?
 ORDER BY id DESC
 LIMIT 1
""",
)

# Hiding itself, on rows the caller has already resolved. An upsert, because most files have no
# state row until somebody hides one. `hidden_at` is cleared on the way out so it means "since when".
_SET_ASSET_VAULT = """
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
VALUES (:asset_id, :viewer, :hidden, :hidden_at, :now)
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = excluded.hidden, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
"""

# The same write over a LIST of files, answering the ones it changed: a file already so is not
# written, and keeps the time it was hidden. The ids bind as one JSON array, so the text is fixed.
_SET_ASSET_VAULT_MANY = """
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
SELECT value, :viewer, :hidden, :hidden_at, :now FROM json_each(:asset_ids)
WHERE :hidden <> COALESCE(
  (SELECT s.hidden FROM asset_user_state s WHERE s.asset_id = value AND s.user_id = :viewer), 0)
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = excluded.hidden, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
RETURNING asset_id
"""
