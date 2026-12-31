# SPDX-License-Identifier: AGPL-3.0-or-later
"""How far into a wall of files one file sits: counted from the nearer end where the order has an
index, keyed in memory for a shuffle, the viewer's keyed files first for a sort their own key
leads, and ranked whole for the rest."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.repository.asset_orders import (
    RELEVANCE,
    shuffle_binds,
    shuffle_keys,
    their_order,
)
from sift.kernel.access.repository.asset_positions import (
    CONCEALED_ROWS,
    EDITED_CONCEALED_BEFORE,
    EDITED_LIBRARY_BEFORE,
    LIBRARY_ROWS,
    concealed_side_query,
    edited_before_query,
    library_before_query,
    member_count_query,
    position_counts,
    position_query,
    rows_query,
)
from sift.kernel.access.repository.assets import (
    DEFAULT_SORT,
    KEYED_FIRST,
    SEEKABLE_SORTS,
    assets_count_query,
    seek_anchor,
    seek_sides,
)
from sift.kernel.access.repository.read_file_counts import (
    _VIEWER_STATS,
    WordMatches,
    _Asked,
    _library_of,
    _narrowed,
    _sorted_drive_of,
    _walk_library,
    listed_now,
)
from sift.kernel.access.repository.read_their_shuffles import (
    SHUFFLED,
    TheirShuffles,
    their_sort,
)
from sift.kernel.access.repository.views import _is_object_id
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_settled import ANY_OWED
from sift.kernel.db import Row, point_read
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:
    import numpy.typing as npt

# The keyed files of a filter that a sort puts after one row: the filter's predicate and the sort's
# far side, both fixed fragments binding their values by name.
_KEYED_AFTER = "{{KEYED}}\n AND ({{AFTER}})"


#: An edited file's place in the Edited sort's order: its moment and its own key after it.
_EDITED_ANCHOR = (
    "SELECT e.edited_at, a.added_at FROM asset_edits e"
    " JOIN assets a ON a.id = e.asset_id WHERE e.asset_id = ?"
)

#: The sorts a viewer's own key leads whose place is counted, not ranked (`_keyed_position`).
_KEYED_COUNTED = frozenset(KEYED_FIRST)

#: The orders a place is counted in by keying the wall's row numbers in memory (`_shuffled_position`).
_KEYED_IN_MEMORY = frozenset({"random"})

_IDS_OF_ROWS = "SELECT id FROM assets WHERE rowid IN (SELECT value FROM json_each(?))"


# The viewer's kept total as it now stands, and whether a write still owes files to any total.
_KEPT_NOW = point_read(
    "access.kept_total_now",
    splice(
        "SELECT COALESCE(s.permitted, 0) AS permitted, COALESCE(s.concealed, 0) AS concealed,"
        " EXISTS ({{OWED}}) AS owed"
        " FROM (SELECT ? AS user_id) v LEFT JOIN {{KEPT}} s ON s.user_id = v.user_id",
        KEPT=kept_counts(CountsOf.LIBRARY, *FILES, reader=None),
        OWED=ANY_OWED,
    ),
)


def _row_numbers(row: Row | None) -> npt.NDArray[np.int64]:
    """The row numbers one `row_numbers` text holds (`asset_positions.LIBRARY_ROWS`), none for no
    text."""
    text = None if row is None else row["row_numbers"]
    if not text:
        return np.zeros(0, dtype=np.int64)
    return np.array(str(text).split(","), dtype=np.int64)


class FilePositions(TheirShuffles):
    """A file's place on a wall of files."""

    async def position_of(
        self,
        viewer: Viewer,
        asset_id: str,
        *,
        tag_id: str | None = None,
        collection_id: str | None = None,
        photo_set_id: str | None = None,
        hidden_only: bool = False,
        pinned_first: bool = False,
        asset_filter: AssetFilter = NO_FILTER,
        sort: str = DEFAULT_SORT,
        seed: int | None = None,
        shuffle_width: int | None = None,
        words: WordMatches | None = None,
    ) -> int | None:
        """How far into these results one file sits, from zero, with `visible_assets`' arguments.
        None alike for a file not there, not visible or not in them: a link cannot probe."""
        # A non-id matches nothing, never bound as NULL, which would read as "no filter".
        if not _is_object_id(asset_id):
            return None

        sort = their_sort(viewer, sort, photo_set_id)
        stats = await self._db.fetch_one(_VIEWER_STATS, (viewer.id,))
        asset_filter = listed_now(asset_filter, stats)
        if sort == SHUFFLED and not viewer.is_admin:
            wall = _Asked(sort, tag_id, collection_id, None, hidden_only, pinned_first, seed)
            width = self._their_width(viewer, stats, shuffle_width)
            return await self._their_shuffled_place(
                viewer, asset_id, wall, asset_filter, words, width
            )
        # An admin's kind is listed off its index; anybody else's files are each asked theirs.
        listed = viewer.is_admin
        where, bound = asset_filter.predicate(whole=listed)
        if sort == RELEVANCE and words is not None and words.ranked:
            # The page's own ranking, or the place is one in another order.
            where, _, bound = _narrowed(viewer, asset_filter, words, whole=listed)
        asked = _Asked(sort, tag_id, collection_id, None, hidden_only, False, seed)
        if sort in _KEYED_IN_MEMORY and not pinned_first and photo_set_id is None:
            return await self._shuffled_position(
                viewer, stats, asset_id, asked, asset_filter, where, bound, shuffle_width
            )
        if sort in SEEKABLE_SORTS and not pinned_first and photo_set_id is None:
            return await self._counted_position(
                viewer, stats, asset_id, asked, asset_filter, where, bound, shuffle_width
            )
        if sort in _KEYED_COUNTED and not pinned_first and photo_set_id is None:
            return await self._keyed_position(
                viewer, stats, asset_id, asked, asset_filter, where, bound
            )
        rows = await self._db.fetch_all(
            position_query(sort, where),
            self._params(
                viewer,
                asset_id=None,
                reveal=self._reveal_existence(viewer),
                # Bound because the statement names them; the window ranks the whole set.
                limit=1,
                offset=0,
                tag_id=tag_id,
                collection_id=collection_id,
                photo_set_id=photo_set_id,
                hidden_only=hidden_only,
                # The page's own ordering, pins and shuffle included, or the anchor lands wrong.
                pinned_first=pinned_first,
                seed=seed,
                library=(
                    _walk_library(sort, shuffle_width, _library_of(stats))
                    if sort == "random"
                    else None
                ),
                bound=bound,
            )
            | {"position_of": asset_id, "reveal_named": self._reveal_named(viewer)},
        )
        if not rows:
            return None
        # ROW_NUMBER counts from one and an offset from zero: converted here, once.
        return int(rows[0]["position"]) - 1

    async def _counted_position(
        self,
        viewer: Viewer,
        stats: Row | None,
        asset_id: str,
        asked: _Asked,
        asset_filter: AssetFilter,
        where: str,
        bound: dict[str, object],
        shuffle_width: int | None,
    ) -> int | None:
        """A file's place in an order the page continues from a row (`SEEKABLE_SORTS`), counted
        from the nearer end of it (`_rows_before`)."""
        asked = replace(asked, library=_walk_library(asked.sort, shuffle_width, _library_of(stats)))
        return await self._rows_before(
            viewer, stats, asset_id, asked, asked.sort, asset_filter, where, bound
        )

    async def _shuffled_position(
        self,
        viewer: Viewer,
        stats: Row | None,
        asset_id: str,
        asked: _Asked,
        asset_filter: AssetFilter,
        where: str,
        bound: dict[str, object],
        shuffle_width: int | None,
    ) -> int | None:
        """A file's place in a shuffle: the wall's row numbers read as one value and keyed in memory
        (`shuffle_keys`), the files keyed before it counted. No index holds a key that follows the
        seed, so the engine would work out each file's key a step at a time."""
        anchor = await self._db.fetch_one(seek_anchor(asked.sort), (asset_id,))
        if anchor is None:
            return None
        asked = replace(asked, library=_walk_library(asked.sort, shuffle_width, _library_of(stats)))
        reveal = self._reveal_existence(viewer)
        params = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound=bound
        )
        held = await self._db.fetch_one(
            member_count_query(where), params | {"position_of": asset_id}
        )
        if held is None or not int(held["total_count"]):
            return None
        every = await self._sees_every_file(viewer, stats, asked, asset_filter)
        rows = await self._wall_rows(viewer, stats, where, params, every_file=every)
        binds = shuffle_binds(asked.seed, asked.library)
        mine = int(anchor["key"])
        keys = shuffle_keys(rows, binds)
        key = int(shuffle_keys(np.array([mine], dtype=np.int64), binds)[0])
        before = int(np.count_nonzero(keys < key))
        tied = rows[(keys == key) & (rows != mine)]
        if tied.size:
            # Row numbers past a carried width share keys; the id settles them, as the order does.
            ids = await self._db.fetch_all(_IDS_OF_ROWS, (json.dumps(tied.tolist()),))
            before += sum(1 for row in ids if str(row["id"]) < asset_id)
        return before

    async def _wall_rows(
        self,
        viewer: Viewer,
        stats: Row | None,
        where: str,
        params: Mapping[str, object],
        *,
        every_file: bool,
    ) -> npt.NDArray[np.int64]:
        """The row numbers of every file a wall shows: the library's own, less the vault's while it
        is shut, where the wall is every file (`_sees_every_file`); else through its seams."""
        if every_file:
            rows = _row_numbers(await self._db.fetch_one(LIBRARY_ROWS))
            if self._reveal_existence(viewer) == 0 and stats is not None and stats["concealed"]:
                held = await self._db.fetch_one(CONCEALED_ROWS, {"viewer": viewer.id})
                rows = np.setdiff1d(rows, _row_numbers(held), assume_unique=True)
            return rows
        statement = rows_query(where, _sorted_drive_of(stats))
        return _row_numbers(await self._db.fetch_one(statement, params))

    async def _shuffle_start(
        self,
        viewer: Viewer,
        stats: Row | None,
        asked: _Asked,
        where: str,
        params: Mapping[str, object],
        *,
        every_file: bool,
        offset: int,
    ) -> int:
        """The position of a shuffled page's first row: the `offset`-th smallest key of the wall's
        row numbers keyed in memory, or past the last position where the wall is shorter."""
        rows = await self._wall_rows(viewer, stats, where, params, every_file=every_file)
        binds = shuffle_binds(asked.seed, asked.library)
        if offset >= rows.size:
            return binds["shuffle_mask"] + 1
        return int(np.partition(shuffle_keys(rows, binds), offset)[offset])

    async def _rows_before(
        self,
        viewer: Viewer,
        stats: Row | None,
        asset_id: str,
        asked: _Asked,
        order: str,
        asset_filter: AssetFilter,
        where: str,
        bound: dict[str, object],
    ) -> int | None:
        """How many of the files `where` keeps come before this one under `order`, or None where
        it keeps no such file, counted on whichever side of it is the shorter walk; the far side is
        the total less the near, less the file itself, while the total holds (`_from_the_end`). Off an order's index each side walks every
        file on it, kept or not, so the library's own files either side say which (`_nearer_side`)."""
        anchor = None
        if order in SEEKABLE_SORTS:
            anchor = await self._db.fetch_one(seek_anchor(order), (asset_id,))
            if anchor is None:
                return None
        reveal = self._reveal_existence(viewer)
        params = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound=bound
        )
        theirs = their_order(order, admin=viewer.is_admin)
        member, after, before = position_counts(order, where)
        inside = await self._db.fetch_all(member, params | {"position_of": asset_id})
        if not inside or int(inside[0]["total_count"]) == 0:
            return None
        seek = params | {
            "after_key": None if anchor is None else anchor["key"],
            "after_id": asset_id,
        }
        if stats is not None and stats["refilling"]:
            # The kept total reads low until the refill ends, so no place is counted off it.
            counted = await self._db.fetch_all(before, seek | {"cap": -1})
            return int(counted[0]["total_count"])
        total, _ = await self._page_total(
            viewer, stats, asset_filter, asked, where, bound, reveal=reveal, limit=1, offset=0
        )
        if theirs is not None:
            # Their own files either side, each asked the filter as the count passes it, counted
            # no further than half of what the wall keeps.
            walked, asked_of = asset_filter.predicate(walked=True)
            _, after, before = position_counts(order, walked, theirs)
            seek = seek | asked_of
            near = await self._db.fetch_all(before, seek | {"cap": total // 2 + 1})
            ahead = int(near[0]["total_count"])
            if ahead <= total // 2:
                return ahead
            far = await self._db.fetch_all(after, seek | {"cap": -1})
            behind = int(far[0]["total_count"])
            return await self._from_the_end(viewer, stats, total, behind, before, seek)
        nearer, library_before = await self._nearer_side(order, seek, _library_of(stats))
        side = await self._every_file_side(
            viewer, stats, asked, asset_filter, order, seek, nearer, library_before
        )
        if side is None:
            counted = await self._db.fetch_all(before if nearer else after, seek | {"cap": -1})
            side = int(counted[0]["total_count"])
        if nearer:
            return side
        return await self._from_the_end(viewer, stats, total, side, before, seek)

    async def _from_the_end(
        self,
        viewer: Viewer,
        stats: Row | None,
        total: int,
        after: int,
        before: str,
        seek: dict[str, object],
    ) -> int:
        """A file's place from how many come `after` it, or the files `before` it counted whole
        where the total is not the wall's: files are owed to it, or it moved under the count."""
        now = await self._db.fetch_one(_KEPT_NOW, (viewer.id,))
        place = total - after - 1
        read = (0, 0) if stats is None else (stats["permitted"], stats["concealed"])
        kept = now is not None and not now["owed"] and (now["permitted"], now["concealed"]) == read
        if kept and place >= 0:
            return place
        counted = await self._db.fetch_all(before, seek | {"cap": -1})
        return int(counted[0]["total_count"])

    async def _nearer_side(
        self, order: str, seek: dict[str, object], library: int
    ) -> tuple[bool, int]:
        """Whether the library's files before a row under `order` are the fewer, counted off the
        order's own index no further than half the library, and that count, whole where they are."""
        statement = library_before_query(order)
        cap = library // 2 + 1
        counted = await self._db.fetch_all(statement, seek | {"cap": cap})
        files = int(counted[0]["total_count"])
        return files < cap, files

    async def _every_file_side(
        self,
        viewer: Viewer,
        stats: Row | None,
        asked: _Asked,
        asset_filter: AssetFilter,
        order: str,
        seek: dict[str, object],
        nearer: bool,
        library_before: int,
    ) -> int | None:
        """The wall's files on the nearer side of a row, where the wall is every file
        (`_sees_every_file`): the library's own files there, off the order's index, less the
        vault's while it is shut, with no verdict read per file. None otherwise."""
        if not await self._sees_every_file(viewer, stats, asked, asset_filter):
            return None
        side = library_before
        if not nearer:
            statement = library_before_query(order, before=False)
            counted = await self._db.fetch_all(statement, seek | {"cap": -1})
            side = int(counted[0]["total_count"])
        return side - await self._held_back(
            viewer, stats, concealed_side_query(order, before=nearer), seek
        )

    async def _held_back(
        self, viewer: Viewer, stats: Row | None, statement: str, params: dict[str, object]
    ) -> int:
        """How many of a side's files the shut vault holds back (`statement` counts them), or
        none while it shows them."""
        if stats is None or self._reveal_existence(viewer) == 1 or int(stats["concealed"]) == 0:
            return 0
        held = await self._db.fetch_all(statement, params)
        return int(held[0]["total_count"])

    async def _edited_before(
        self,
        viewer: Viewer,
        stats: Row | None,
        asked: _Asked,
        asset_filter: AssetFilter,
        keyed_where: str,
        seek: dict[str, object],
    ) -> int:
        """How many edited files of a wall come before an edited one under the Edited sort."""
        kept = their_order(asked.sort, admin=viewer.is_admin)
        if kept is not None:
            # Their own edited files before it, off their own keys.
            walked, asked_of = asset_filter.predicate(walked=True)
            ahead = await self._db.fetch_all(edited_before_query(walked, kept[0]), seek | asked_of)
            return int(ahead[0]["total_count"])
        if await self._sees_every_file(viewer, stats, asked, asset_filter):
            # Every edited file is on the wall: their moments' index counts them.
            ahead = await self._db.fetch_all(EDITED_LIBRARY_BEFORE, seek)
            held = await self._held_back(viewer, stats, EDITED_CONCEALED_BEFORE, seek)
            return int(ahead[0]["total_count"]) - held
        ahead = await self._db.fetch_all(edited_before_query(keyed_where), seek)
        return int(ahead[0]["total_count"])

    async def _keyed_position(
        self,
        viewer: Viewer,
        stats: Row | None,
        asset_id: str,
        asked: _Asked,
        asset_filter: AssetFilter,
        where: str,
        bound: dict[str, object],
    ) -> int | None:
        """A file's place under a sort this viewer's own key leads (`KEYED_FIRST`): a keyed file's
        place among the keyed files alone, ranked, or for Edited, whose keyed files are every file
        ever edited, counted off their moments' index; any other's, every keyed file and then its
        place among the rest in their own order, counted from the nearer end."""
        mark, rest = KEYED_FIRST[asked.sort]
        listed = viewer.is_admin
        keyed_where, keyed_bound = asset_filter.also(Where(mark)).predicate(whole=listed)
        reveal = self._reveal_existence(viewer)
        keyed = self._asked_params(
            viewer, asked, reveal=reveal, limit=1, offset=0, pinned_first=False, bound=keyed_bound
        )
        if asked.sort == "edited":
            moment = await self._db.fetch_one(_EDITED_ANCHOR, (asset_id,))
            if moment is not None:
                inside = await self._db.fetch_all(
                    member_count_query(keyed_where), keyed | {"position_of": asset_id}
                )
                if not inside or int(inside[0]["total_count"]) == 0:
                    return None
                seek = keyed | {
                    "edited_key": moment["edited_at"],
                    "after_key": moment["added_at"],
                    "after_id": asset_id,
                }
                return await self._edited_before(
                    viewer, stats, asked, asset_filter, keyed_where, seek
                )
        else:
            # The file's own row first: a file nobody keyed is ranked among no keyed files.
            keyed_here = await self._db.fetch_all(
                member_count_query(keyed_where), keyed | {"position_of": asset_id}
            )
            ranked = (
                await self._db.fetch_all(
                    position_query(asked.sort, keyed_where, arranged=False),
                    keyed | {"position_of": asset_id},
                )
                if keyed_here and int(keyed_here[0]["total_count"])
                else []
            )
            if ranked:
                return int(ranked[0]["position"]) - 1
        among = await self._rows_before(
            viewer, stats, asset_id, asked, rest, asset_filter, where, bound
        )
        if among is None:
            return None
        # Every keyed file comes first, so those the rest's order puts after this one come before
        # it too: one count of the keyed files themselves, not the rest's index over the library.
        after = assets_count_query(
            splice(_KEYED_AFTER, KEYED=keyed_where, AFTER=seek_sides(rest)[0])
        )
        kept = their_order(asked.sort, admin=viewer.is_admin)
        if kept is not None:
            # Off their own keyed files, the key's condition left out with the list it reads.
            walked, asked_of = asset_filter.predicate(walked=True)
            after = assets_count_query(
                splice(_KEYED_AFTER, KEYED=walked, AFTER=seek_sides(rest)[0]), kept[0]
            )
            keyed = keyed | asked_of
        anchor = (
            await self._db.fetch_one(seek_anchor(rest), (asset_id,))
            if rest in SEEKABLE_SORTS
            else None
        )
        passed = await self._db.fetch_all(
            after,
            keyed | {"after_key": None if anchor is None else anchor["key"], "after_id": asset_id},
        )
        return among + int(passed[0]["total_count"])
