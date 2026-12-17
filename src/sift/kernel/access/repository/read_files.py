# SPDX-License-Identifier: AGPL-3.0-or-later
"""The walls of files: a page, its total, its facets, a position on it, and the files a list of
ids comes to for one viewer. The facets are `read_file_facets`, a position `read_file_positions`,
and what they share with the page `read_file_counts`."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from sift.kernel.access.constraints import (
    NO_FILTER,
    AllOf,
    AssetFilter,
    FolderDepth,
    Node,
    Not,
    Where,
)
from sift.kernel.access.repository.asset_orders import walks_order
from sift.kernel.access.repository.asset_positions import (
    shuffled_query,
    shuffled_rows,
    starts_in_memory,
    walks_positions,
)
from sift.kernel.access.repository.assets import (
    _PRESENT_LOCATIONS_OF_ASSETS,
    DEFAULT_SORT,
    KEYED_FIRST,
    ORDER_DRIVES,
    SEEKABLE_SORTS,
    assets_count_query,
    assets_query,
    drive_for,
    hidden_drive_for,
    newest_filed_query,
    seek_anchor,
    shuffle_bits,
    waiting_pile_count_query,
    waiting_pile_page_query,
    waiting_pile_position_query,
)
from sift.kernel.access.repository.read_file_counts import (
    _ENTITY_COUNT,
    _VIEWER_STATS,
    _Asked,
    _constrains,
    _Count,
    _drive_permitted,
    _library_of,
    _narrowed,
    _shown,
    _sorted_drive_of,
    _terms,
    _walk_library,
)
from sift.kernel.access.repository.read_file_counts import WordMatches as WordMatches
from sift.kernel.access.repository.read_file_counts import words_of as words_of
from sift.kernel.access.repository.read_file_facets import FileFacets
from sift.kernel.access.repository.read_file_positions import FilePositions
from sift.kernel.access.repository.views import (
    Actionable,
    AssetPage,
    AssetView,
    Memberships,
    _asset_view,
    _is_object_id,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.db import Row, in_clause, point_read
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice

# Which of a list of files this user may act on: a row per permitted file, with the vault's answer.
# Absent means refused, or not there: the same answer on purpose.
_STANDING_OF = (
    "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ? AND asset_id IN (?*)"
)

#: Which of a list of files the viewer may see: the wall's own rule with no filter but those ids
#: (`visible_assets`), the file there and its verdict row showing it. A seek per id.
_VISIBLE_OF = splice(
    "SELECT link.asset_id FROM (SELECT a.id AS asset_id FROM json_each(:ids) j"
    " CROSS JOIN assets a ON a.id = j.value) link WHERE {{SEEN}}",
    SEEN=FILE_SEEN_BY_VIEWER,
)
#: The bytes of those of a list of files this viewer may see, and how many of them have a size.
_SIZES_OF = splice(
    "SELECT COALESCE(SUM(link.size_bytes), 0) AS size_bytes, COUNT(link.size_bytes) AS counted"
    " FROM (SELECT a.id AS asset_id, a.size_bytes FROM json_each(:ids) j"
    " CROSS JOIN assets a ON a.id = j.value) link WHERE {{SEEN}}",
    SEEN=FILE_SEEN_BY_VIEWER,
)

#: How many of a list of files carry each person, Site, collection, photo set, song and tag. NOT
#: scoped: every caller resolves the files through `actionable_of` first, and every write these
#: counts are drawn for is an admin's, so a scope here could never fire. Not for a non-admin.
_TAG_MEMBERSHIPS = (
    "SELECT tag_id AS id, COUNT(*) AS carried FROM asset_tags"
    " WHERE asset_id IN (?*) GROUP BY tag_id"
)
_PERSON_MEMBERSHIPS = (
    "SELECT person_id AS id, COUNT(*) AS carried FROM asset_people"
    " WHERE asset_id IN (?*) GROUP BY person_id"
)
_COLLECTION_MEMBERSHIPS = (
    "SELECT collection_id AS id, COUNT(*) AS carried FROM collection_items"
    " WHERE asset_id IN (?*) GROUP BY collection_id"
)
_PHOTO_SET_MEMBERSHIPS = (
    "SELECT photo_set_id AS id, COUNT(*) AS carried FROM photo_set_items"
    " WHERE asset_id IN (?*) GROUP BY photo_set_id"
)
#: A file carries at most one song, so this is a count of the files on each song.
_SONG_MEMBERSHIPS = (
    "SELECT song_id AS id, COUNT(*) AS carried FROM song_files"
    " WHERE asset_id IN (?*) GROUP BY song_id"
)
#: A file is filed under a username, and a Site holds several, so `COUNT(DISTINCT ...)`.
_SITE_MEMBERSHIPS = (
    "SELECT ac.site_id AS id, COUNT(DISTINCT aa.asset_id) AS carried"
    " FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
    " WHERE aa.asset_id IN (?*) GROUP BY ac.site_id"
)

#: How many pins a wall reads ahead of the page: bounded, so a runaway cannot cost a whole-set order.
MAX_PINS = 500

#: Besides the mark: what they may see, and the index's structure record every write moves.
_WORDS_STAND_ON = point_read(
    "access.words_stand_on",
    "SELECT s.permitted, s.concealed,"
    " (SELECT d.block FROM assets_fts_data d WHERE d.id = 10) AS written"
    " FROM viewer_stats s WHERE s.user_id = ?",
)

_WORD_IDS = "SELECT a.id FROM assets a WHERE "


def _word_ids(where: str) -> str:
    return _WORD_IDS + where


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


def _drive_of(stats: Row | None, *, hidden: bool = False, reveal: int = 1) -> str:
    """Which side a page walks first, from the viewer's stored counts (`drive_for`); for `hidden`
    files alone, from how many of them a vault by `reveal` shows (`hidden_drive_for`)."""
    if hidden:
        shown = 0 if stats is None or not reveal else int(stats["concealed"])
        if reveal and stats is not None and stats["refilling"]:
            shown = _library_of(stats)
        return hidden_drive_for(shown, _library_of(stats))
    return drive_for(_drive_permitted(stats), _library_of(stats))


#: The conditions whose files sit together in every order, a photo set shot together and named in
#: sequence: a walk of the order's index passes every file on one side of them first, however
#: many they are, so their page is always read from their members.
_TOGETHER = frozenset({"photo_sets"})


def _of_few(
    stats: Row | None, stored: Sequence[_Count | None], kept: int | None, asset_filter: AssetFilter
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
    return not walks_order(kept, _library_of(stats))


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


class FileReads(FileFacets, FilePositions):
    """The scoped reads of many files in one go."""

    async def visible_counts(self, viewer: Viewer) -> tuple[int, int]:
        """How many files this viewer may see and how many the vault holds back, in one probe."""
        row = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        if row is None:
            return (0, 0)
        return (int(row["permitted"]), int(row["concealed"]))

    async def words_stand_on(self, viewer: Viewer) -> tuple[int, int, bytes | None]:
        """`visible_counts` and the word index's structure record (None: no index to keep on)."""
        row = await self._db.fetch_one(_WORDS_STAND_ON, (viewer.id,))
        if row is None:
            return (0, 0, None)
        written = None if row["written"] is None else bytes(row["written"])
        return (int(row["permitted"]), int(row["concealed"]), written)

    async def word_matches(self, viewer: Viewer, asset_filter: AssetFilter) -> WordMatches | None:
        """The files among this viewer's own that hold the filter's words, for reads to take as
        `words`; None for an admin, whose words the index answers."""
        words = words_of(asset_filter)
        if viewer.is_admin or words is None:
            return None
        text, leaves = words
        where, bound = AssetFilter(where=AllOf(tuple(map(Where, leaves))), text=text).predicate()
        rows = await self._db.fetch_all(_word_ids(where), bound | {"viewer": viewer.id})
        ids = [str(row["id"]) for row in rows]
        return WordMatches(viewer.id, words, json.dumps(ids), len(ids))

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
        page = await self._pinned(replace(page, asked=_widened(page, shuffle_width)))
        # A shuffle is read position by position only over a share of the library it counts.
        shuffled = not page.arranged and page.asked.sort == "random" and count_total
        counted = await self._totalled(page) if shuffled else None
        # A page begun among the pins takes the rest, then fills from the walk.
        pins_here = page.pinned[offset : offset + limit]
        rows = await self._past_pins(page, counted, limit - len(pins_here))
        shown = (*pins_here, *rows)
        items = [_asset_view(row, viewer) for row in shown]
        if counted is not None:
            total, total_bytes = counted
        elif count_total and (offset > 0 or after is not None or len(shown) == limit):
            total, total_bytes = await self._totalled(page)
        else:
            # A first page that came back short is the whole wall.
            total, total_bytes = offset + len(shown), _bytes_of(shown, self._reveal_named(viewer))
        width = shuffle_bits(page.asked.library) if page.asked.sort == "random" else None
        return AssetPage(items=items, total=total, total_bytes=total_bytes, shuffle_width=width)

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
        where, outer, bound = _narrowed(viewer, asset_filter, words)
        count_where, _, count_bound = _narrowed(viewer, asset_filter, words, whole=True)
        # The stored counts choose the side walked first and answer an unfiltered total.
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        kept = (
            _shown(stored[0], reveal=reveal, named=1, hidden_only=hidden_only)[0]
            if whole and stored and words is None
            else None
        )
        few = _of_few(stats, stored, kept, asset_filter)
        if few and kept is not None:
            # Few files of one stored term: read from their own rows, a kind's off its index.
            where, bound = count_where, count_bound
        elif few and words is None:
            few = not await self._walks_folder(viewer, stats, asset_filter)
        if not few:
            # Many: walked in the order's index, each file tested as the walk passes it.
            where, outer, bound = _narrowed(viewer, asset_filter, words, walked=True)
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
            drive=(
                _drive_of(stats, hidden=hidden_only, reveal=reveal)
                if asked.sort != "random"
                else _sorted_drive_of(stats)
            ),
            few=few,
            # A sequence or a pin in front of the sort costs the whole set: no index answers it.
            arranged=asked.pinned_first or asked.photo_set_id is not None,
            limit=limit,
            offset=offset,
            after=after,
        )

    async def _walks_folder(
        self, viewer: Viewer, stats: Row | None, asset_filter: AssetFilter
    ) -> bool:
        """Whether a page of one `in:` folder and its subtree, alone, walks its order's index:
        sized by the present copies kept under its folders, more than its files where one has
        copies there, which only picks the side and never a total. A folder's files arrive
        together, so they may sit at one end of the order (`_TOGETHER`): it walks only holding
        half the library, where a walk past every other file costs no more than its members."""
        terms = _terms(asset_filter.where)
        if (
            len(terms) != 1
            or not isinstance(terms[0], Where)
            or terms[0].key != "folder"
            or asset_filter.folder_depth is not FolderDepth.SUBTREE
        ):
            return False
        copies = 0
        for folder_id in asset_filter.folder_scope[int(str(terms[0].values[0]))]:
            row = await self._db.fetch_one(_ENTITY_COUNT, (viewer.id, "folder", folder_id))
            copies += 0 if row is None else int(row["permitted"]) + int(row["concealed"])
        return 2 * copies >= _library_of(stats)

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
        return replace(page, pinned=pinned, where=where, outer=outer, seek=seek, arranged=False)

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
        pinned = await self._db.fetch_all(
            assets_query(asked.sort, pins_where, arranged=False, counted=False, drive=drive),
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
        if first:
            ahead = offset + len(first)
        else:
            count_where, _, count_bound = _narrowed(
                viewer, asset_filter, words, AllOf((*pins, Where(mark))), whole=True
            )
            params = self._asked_params(
                viewer,
                asked,
                reveal=reveal,
                limit=1,
                offset=0,
                pinned_first=False,
                bound=count_bound,
            )
            counted = await self._db.fetch_all(assets_count_query(count_where), params)
            ahead = int(counted[0]["total_count"])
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
        )
        return [*first, *then]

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
    ) -> list[Row]:
        """The rows of a page past its pins, walked in the sort's order; none for no room left.
        `positions` reads a shuffled page position by position (`shuffled_query`), from `start`
        where the position of its first row is known (`_shuffle_start`)."""
        if limit <= 0:
            return []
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
        walk = assets_query(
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
        return await self._db.fetch_all(walk, params)

    async def count_visible(self, viewer: Viewer, asset_filter: AssetFilter) -> int:
        """How many files this filter finds for this viewer: the Files wall's own total, no page,
        for a number that opens that wall, read as `visible_assets` reads it."""
        asked = _Asked(DEFAULT_SORT, None, None, None, False, False, None)
        stored, whole, asset_filter = await self._stored_terms(viewer, asset_filter, asked)
        where, bound = asset_filter.predicate(whole=True)
        total, _ = await self._page_total(
            viewer,
            await self._db.fetch_one(_VIEWER_STATS, (viewer.id,)),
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

    async def visible_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> set[str]:
        """Which of these files this viewer may see: the ids `assets_of` keys, by a membership test
        bounded by the caller's list, never a page, which the page cap would cut short."""
        wanted = sorted(set(asset_ids))
        if not wanted:
            return set()
        rows = await self._db.fetch_all(_VISIBLE_OF, {"ids": json.dumps(wanted)} | seen_by(viewer))
        return {str(row["asset_id"]) for row in rows}

    async def sizes_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> tuple[int, int]:
        """The bytes of these files this viewer may see and how many of them had a size, in one
        statement; a file the vault holds back counts only while the vault is open."""
        wanted = sorted(set(asset_ids))
        if not wanted:
            return 0, 0
        shown = {"viewer": viewer.id, "reveal": 1 if viewer.show_hidden else 0}
        # An aggregate with no grouping: always exactly one row.
        (row,) = await self._db.fetch_all(_SIZES_OF, {"ids": json.dumps(wanted)} | shown)
        return int(row["size_bytes"]), int(row["counted"])

    async def assets_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, AssetView]:
        """The rows for these ids that this viewer may see, keyed by id, a page at a time. Absent
        means not allowed or not there, and a caller must not tell those apart."""
        wanted = sorted(set(asset_ids))
        found: dict[str, AssetView] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            page = await self.visible_assets(
                viewer,
                limit=len(chunk),
                asset_filter=AssetFilter(where=Where("assets", tuple(chunk))),
            )
            found.update((item.asset.id, item) for item in page.items)
        return found

    async def newest_under_usernames(
        self, viewer: Viewer, username_ids: Sequence[str]
    ) -> dict[str, str]:
        """The newest file this viewer may see under each of these usernames, through the wall's own
        statement, keyed by username. Absent means nothing to see or no such username, alike."""
        wanted = [one for one in dict.fromkeys(username_ids) if _is_object_id(one)]
        if not wanted:
            return {}
        # The seek is by username, so the filter names nothing more.
        where, bound = AssetFilter().predicate()
        rows = await self._db.fetch_all(
            newest_filed_query(where),
            self._params(
                viewer,
                asset_id=None,
                reveal=self._reveal_existence(viewer),
                limit=len(wanted),
                offset=0,
                bound=bound,
            )
            | {"newest_of": json.dumps(wanted)},
        )
        return {str(row["username_id"]): str(row["asset_id"]) for row in rows}

    async def standing_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, bool]:
        """Which of these files this viewer may be shown, each with whether their vault conceals
        it; absent means not allowed or not there, alike, and a concealed file is present only where
        the grid would show it. `actionable_of`'s probe without the reasons or the denial log, for a
        screen deciding what to draw; `assets_of` when a name or a size is wanted."""
        revealed = self._reveal_existence(viewer) == 1
        standing = await self._standing(viewer, asset_ids)
        return {one: hidden for one, hidden in standing.items() if revealed or not hidden}

    async def _standing(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, bool]:
        """Each of these files this viewer is permitted, with whether their vault conceals it."""
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if _is_object_id(asset_id)]
        standing: dict[str, bool] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            sql, values = in_clause(_STANDING_OF, chunk)
            rows = await self._db.fetch_all(sql, [viewer.id, *values])
            standing.update((str(row["asset_id"]), bool(row["concealed"])) for row in rows)
        return standing

    async def actionable_of(self, viewer: Viewer, asset_ids: Sequence[str]) -> Actionable:
        """Which of these a viewer may WRITE to, and why not for the rest: the batch form of
        `open_asset`, so a write over a selection has the whole answer before it writes. A viewer
        may act on exactly what they may open; an id only THEIR open vault shows is concealed by
        their own lock, anything else absent is refused. A refusal is logged, a concealment is not.
        """
        standing = await self._standing(viewer, asset_ids)
        allowed: list[str] = []
        concealed: list[str] = []
        refused: list[str] = []
        # The caller's order, de-duplicated: two mentions of one id are one item.
        for asset_id in dict.fromkeys(asset_ids):
            hidden = standing.get(asset_id)
            if hidden is None:
                self._log_denied(viewer, asset_id)
                refused.append(asset_id)
            elif hidden and not viewer.show_hidden:
                concealed.append(asset_id)
            else:
                allowed.append(asset_id)
        return Actionable(
            allowed=tuple(allowed), concealed=tuple(concealed), refused=tuple(refused)
        )

    async def memberships_of(self, asset_ids: Sequence[str]) -> Memberships:
        """How many of these files carry each person, Site, collection, photo set, song and tag:
        what a picker needs to draw a tick or a half tick.

        **Hand it only ids `actionable_of` allowed.** It takes no viewer, so nobody can read a scope
        into it (the statements say why there is none). Paged: a selection runs to thousands."""
        wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if _is_object_id(asset_id)]
        tallies: list[dict[str, int]] = [{}, {}, {}, {}, {}, {}]
        statements = (
            _PERSON_MEMBERSHIPS,
            _SITE_MEMBERSHIPS,
            _COLLECTION_MEMBERSHIPS,
            _PHOTO_SET_MEMBERSHIPS,
            _TAG_MEMBERSHIPS,
            _SONG_MEMBERSHIPS,
        )
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            for tally, statement in zip(tallies, statements, strict=True):
                sql, values = in_clause(statement, chunk)
                for row in await self._db.fetch_all(sql, values):
                    # Added rather than assigned: a selection wider than one page is several
                    # statements, and each answers about its own page only.
                    tally[str(row["id"])] = tally.get(str(row["id"]), 0) + int(row["carried"])
        people, sites, collections, photo_sets, tags, songs = tallies
        return Memberships(
            people=people,
            sites=sites,
            collections=collections,
            photo_sets=photo_sets,
            tags=tags,
            songs=songs,
        )

    async def waiting_piles(
        self,
        viewer: Viewer,
        status: str,
        *,
        limit: int,
        offset: int,
        floor: int = 1,
        ceiling: int = 0,
    ) -> tuple[list[tuple[str, int]], int]:
        """One page of the groups waiting, each with how many faces this viewer may see, and the
        total, from one statement so the two agree. `floor` and `ceiling` bound a group by the faces
        this viewer may see; one and no ceiling is every group."""
        size = max(1, min(limit, MAX_PAGE_SIZE))
        rows = await self._db.fetch_all(
            waiting_pile_page_query(),
            self._waiting(viewer, status, floor, ceiling, limit=size, offset=max(0, offset)),
        )
        page = [(str(row["pile_id"]), int(row["visible"])) for row in rows]
        return page, int(rows[0]["total_count"]) if rows else 0

    async def waiting_pile_count(
        self, viewer: Viewer, status: str, *, floor: int = 1, ceiling: int = 0
    ) -> int:
        """How many groups `waiting_piles` pages through for these bounds, and nothing else."""
        rows = await self._db.fetch_all(
            waiting_pile_count_query(), self._waiting(viewer, status, floor, ceiling)
        )
        return int(rows[0]["total_count"])

    async def waiting_pile_position(
        self,
        viewer: Viewer,
        status: str,
        pile_id: str,
        *,
        floor: int = 1,
        ceiling: int = 0,
    ) -> int | None:
        """How far down that wall a group sits, counting from zero, or None: for a group not there,
        one this viewer may see nothing of, and one outside `waiting_piles`' own `floor` and
        `ceiling`, alike."""
        if not _is_object_id(pile_id):
            return None
        rows = await self._db.fetch_all(
            waiting_pile_position_query(),
            self._waiting(viewer, status, floor, ceiling, pile_id=pile_id),
        )
        return int(rows[0]["position"]) - 1 if rows else None

    def _waiting(
        self, viewer: Viewer, status: str, floor: int, ceiling: int, **more: object
    ) -> dict[str, object]:
        """The bindings every read of the groups waiting takes, so the three bound one wall;
        `more` (a page's `limit` and `offset`, a `pile_id`) is laid over them."""
        _where, bound = NO_FILTER.predicate()
        piles = {
            "pile_status": status,
            "pile_floor": max(1, floor),
            "pile_ceiling": max(0, ceiling),
        }
        reveal = self._reveal_existence(viewer)
        held = self._params(viewer, asset_id=None, reveal=reveal, limit=1, offset=0, bound=bound)
        return {**held, **piles, **more}

    async def names_on_disk(self, viewer: Viewer, asset_ids: Sequence[str]) -> dict[str, str]:
        """What each of these files is called now (a renamed file keeps its `original_filename`),
        keyed by asset id: the first present copy's relative path, as `locate` serves, not the
        resolved one, which can be a content address. Absent means not allowed, not there or no
        copy present, alike."""
        allowed = await self.assets_of(viewer, asset_ids)
        if not allowed:
            return {}
        names: dict[str, str] = {}
        wanted = sorted(allowed)
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            rows = await self._db.fetch_all(_PRESENT_LOCATIONS_OF_ASSETS, (json.dumps(chunk),))
            for row in rows:
                names.setdefault(str(row["asset_id"]), PurePosixPath(str(row["rel_path"])).name)
        return names
