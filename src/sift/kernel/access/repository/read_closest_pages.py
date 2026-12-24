# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page in Closest match order of files holding some words, the words matched once.

A match is scored only where the filter's own lists of files hold it, so broad words beside a
narrow filter cost what the filter keeps. Of words alone that match most files only the nearest are
read, and their total is every file shown less the few that do not match."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING

from sift.kernel.access.constraints import (
    PARAMETER,
    PREDICATES,
    SEES_EVERY_FILE,
    AllOf,
    AnyOf,
    AssetFilter,
    Node,
    Not,
    Where,
)
from sift.kernel.access.kept_counts import BYTES, FILES, CountsOf, kept_counts
from sift.kernel.access.repository.assets import (
    _CONDITIONS,
    _CTES,
    _JOINS,
    _MINE_JOIN,
    _RANKED_JOINS,
    _VERDICT_JOIN,
    _WHERE_AT,
    _WHERE_OPEN,
    KEPT_FILES_READ,
    LIBRARY_WALK_PINNED,
    RANKED_LIST,
    RELEVANCE,
    in_one_statement,
    ranked_by_its_list,
    scored_page,
)
from sift.kernel.access.repository.read_file_counts import (
    _ROW_LEAVES,
    FileCounts,
    _conjuncts,
    _drive_permitted,
    _is_word,
    _stands_for,
    words_of,
)
from sift.kernel.access.visibility_settled import ANY_OWED
from sift.kernel.db import HeldRead
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:
    from sift.kernel.access.repository.read_files import _Page
    from sift.kernel.db import Params, Row

_LIST_OPENS = "a.id IN ("

#: A condition every file passes, which still counts as one (`AssetFilter.predicate`).
_NARROWED = Not(AnyOf())


def _is_a_list(text: str) -> bool:
    """Whether a condition is one list of files, whole, that reads nothing of the file it tests."""
    if not text.startswith(_LIST_OPENS):
        return False
    depth = 0
    for at, char in enumerate(text):
        depth += (char == "(") - (char == ")")
        if char == ")" and depth == 0:
            inner = text[len(_LIST_OPENS) : at]
            return at == len(text) - 1 and re.search(r"\ba\.", inner) is None
    return False


#: The conditions that list the files passing them.
_LISTS = frozenset(key for key, text in PREDICATES.items() if _is_a_list(text))

#: Every match of the words for a viewer who sees every file, and any other viewer's own matches,
#: best first (`word_matches`): what each is scored by and how its file is reached.
_BY_INDEX = (
    "bm25(assets_fts)",
    "\n  FROM users u CROSS JOIN json_each({words}) rank"
    "\n  CROSS JOIN assets_fts ON assets_fts MATCH rank.value AND " + SEES_EVERY_FILE,
    "assets_fts.asset_id",
)
_BY_LIST = ("ranked.key", f"\n  FROM {RANKED_LIST} ranked", "ranked.value")

#: A match in a list of files. The word index's rows by number, unindexed by the plus, so its
#: matches are walked once and no other row's words are read.
_ROW_IN_LIST = (
    " AND +assets_fts.rowid IN (WITH one(id) AS ({files})"
    " SELECT r.fts_rowid FROM one CROSS JOIN assets_fts_rows r ON r.asset_id = one.id)"
)
_FILE_IN_LIST = " AND ranked.value IN ({files})"

#: How many lists are asked for a file before the word index is read: each is written in twice.
_GUARDED = 4

#: The joins after the file, in the order they are written, and no hint of a library walk lost.
_SHOWN_JOINS = _JOINS.replace(_RANKED_JOINS, "").replace(
    _VERDICT_JOIN, "\n  CROSS" + _VERDICT_JOIN[2:] + LIBRARY_WALK_PINNED
)


def _kept(score: str, reached: str, where: str) -> str:
    """The files a page is sorted from, each beside its score."""
    joins = _SHOWN_JOINS if "mine." in where else _SHOWN_JOINS.replace(_MINE_JOIN, "")
    seam = joins + _WHERE_AT + _WHERE_OPEN + where + _CONDITIONS
    return KEPT_FILES_READ + ", " + score + reached + seam


@ranked_by_its_list
def closest_query(
    where: str, lists: tuple[str, ...], *, by_list: bool, totals: bool = True
) -> str | HeldRead:
    """A page of the files passing `where` and holding the words, closest first, with its total
    where every match is asked (`totals`). `lists` are the filter's lists of files, tested before
    a match is scored or its file read; one of the first that is empty leaves the word index
    unread."""
    score, source, file = _BY_LIST if by_list else _BY_INDEX
    in_list = _FILE_IN_LIST if by_list else _ROW_IN_LIST
    tested = "".join(in_list.format(files=files) for files in lists)
    if not by_list:
        some = " AND ".join(f"EXISTS ({files})" for files in lists[:_GUARDED])
        words = f"CASE WHEN {some} THEN :text_rank END" if lists else ":text_rank"
        source = source.format(words=words)
    reached = source + "\n  CROSS JOIN assets a ON a.id = " + file + tested
    return scored_page(_kept(score, reached, where), totals=totals)


#: The words' matches scored by row number alone, and the score of the one `:nearest` places down.
_SCORED = (
    ",\nscored(fts_row, score) AS MATERIALIZED (\nSELECT assets_fts.rowid, bm25(assets_fts)"  # noqa: S608
    + _BY_INDEX[1].format(words=":text_rank")
    + "\n),\nfurthest(score) AS (SELECT score FROM scored ORDER BY score LIMIT 1 OFFSET :nearest)"
)


@in_one_statement
def nearest_query() -> str | HeldRead:
    """The same page for words alone, of the matches scoring no worse than the one `:nearest`
    places down: whole where the page is full, as every file left out sorts after it."""
    reached = (
        "\n  FROM scored s CROSS JOIN assets_fts f ON f.rowid = s.fts_row"
        " AND s.score <= COALESCE((SELECT score FROM furthest), s.score)"
        "\n  CROSS JOIN assets a ON a.id = f.asset_id"
    )
    return scored_page(_kept("s.score", reached, "1"), totals=False, given=_CTES + _SCORED)


#: How many files hold the words, and how many are indexed, for a viewer who sees every file.
_MATCHED = splice(
    "SELECT (SELECT COUNT(*) FROM users u CROSS JOIN assets_fts f WHERE {{SEES}}"
    " AND f.assets_fts MATCH :text_match) AS matched,"
    " (SELECT COUNT(*) FROM assets_fts_rows) AS indexed",
    SEES=SEES_EVERY_FILE,
)

#: The files not holding the words, by who asks: off the word index's map, or their own verdicts.
_UNMATCHED = {
    False: (
        "\n  FROM assets_fts_rows r CROSS JOIN assets a ON a.id = r.asset_id",
        "r.fts_rowid NOT IN (SELECT f.rowid FROM assets_fts f WHERE f.assets_fts MATCH :text_match)",
        # A file not indexed yet is in no row of the map, so its lack could not be counted.
        " AND (SELECT n FROM search_unindexed WHERE id = 1) = 0",
    ),
    True: (
        "\n  FROM viewer_assets own CROSS JOIN assets a ON a.id = own.asset_id"
        " AND own.user_id = :viewer",
        f"own.asset_id NOT IN (SELECT value FROM {RANKED_LIST})",  # noqa: S608
        "",
    ),
}


@ranked_by_its_list
def rest_query(*, by_list: bool) -> str:
    """The total of words alone, as every file shown less those not holding them, by the page's
    own rules: no row while the stored counts cannot answer it."""
    source, unmatched, unless = _UNMATCHED[by_list]
    return (
        _CTES  # noqa: S608 (module constants only)
        + ",\nrest(files, bytes) AS (\nSELECT COUNT(*), COALESCE(SUM(CASE WHEN :reveal_named = 1"
        + " OR v.concealed = 0 THEN a.size_bytes END), 0)"
        + source
        + _SHOWN_JOINS.replace(_MINE_JOIN, "")
        + _WHERE_AT
        + _WHERE_OPEN
        + unmatched
        + _CONDITIONS
        + "\n)\nSELECT s.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE s.concealed END"
        + " - rest.files AS files, s.permitted_bytes - CASE WHEN :reveal = 1 AND :reveal_named = 1"
        + " THEN 0 ELSE s.concealed_bytes END - rest.bytes AS bytes"
        + "\n  FROM "
        + kept_counts(CountsOf.LIBRARY, *FILES, *BYTES, reader=":viewer")
        + " s CROSS JOIN rest WHERE s.user_id = :viewer"
        + " AND NOT EXISTS (SELECT 1 FROM visibility_refill m WHERE m.user_id = :viewer)"
        # A large write's counts are folded after it, a page at a time.
        + f" AND NOT EXISTS ({ANY_OWED})"
        + unless
    )


def _listed(asset_filter: AssetFilter, at: int, one: Node) -> tuple[str, dict[str, object]]:
    """The files one list condition names, as a SELECT, its values under names of its own."""
    text, bound = replace(asset_filter, where=one, leaving=False).predicate()
    own = f"list_{at}_"
    inner = PARAMETER.sub(lambda found: ":" + own + found[0][1:], text[len(_LIST_OPENS) : -1])
    return inner, {own + key: bound[key] for key in bound if PARAMETER.fullmatch(":" + key)}


class ClosestPages(FileCounts):
    """Pages in Closest match order of files that must hold the words."""

    async def _closest(
        self, page: _Page, room: int, *, count_total: bool
    ) -> tuple[list[Row], tuple[int, int] | None] | None:
        """The rows of a page in Closest match order, and its total where these reads know it;
        None for a page of another kind, which is walked."""
        viewer, asked, words = page.viewer, page.asked, page.words
        parts = _conjuncts(page.asset_filter)
        if (
            asked.sort != RELEVANCE
            or asked.pinned_first
            or page.arranged
            or room <= 0
            or Where("text_match") not in parts
            or words_of(page.asset_filter) is None
        ):
            return None
        if viewer.is_admin:
            page = replace(page, words=None)
            rest = [part for part in parts if part != Where("text_match")]
        elif words is not None and words.ranked and _stands_for(viewer, page.asset_filter, words):
            rest = [part for part in parts if not _is_word(part) and part not in words.things]
        else:
            return None
        alone = not rest and not (
            page.asset_filter.leaving or asked.hidden_only or asked.tag_id is not None
        )
        nearest = await self._nearest(page, room) if alone else None
        if nearest is not None:
            # A page of them that is full is the page; the total is what the rest leaves.
            return nearest, await self._less_the_rest(page) if count_total else None
        rows = await self._kept_closest(page, rest, room)
        return rows, None

    def _closest_params(
        self, page: _Page, room: int, bound: dict[str, object]
    ) -> dict[str, object]:
        return self._asked_params(
            page.viewer,
            page.asked,
            reveal=page.reveal,
            limit=room,
            offset=page.offset,
            pinned_first=False,
            bound=bound,
        )

    async def _kept_closest(
        self, page: _Page, rest: list[Node], room: int, among: str | None = None
    ) -> list[Row]:
        """The page sorted from every file kept, or, for anybody but an admin, from the matches
        `among` names, best first."""
        # What a guest's own list of a file's own rows would tell is asked of their files alone.
        lists = [
            part
            for part in rest
            if isinstance(part, Where)
            and part.key in _LISTS
            and (page.viewer.is_admin or part.key not in _ROW_LEAVES)
        ]
        # The indexed words already narrow it, so a word no index holds is tested file by file.
        tested = [_NARROWED, *(part for part in rest if part not in lists)]
        where, bound = replace(page.asset_filter, where=AllOf(tuple(tested))).predicate()
        texts = []
        for at, one in enumerate(lists):
            text, more = _listed(page.asset_filter, at, one)
            texts.append(text)
            bound |= more
        if page.words is not None:
            bound["word_ranked"] = page.words.ids if among is None else among
        statement = closest_query(
            where, tuple(texts), by_list=not page.viewer.is_admin, totals=among is None
        )
        return await self._rows_of(statement, self._closest_params(page, room, bound))

    async def _rows_of(self, page: str | HeldRead, params: Params) -> list[Row]:
        if isinstance(page, HeldRead):
            return await self._db.fetch_held(page, params)
        # nosemgrep: sift-no-string-built-sql (the filter's own text and module constants)
        return await self._db.fetch_all(page, params)

    async def _nearest(self, page: _Page, room: int) -> list[Row] | None:
        """A full page of words alone that match most of what this viewer is shown, read from the
        nearest matches; None for fewer matches, or where too many of the nearest are not shown."""
        stats = page.stats
        if stats is None:
            return None
        shown = _drive_permitted(stats) - (0 if page.reveal else int(stats["concealed"]))
        _, bound = page.asset_filter.predicate()
        if page.words is not None:
            if 2 * page.words.count <= shown:
                return None
            # Their own list, best first: a file of it not shown is one their vault holds.
            reach = page.offset + room + int(stats["concealed"])
            among = json.dumps(json.loads(page.words.ids)[:reach])
            rows = await self._kept_closest(page, [], room, among)
        else:
            params = self._closest_params(page, room, bound)
            held = await self._db.fetch_one(_MATCHED, params)
            if held is None or 2 * int(held["matched"]) <= int(held["indexed"]):
                return None
            unshown = max(0, int(held["indexed"]) - shown)
            reach = page.offset + room + unshown
            rows = await self._db.fetch_all(nearest_query(), params | {"nearest": reach - 1})
        return rows if len(rows) == room else None

    async def _less_the_rest(self, page: _Page) -> tuple[int, int] | None:
        """`(files, bytes)` of a wall of words alone (`rest_query`)."""
        _, bound = page.asset_filter.predicate()
        if page.words is not None:
            bound["word_ranked"] = page.words.ids
        held = await self._db.fetch_one(
            rest_query(by_list=page.words is not None), self._closest_params(page, 1, bound)
        )
        return None if held is None else (int(held["files"]), int(held["bytes"]))
