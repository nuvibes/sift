# SPDX-License-Identifier: AGPL-3.0-or-later
"""The walls of files: a page, its total, its facets and a position on it. The facets are
`read_file_facets`, a position `read_file_positions`, and what they share with the page
`read_file_counts`."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access import viewer_words
from sift.kernel.access.constraints import (
    NO_FILTER,
    AllOf,
    AnyOf,
    AssetFilter,
    FolderDepth,
    Node,
    Not,
    Where,
    fts_contains,
    fts_match,
)
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_orders import their_order, walks_order
from sift.kernel.access.repository.asset_positions import (
    shuffled_query,
    shuffled_rows,
    starts_in_memory,
    walks_positions,
)
from sift.kernel.access.repository.assets import (
    DEFAULT_SORT,
    DRIVE_LIBRARY,
    DRIVE_VERDICT,
    KEPT_TOTAL,
    KEYED_FIRST,
    ORDER_DRIVES,
    SEEKABLE_SORTS,
    assets_count_query,
    assets_reach_query,
    drive_for,
    hidden_drive_for,
    page_query,
    seek_anchor,
    shuffle_bits,
)
from sift.kernel.access.repository.read_closest_pages import ClosestPages
from sift.kernel.access.repository.read_file_counts import (
    _ENTITY_COUNT,
    _VIEWER_STATS,
    _Asked,
    _asks_rows,
    _constrains,
    _Count,
    _drive_permitted,
    _library_of,
    _narrowed,
    _shown,
    _sorted_drive_of,
    _terms,
    _walk_library,
    _walk_span,
    listed_now,
)
from sift.kernel.access.repository.read_file_counts import WordMatches as WordMatches
from sift.kernel.access.repository.read_file_counts import things_of as things_of
from sift.kernel.access.repository.read_file_counts import words_of as words_of
from sift.kernel.access.repository.read_file_facets import FileFacets
from sift.kernel.access.repository.read_file_positions import FilePositions
from sift.kernel.access.repository.read_their_shuffles import SHUFFLED, their_sort
from sift.kernel.access.repository.views import (
    AssetPage,
    _asset_view,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Row, point_read
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

#: How many pins a wall reads ahead of the page: bounded, so a runaway cannot cost a whole-set order.
MAX_PINS = 500

#: Besides the mark: what they may see, and the index's structure record every write moves.
_WORDS_STAND_ON = point_read(
    "access.words_stand_on",
    splice(
        "SELECT s.permitted, s.concealed,"
        " (SELECT d.block FROM assets_fts_data d WHERE d.id = 10) AS written"
        " FROM {{KEPT}} s WHERE s.user_id = ?1",
        KEPT=kept_counts(CountsOf.LIBRARY, *FILES, reader="?1"),
    ),
)

#: The same for anybody else, of their own index: another's file written to the library's moves
#: nothing they keep.
_THEIR_WORDS_STAND_ON = point_read("access.their_words_stand_on", viewer_words.STANDS_ON)

_WORD_IDS = "SELECT a.id FROM assets a WHERE "

#: The most files a list stands for conditions alone with: a list costs each column about six
#: hundred steps a file, a walk of the viewer's files a fixed million or more (measured).
THINGS_LISTED = 2_000
#: ...and where one stored count answers the whole filter, whose columns are read from kept
#: counts for less than a longer list.
STORED_LISTED = 500

#: The files of a list that pass more conditions, in the list's order.
_AMONG = (
    "SELECT a.id FROM json_each(:among) listed CROSS JOIN assets a ON a.id = listed.value WHERE "
)

_WORD_SLOT = point_read("access.word_slot", viewer_words.SLOT_OF)


def _word_ids(where: str) -> str:
    return _WORD_IDS + where


def _only(asset_filter: AssetFilter, things: tuple[Node, ...]) -> tuple[str, dict[str, object]]:
    """The filter's own text and values with `things` as all it asks."""
    return replace(asset_filter, where=AllOf(things)).predicate()


def _passing_ids(where: str, *, among: bool) -> str:
    """The files passing a filter's own text: those of `:among` in its order, or `:most`."""
    if among:
        return _AMONG + where + " ORDER BY listed.key"
    return _word_ids(where) + " LIMIT :most"


def _page_size(limit: int, offset: int) -> int:
    if limit < 1:
        raise ValueError("a page needs at least one row")
    if offset < 0:
        raise ValueError("a page cannot start before the first row")
    return min(limit, MAX_PAGE_SIZE)


def _bytes_of(rows: Sequence[Row], named: int) -> int:
    """The bytes of these rows as a total counts them: a vaulted file none while the vault is shut."""
    return sum(
        int(row["size_bytes"] or 0) for row in rows if named == 1 or not int(row["concealed"])
    )


def _carried(rows: Sequence[Row], page: _Page) -> tuple[int, int] | None:
    """The total a ranked page's rows carry (`KEPT_TOTAL`), where its walk kept the whole wall:
    none where pins were read apart from it."""
    if not rows or page.pinned or page.asked.pinned_first:
        return None
    if KEPT_TOTAL[0] not in rows[0].keys():  # noqa: SIM118 (a row is not a dict)
        return None
    return int(rows[0][KEPT_TOTAL[0]]), int(rows[0][KEPT_TOTAL[1]])


def _drive_of(
    stats: Row | None, span: int | None = None, *, hidden: bool = False, reveal: int = 1
) -> str:
    """Which side a page walks first, from the viewer's stored counts against the `span` a walk
    passes, the library where none is given (`drive_for`); for `hidden` files alone, from how
    many of them a vault by `reveal` shows (`hidden_drive_for`)."""
    if span is None:
        span = _library_of(stats)
    if hidden:
        shown = 0 if stats is None or not reveal else int(stats["concealed"])
        if reveal and stats is not None and stats["refilling"]:
            shown = span
        return hidden_drive_for(shown, span)
    return drive_for(_drive_permitted(stats), span)


#: A filter under which a walk of the library asks the verdict first, so a file the viewer is not
#: shown costs the same whatever it would have passed.
_VERDICT_ASKED_FIRST = "CASE WHEN v.concealed IN (0, 1) THEN ({where}) ELSE 0 END"


def _theirs_first(
    viewer: Viewer,
    asset_filter: AssetFilter,
    where: str,
    bound: Mapping[str, object],
    drive: str,
    *,
    members: bool,
) -> tuple[str, str]:
    """The filter and the side a page reads for anybody but an admin whose filter asks a file's
    own row: their own files first where the page is sorted from its members, else the walk of
    the library with the verdict asked before the filter. A page off a kept list is left alone."""
    listed = bound.get("word_ids") is not None or bound.get("word_ranked") is not None
    if viewer.is_admin or drive != DRIVE_LIBRARY or listed or not _asks_rows(asset_filter.where):
        return where, drive
    if members:
        return where, DRIVE_VERDICT
    return _VERDICT_ASKED_FIRST.format(where=where), drive


#: The conditions whose files sit together in every order, a photo set shot together and named in
#: sequence: a walk of the order's index passes every file on one side of them first, however
#: many they are, so their page is always read from their members.
_TOGETHER = frozenset({"photo_sets"})


def _of_few(
    stats: Row | None,
    stored: Sequence[_Count | None],
    kept: int | None,
    asset_filter: AssetFilter,
    span: int | None = None,
) -> bool:
    """Whether a filtered page is read from its members and sorted rather than walked in its
    order (`walks_order`): unless one stored count answers the whole filter, its size is unknown;
    the files of a condition in `_TOGETHER` are not spread over the order, so it never walks."""
    if kept is None or len(stored) != 1:
        return True
    if any(
        isinstance(term, Where) and term.key in _TOGETHER for term in _terms(asset_filter.where)
    ):
        return True
    return not walks_order(kept, _library_of(stats) if span is None else span)


def _less(asset_filter: AssetFilter, term: Where) -> AssetFilter:
    """The filter without `term` where it is one of the conditions that must all hold."""
    terms = _terms(asset_filter.where)
    if term not in terms:
        return asset_filter
    return replace(asset_filter, where=AllOf(tuple(one for one in terms if one != term)))


@dataclass(frozen=True, slots=True)
class _Page:
    """One page of a wall of files, decided (`FileReads._page_of`): what its walk reads, the side
    it walks first, and what its total is counted from."""

    viewer: Viewer
    asked: _Asked
    asset_filter: AssetFilter
    words: WordMatches | None
    reveal: int
    stats: Row | None
    #: The stored count of every term of the question, where those terms are all of it.
    stored: list[_Count | None] | None
    where: str
    outer: str | None
    bound: dict[str, object]
    #: `bound` with the row a continued page starts after (`_continued`).
    seek: dict[str, object]
    count_where: str
    count_bound: dict[str, object]
    #: The filter as asked of one file at a time, where the wall is some folders' and no more.
    each: str
    drive: str
    few: bool
    arranged: bool
    limit: int
    offset: int
    after: str | None
    pinned: Sequence[Row] = ()


def _widened(page: _Page, width: int | None) -> _Asked:
    """A page's wall with the row numbers its shuffle spans: the walk's own, carried from its first
    page, so a library passing a power of two between two pages of one walk cannot change its
    permutation."""
    stats = page.stats
    return replace(page.asked, library=_walk_library(page.asked.sort, width, _library_of(stats)))


class FileReads(FileFacets, FilePositions, ClosestPages):
    """The scoped reads of many files in one go."""

    async def visible_counts(self, viewer: Viewer) -> tuple[int, int]:
        """How many files this viewer may see and how many the vault holds back, in one probe."""
        row = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        if row is None:
            return (0, 0)
        return (int(row["permitted"]), int(row["concealed"]))

    async def words_stand_on(self, viewer: Viewer) -> tuple[int, int, bytes | None]:
        """`visible_counts` and the structure record of the word index that answers this viewer:
        the library's for an admin, their own for anybody else (None: no index to keep on)."""
        asked = _WORDS_STAND_ON if viewer.is_admin else _THEIR_WORDS_STAND_ON
        row = await self._db.fetch_one(asked, (viewer.id,))
        if row is None:
            return (0, 0, None)
        written = None if row["written"] is None else bytes(row["written"])
        return (int(row["permitted"]), int(row["concealed"]), written)

    async def word_matches(self, viewer: Viewer, asset_filter: AssetFilter) -> WordMatches | None:
        """The files among this viewer's own that hold the filter's words, for reads to take as
        `words`; None for an admin, whose words the index answers."""
        words, things = words_of(asset_filter), things_of(asset_filter)
        if viewer.is_admin or (words is None and not things):
            return None
        ids: list[str] | None = None
        ranked = False
        if words is not None:
            ids, ranked = await self._their_words(viewer, *words)
        if things:
            if words is None and await self._keeps_many(viewer, asset_filter):
                return None
            ids = await self._passing(viewer, asset_filter, things, ids)
            if ids is None:
                return None
        listed = ids or []
        return WordMatches(
            viewer.id, words, json.dumps(listed), len(listed), ranked=ranked, things=things
        )

    async def _keeps_many(self, viewer: Viewer, asset_filter: AssetFilter) -> bool:
        """Whether one stored count answers the whole filter with more files than a list stands
        for there (`STORED_LISTED`), so none is read to find that out."""
        asked = _Asked(DEFAULT_SORT, None, None, None, False, False, None)
        stored, whole, _ = await self._stored_terms(viewer, asset_filter, asked)
        if not whole or len(stored) != 1 or stored[0] is None:
            return False
        return int(stored[0]["permitted"]) > STORED_LISTED

    async def _their_words(
        self, viewer: Viewer, text: str, leaves: tuple[str, ...]
    ) -> tuple[list[str], bool]:
        """The viewer's files holding the words, and whether best first: from their own index
        where they hold one, else from their own rows."""
        held = await self._db.fetch_one(_WORD_SLOT, (viewer.id,))
        if held is None:
            asked = AssetFilter(where=AllOf(tuple(map(Where, leaves))), text=text)
            where, bound = asked.predicate()
            rows = await self._db.fetch_all(_word_ids(where), bound | self._theirs(viewer))
        else:
            indexed, short = "text_match" in leaves, "text_contains" in leaves
            terms = {"text_match": fts_match(text)} if indexed else {}
            rows = await self._db.fetch_all(
                viewer_words.matches(int(held["slot"]), indexed=indexed, short=short),
                terms | ({"text_contains": fts_contains(text)} if short else {}),
            )
        return [str(row["id"]) for row in rows], held is not None

    def _theirs(self, viewer: Viewer) -> dict[str, object]:
        """What a filter's own text binds of the viewer: who, and what an open vault brings back."""
        return {
            "viewer": viewer.id,
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
        }

    async def _passing(
        self,
        viewer: Viewer,
        asset_filter: AssetFilter,
        things: tuple[Node, ...],
        among: list[str] | None,
    ) -> list[str] | None:
        """The viewer's files passing `things`, each read from their own rows once; of `among`
        and in its order where words were matched first. None for more than `THINGS_LISTED`
        with no words, read no further than that."""
        where, bound = _only(asset_filter, things)
        more: dict[str, object] = {"most": THINGS_LISTED + 1}
        if among is not None:
            more = {"among": json.dumps(among)}
        rows = await self._db.fetch_all(
            _passing_ids(where, among=among is not None), bound | self._theirs(viewer) | more
        )
        if among is None and len(rows) > THINGS_LISTED:
            return None
        return [str(row["id"]) for row in rows]

    async def visible_assets(
        self,
        viewer: Viewer,
        *,
        limit: int = 50,
        offset: int = 0,
        tag_id: str | None = None,
        collection_id: str | None = None,
        photo_set_id: str | None = None,
        hidden_only: bool = False,
        pinned_first: bool = False,
        asset_filter: AssetFilter = NO_FILTER,
        sort: str = DEFAULT_SORT,
        seed: int | None = None,
        after: str | None = None,
        words: WordMatches | None = None,
        count_total: bool = True,
        shuffle_width: int | None = None,
    ) -> AssetPage:
        """A page of what this viewer may see, and its total, both from one statement's filter.

        `seed` is WHICH shuffle; `after` continues after a row by one seek (`SEEKABLE_SORTS`);
        `pinned_first` is whether THIS wall floats the pin; `words`, from `word_matches`.
        `count_total` False leaves the total uncounted: the rows up to the page's end stand in.
        """
        limit = _page_size(limit, offset)
        sort = their_sort(viewer, sort, photo_set_id)
        if collection_id is not None:
            # A collection's wall is its membership as the filter asks it, which a count is kept for.
            terms = (*_terms(asset_filter.where), Where("collections", (collection_id,)))
            asset_filter, collection_id = replace(asset_filter, where=AllOf(terms)), None
        asked = _Asked(sort, tag_id, collection_id, photo_set_id, hidden_only, pinned_first, seed)
        page = await self._page_of(
            viewer, asked, asset_filter, words, limit=limit, offset=offset, after=after
        )
        if page is None:
            return AssetPage(items=[], total=0)
        if sort == SHUFFLED and not viewer.is_admin:
            return await self._their_shuffled_page(page, shuffle_width)
        page = await self._pinned(replace(page, asked=_widened(page, shuffle_width)))
        # A shuffle is read position by position only over a share of the library it counts.
        shuffled = not page.arranged and page.asked.sort == "random" and count_total
        counted = await self._totalled(page) if shuffled else None
        # A page begun among the pins takes the rest, then fills from the walk.
        pins_here = page.pinned[offset : offset + limit]
        closest = await self._closest(page, limit - len(pins_here), count_total=count_total)
        if closest is None:
            rows = await self._past_pins(page, counted, limit - len(pins_here))
        else:
            rows, counted = closest
        shown = (*pins_here, *rows)
        items = [_asset_view(row, viewer) for row in shown]
        carried = None if counted is not None else _carried(rows, page)
        if counted is not None:
            total, total_bytes = counted
        elif carried is not None and count_total:
            total, total_bytes = carried
        elif count_total and (offset > 0 or after is not None or len(shown) == limit):
            total, total_bytes = await self._totalled(page)
        else:
            # A first page that came back short is the whole wall.
            total, total_bytes = offset + len(shown), _bytes_of(shown, self._reveal_named(viewer))
        width = shuffle_bits(page.asked.library) if page.asked.sort == "random" else None
        return AssetPage(items=items, total=total, total_bytes=total_bytes, shuffle_width=width)

    async def reaches(
        self,
        viewer: Viewer,
        asset_filter: AssetFilter,
        *,
        at_most: int,
        words: WordMatches | None = None,
    ) -> int:
        """How many files `asset_filter` keeps for this viewer, counted no further than `at_most`;
        `words`, from `word_matches`."""
        asked = _Asked(DEFAULT_SORT, None, None, None, False, False, None)
        page = await self._page_of(
            viewer, asked, asset_filter, words, limit=1, offset=0, after=None
        )
        if page is None:
            return 0
        theirs = not viewer.is_admin and _asks_rows(page.asset_filter.where)
        params = self._asked_params(
            viewer,
            asked,
            reveal=page.reveal,
            limit=1,
            offset=0,
            pinned_first=False,
            bound=page.count_bound,
        )
        row = await self._db.fetch_one(
            assets_reach_query(page.count_where, theirs=theirs), params | {"most": at_most}
        )
        return 0 if row is None else int(row["reached"])

    async def _page_of(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        *,
        limit: int,
        offset: int,
        after: str | None,
    ) -> _Page | None:
        """A page decided from the stored counts: the filter it walks and the side it walks first;
        None where it shows nothing, for a term nothing is shown under or an `after` this viewer
        may not see."""
        reveal = self._reveal_existence(viewer)
        hidden_only = asked.hidden_only
        stored, whole, asset_filter = await self._stored_terms(viewer, asset_filter, asked)
        # A term nothing is shown under empties the wall, whatever else is asked.
        if 0 in (_shown(row, reveal=reveal, named=1, hidden_only=hidden_only)[0] for row in stored):
            return None
        # The stored counts choose the side walked first and answer an unfiltered total.
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        asset_filter = listed_now(asset_filter, stats)
        where, outer, bound = _narrowed(viewer, asset_filter, words)
        # An admin's kind is listed off its index; anybody else's files are each asked theirs.
        listed = viewer.is_admin
        count_where, _, count_bound = _narrowed(viewer, asset_filter, words, whole=listed)
        kept = (
            _shown(stored[0], reveal=reveal, named=1, hidden_only=hidden_only)[0]
            if whole and stored and words is None
            else None
        )
        few = _of_few(stats, stored, kept, asset_filter, _walk_span(viewer, stats))
        if few and kept is not None:
            # Few files of one stored term: read from their own rows, a kind's off its index.
            where, bound = count_where, count_bound
        copies, each = 0, ""
        if few and kept is None and words is None:
            # A folder's files arrive together, so they may sit at one end of the order
            # (`_TOGETHER`): only folders holding half the library are asked for file by file.
            copies, span = await self._copies_of(viewer, asset_filter), _walk_span(viewer, stats)
            few = 2 * copies < span
            each = _narrowed(viewer, asset_filter, words, walked=True)[0] if copies else ""
        if not few:
            # Many: walked in the order's index, each file tested as the walk passes it.
            where, outer, bound = _narrowed(viewer, asset_filter, words, walked=True)
            # Half the library is counted sooner a file at a time than from a list of it.
            count_where = each or count_where
        seek = await self._continued(viewer, asked, after, reveal=reveal, bound=bound)
        if seek is None:
            return None
        return _Page(
            viewer=viewer,
            asked=asked,
            asset_filter=asset_filter,
            words=words,
            reveal=reveal,
            stats=stats,
            stored=stored if whole else None,
            where=where,
            outer=outer,
            bound=bound,
            seek=seek,
            count_where=count_where,
            count_bound=count_bound,
            each=each,
            drive=(
                _drive_of(stats, _walk_span(viewer, stats), hidden=hidden_only, reveal=reveal)
                if asked.sort != "random"
                else _sorted_drive_of(stats)
            ),
            # Many folders' files are listed, and the order walked to the page's last: at its worst
            # the walk reads the order's index alone, where a sort reads a row of each file.
            few=few and not walks_order(copies, _walk_span(viewer, stats)),
            # A sequence or a pin in front of the sort costs the whole set: no index answers it.
            arranged=asked.pinned_first or asked.photo_set_id is not None,
            limit=limit,
            offset=offset,
            after=after,
        )

    async def _copies_of(self, viewer: Viewer, asset_filter: AssetFilter) -> int:
        """The present copies kept under the folders a filter asks for, any of them and all below
        them and nothing else, or 0: more than their files where one has copies there or a folder
        is in another, so it picks how a wall is read and never its total."""
        terms = _terms(asset_filter.where)
        if len(terms) != 1 or asset_filter.folder_depth is not FolderDepth.SUBTREE:
            return 0
        asked = terms[0].parts if isinstance(terms[0], AnyOf) else terms
        sides = [side for side in asked if isinstance(side, Where) and side.key == "folder"]
        if len(sides) != len(asked):
            return 0
        groups = {int(str(group)) for side in sides for group in side.values}
        folders = {one for group in groups for one in asset_filter.folder_scope[group]}
        copies = 0
        for folder_id in sorted(folders):
            row = await self._db.fetch_one(_ENTITY_COUNT, (viewer.id, "folder", folder_id))
            copies += 0 if row is None else int(row["permitted"]) + int(row["concealed"])
        return copies

    async def _pinned(self, page: _Page) -> _Page:
        """A page of a wall that floats its pins, with them read and the walk after them narrowed
        to the rest (`_pins`); any other page as it is."""
        if not page.asked.pinned_first or page.asked.photo_set_id is not None:
            return page
        pinned, where, outer, seek = await self._pins(
            page.viewer,
            page.asset_filter,
            page.words,
            page.asked,
            drive=page.drive,
            reveal=page.reveal,
        )
        page = replace(page, each="", pinned=pinned, where=where, outer=outer, seek=seek)
        return replace(page, arranged=False)

    async def _totalled(self, page: _Page) -> tuple[int, int]:
        """`(files, bytes)` on a page's whole wall (`_page_total`)."""
        return await self._page_total(
            page.viewer,
            page.stats,
            page.asset_filter,
            page.asked,
            page.count_where,
            page.count_bound,
            reveal=page.reveal,
            limit=page.limit,
            offset=page.offset,
            stored=page.stored,
            continued=page.after is not None,
            theirs=bool(page.each) and page.count_where == page.each,
        )

    async def _past_pins(
        self, page: _Page, counted: tuple[int, int] | None, room: int
    ) -> list[Row]:
        """The rows of a page after its pins, `room` of them at most: a sort the viewer's own key
        leads walks their keyed files first; any other walks its order, a shuffle position by
        position where it counted its wall (`_shuffled_from`)."""
        offset = max(0, page.offset - len(page.pinned))
        keyed = KEYED_FIRST.get(page.asked.sort)
        if keyed is not None and not page.arranged and page.after is None:
            return await self._keyed_first(
                page.viewer,
                page.asked,
                page.asset_filter,
                page.words,
                keyed,
                unpinned=page.asked.pinned_first and page.asked.photo_set_id is None,
                reveal=page.reveal,
                drive=page.drive,
                few=page.few,
                offset=offset,
                limit=room,
            )
        positions, start = await self._shuffled_from(page, counted, offset + room)
        if positions and page.each:
            # A walk of positions passes few files, so none is listed for it.
            page = replace(page, where=page.each)
        return await self._walk(
            page.viewer,
            page.asked,
            page.where,
            page.seek,
            reveal=page.reveal,
            drive=page.drive,
            arranged=page.arranged,
            continued=page.after is not None,
            offset=offset,
            limit=room,
            outer=page.outer,
            narrowed=_constrains(page.asset_filter.where),
            members=page.few,
            asset_filter=page.asset_filter,
            positions=positions,
            start=start,
        )

    async def _shuffled_from(
        self, page: _Page, counted: tuple[int, int] | None, walked: int
    ) -> tuple[bool, int | None]:
        """Whether a shuffled page whose wall was counted is read position by position, and the
        position it starts from where that is found in memory (`_shuffle_start`)."""
        if counted is None:
            return False, None
        total, bits, limit = counted[0], shuffle_bits(page.asked.library), page.limit
        # Deep in a wall a page walks from its first row, where that row is keyed in memory and
        # not walked to, so long as one page walked costs less than the wall sorted.
        deep = (
            page.after is None
            and walked > limit
            and walks_positions(total, limit, bits)
            and starts_in_memory(total, walked, bits)
        )
        if not deep:
            return walks_positions(total, walked, bits), None
        viewer, asked = page.viewer, page.asked
        every = not asked.pinned_first and page.words is None
        start = await self._shuffle_start(
            viewer,
            page.stats,
            asked,
            page.where,
            self._asked_params(
                viewer,
                asked,
                reveal=page.reveal,
                limit=limit,
                offset=0,
                pinned_first=False,
                bound=page.bound,
            ),
            every_file=every
            and await self._sees_every_file(viewer, page.stats, asked, page.asset_filter),
            offset=max(0, page.offset - len(page.pinned)),
        )
        return True, start

    async def _continued(
        self,
        viewer: Viewer,
        asked: _Asked,
        after: str | None,
        *,
        reveal: int,
        bound: dict[str, object],
    ) -> dict[str, object] | None:
        """The binds that continue a wall from the row `after` (`bound` without one), or None where
        it names no row this viewer may see."""
        if after is None:
            return bound
        if asked.pinned_first or asked.photo_set_id is not None or asked.sort not in SEEKABLE_SORTS:
            raise ValueError("this wall cannot be continued from a row; page by offset")
        anchor = await self._db.fetch_one(seek_anchor(asked.sort), (after,))
        if anchor is None or await self._one(viewer, after, reveal=reveal) is None:
            return None
        return {**bound, "after_key": anchor["key"], "after_id": after}

    async def _pins(
        self,
        viewer: Viewer,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        asked: _Asked,
        *,
        drive: str,
        reveal: int,
    ) -> tuple[list[Row], str, str | None, dict[str, object]]:
        """The pinned files of a wall that floats them, in the sort's order, and the filter the walk
        after them reads: the index with them excluded, so between them exactly what is counted."""
        pins_where, _, pins_bound = _narrowed(viewer, asset_filter, words, Where("pinned"))
        pins_where, pins_drive = _theirs_first(
            viewer, asset_filter, pins_where, pins_bound, drive, members=True
        )
        pinned = await self._rows_of(
            page_query(asked.sort, pins_where, arranged=False, counted=False, drive=pins_drive),
            self._asked_params(
                viewer,
                asked,
                reveal=reveal,
                limit=MAX_PINS,
                offset=0,
                pinned_first=False,
                bound=pins_bound,
            ),
        )
        return pinned, *_narrowed(viewer, asset_filter, words, Not(Where("pinned")))

    async def _keyed_first(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        keyed: tuple[str, str],
        *,
        unpinned: bool,
        reveal: int,
        drive: str,
        offset: int,
        limit: int,
        few: bool = True,
    ) -> list[Row]:
        """A page of a sort this viewer's own key leads (`KEYED_FIRST`): their keyed files sorted,
        then the rest walked in its own order from where the keyed files end. `unpinned` leaves out
        the pins a wall read first (`_pins`)."""
        if limit <= 0:
            return []
        mark, rest = keyed
        pins: tuple[Node, ...] = (Not(Where("pinned")),) if unpinned else ()
        first = await self._keyed_files(
            viewer,
            asked,
            asset_filter,
            words,
            mark,
            pins,
            reveal=reveal,
            drive=drive,
            offset=offset,
            limit=limit,
            few=few,
        )
        if len(first) == limit:
            return first
        ahead = offset + len(first)
        if not first:
            ahead = await self._keyed_ahead(
                viewer, asked, asset_filter, words, mark, pins, reveal=reveal
            )
        where, outer, bound = _narrowed(
            viewer, asset_filter, words, AllOf((*pins, Not(Where(mark))))
        )
        then = await self._walk(
            viewer,
            replace(asked, sort=rest),
            where,
            bound,
            reveal=reveal,
            drive=drive,
            arranged=False,
            continued=False,
            offset=max(0, offset - ahead),
            limit=limit - len(first),
            outer=outer,
            narrowed=_constrains(asset_filter.where),
            members=few,
            asset_filter=asset_filter,
        )
        return [*first, *then]

    async def _keyed_ahead(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        mark: str,
        pins: tuple[Node, ...],
        *,
        reveal: int,
    ) -> int:
        """How many keyed files a `_keyed_first` wall holds, for a page that starts past them."""
        counted, _, bound = _narrowed(
            viewer, asset_filter, words, AllOf((*pins, Where(mark))), whole=viewer.is_admin
        )
        theirs = not viewer.is_admin and _asks_rows(asset_filter.where)
        counting = assets_count_query(counted, theirs=theirs)
        kept = their_order(asked.sort, admin=viewer.is_admin)
        if kept is not None and asked.sort in ORDER_DRIVES:
            # Their own keyed files counted off their own keys, the key's condition left out.
            less = _less(asset_filter, Where(mark))
            counted, _, bound = _narrowed(viewer, less, words, AllOf(pins), walked=True)
            counting = assets_count_query(counted, kept[0])
        params = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound=bound
        )
        rows = await self._db.fetch_all(counting, params)
        return int(rows[0]["total_count"])

    async def _keyed_files(
        self,
        viewer: Viewer,
        asked: _Asked,
        asset_filter: AssetFilter,
        words: WordMatches | None,
        mark: str,
        pins: tuple[Node, ...],
        *,
        reveal: int,
        drive: str,
        offset: int,
        limit: int,
        few: bool,
    ) -> list[Row]:
        """The viewer's keyed files of a `_keyed_first` page (`mark` keeps them, `pins` the wall's
        pins left out): off the table holding the key in its order where an index holds it, so the
        walk stops at the page; else the keyed files read first and sorted."""
        driven = ORDER_DRIVES.get(asked.sort)
        if driven is not None:
            driven = their_order(asked.sort, admin=viewer.is_admin) or driven
        if driven is None:
            where, outer, bound = _narrowed(
                viewer, asset_filter, words, AllOf((*pins, Where(mark)))
            )
            return await self._walk(
                viewer,
                asked,
                where,
                bound,
                reveal=reveal,
                drive=drive,
                arranged=False,
                continued=False,
                offset=offset,
                limit=limit,
                outer=outer,
                narrowed=True,
                members=True,
                asset_filter=asset_filter,
            )
        # The drive walks the keyed files alone, so a term asking for them would only list them.
        asset_filter = _less(asset_filter, Where(mark))
        where, outer, bound = _narrowed(viewer, asset_filter, words, AllOf(pins))
        return await self._walk(
            viewer,
            replace(asked, sort=driven[1]),
            where,
            bound,
            reveal=reveal,
            drive=driven[0],
            arranged=False,
            continued=False,
            offset=offset,
            limit=limit,
            outer=outer,
            narrowed=_constrains(asset_filter.where),
            members=few,
            asset_filter=asset_filter,
        )

    async def _walk(
        self,
        viewer: Viewer,
        asked: _Asked,
        where: str,
        bound: Mapping[str, object],
        *,
        reveal: int,
        drive: str,
        arranged: bool,
        continued: bool,
        offset: int,
        limit: int,
        outer: str | None = None,
        narrowed: bool = False,
        members: bool = True,
        positions: bool = False,
        start: int | None = None,
        asset_filter: AssetFilter = NO_FILTER,
    ) -> list[Row]:
        """The rows of a page past its pins, walked in the sort's order; none for no room left.
        `positions` reads a shuffled page position by position (`shuffled_query`), from `start`
        where the position of its first row is known (`_shuffle_start`). `asset_filter` is the
        filter `where` was written from (`_theirs_first`)."""
        if limit <= 0:
            return []
        sorted_members = arranged or (narrowed and members)
        if arranged and drive == DRIVE_LIBRARY and not viewer.is_admin:
            # A wall sorted whole is read from their own files, never from every file there is.
            drive = DRIVE_VERDICT
        kept = (
            None
            if sorted_members or drive != DRIVE_LIBRARY
            else their_order(asked.sort, admin=viewer.is_admin)
        )
        if kept is not None and not positions:
            # Anybody but an admin walks their own files in the order, never the library's.
            drive, asked = kept[0], replace(asked, sort=kept[1])
        elif not positions:
            where, drive = _theirs_first(viewer, asset_filter, where, bound, drive, members=members)
        params = self._asked_params(
            viewer,
            asked,
            reveal=reveal,
            limit=limit,
            offset=offset if start is None else 0,
            pinned_first=asked.pinned_first and arranged,
            bound=bound,
        )
        if positions:
            statement = shuffled_query(where, continued=continued, started=start is not None)
            started = {} if start is None else {"shuffle_start": start}
            return shuffled_rows(await self._db.fetch_all(statement, params | started))
        walk = page_query(
            asked.sort,
            where,
            arranged=arranged,
            counted=False,
            drive=drive,
            continued=continued,
            outer=outer,
            narrowed=narrowed,
            members=members,
        )
        return await self._rows_of(walk, params)

    async def count_visible(self, viewer: Viewer, asset_filter: AssetFilter) -> int:
        """How many files this filter finds for this viewer: the Files wall's own total, no page,
        for a number that opens that wall, read as `visible_assets` reads it."""
        asked = _Asked(DEFAULT_SORT, None, None, None, False, False, None)
        stored, whole, asset_filter = await self._stored_terms(viewer, asset_filter, asked)
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        asset_filter = listed_now(asset_filter, stats)
        where, bound = asset_filter.predicate(whole=viewer.is_admin)
        total, _ = await self._page_total(
            viewer,
            stats,
            asset_filter,
            asked,
            where,
            bound,
            reveal=self._reveal_existence(viewer),
            limit=1,
            offset=0,
            stored=stored if whole else None,
        )
        return total
