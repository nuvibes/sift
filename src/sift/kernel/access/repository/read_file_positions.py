# SPDX-License-Identifier: AGPL-3.0-or-later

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

_KEYED_AFTER = "{{KEYED}}\n AND ({{AFTER}})"


_EDITED_ANCHOR = (
    "SELECT e.edited_at, a.added_at FROM asset_edits e"
    " JOIN assets a ON a.id = e.asset_id WHERE e.asset_id = ?"
)

_KEYED_COUNTED = frozenset(KEYED_FIRST)

_KEYED_IN_MEMORY = frozenset({"random"})

_IDS_OF_ROWS = "SELECT id FROM assets WHERE rowid IN (SELECT value FROM json_each(?))"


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
    text = None if row is None else row["row_numbers"]
    if not text:
        return np.zeros(0, dtype=np.int64)
    return np.array(str(text).split(","), dtype=np.int64)


class FilePositions(TheirShuffles):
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
        listed = viewer.is_admin
        where, bound = asset_filter.predicate(whole=listed)
        if sort == RELEVANCE and words is not None and words.ranked:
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
                limit=1,
                offset=0,
                tag_id=tag_id,
                collection_id=collection_id,
                photo_set_id=photo_set_id,
                hidden_only=hidden_only,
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
            counted = await self._db.fetch_all(before, seek | {"cap": -1})
            return int(counted[0]["total_count"])
        total, _ = await self._page_total(
            viewer, stats, asset_filter, asked, where, bound, reveal=reveal, limit=1, offset=0
        )
        if theirs is not None:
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
        kept = their_order(asked.sort, admin=viewer.is_admin)
        if kept is not None:
            walked, asked_of = asset_filter.predicate(walked=True)
            ahead = await self._db.fetch_all(edited_before_query(walked, kept[0]), seek | asked_of)
            return int(ahead[0]["total_count"])
        if await self._sees_every_file(viewer, stats, asked, asset_filter):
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
        after = assets_count_query(
            splice(_KEYED_AFTER, KEYED=keyed_where, AFTER=seek_sides(rest)[0])
        )
        kept = their_order(asked.sort, admin=viewer.is_admin)
        if kept is not None:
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
