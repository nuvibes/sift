# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.constraints import (
    NO_FILTER,
    AssetFilter,
)
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.entities import (
    ENTITY_SORT_SEEN,
    _entity_sort,
    loops_position,
    loops_query,
)
from sift.kernel.access.repository.views import (
    LoopPage,
    LoopView,
    _is_object_id,
    _like_anywhere,
    _loop_from_row,
)
from sift.kernel.access.repository.wall_loops import LoopsOf
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE


def _which(asset_id: str | None) -> LoopsOf:
    return LoopsOf.EVERY_FILE if asset_id is None else LoopsOf.ONE_FILE


class LoopReads(RepositoryCore):
    async def list_loops(
        self,
        viewer: Viewer,
        *,
        limit: int = 20,
        offset: int = 0,
        sort: str = ENTITY_SORT_SEEN,
        asset_id: str | None = None,
        asset_filter: AssetFilter = NO_FILTER,
        tag: str | None = None,
        called: str | None = None,
    ) -> LoopPage:
        if limit < 1:
            raise ValueError("a loop list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)
        if offset < 0:
            raise ValueError("a page cannot start before the first row")

        where, bound = asset_filter.predicate()
        rows = await self._db.fetch_all(
            loops_query(where, _which(asset_id)),
            {
                **bound,
                **self._loop_params(
                    viewer,
                    loop_id=None,
                    asset_id=asset_id,
                    limit=limit,
                    offset=offset,
                    sort=sort,
                    loop_tag=tag,
                    called=called,
                ),
            },
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return LoopPage(items=[_loop_from_row(row, viewer) for row in rows], total=total)

    async def visible_loop(self, viewer: Viewer, loop_id: str) -> LoopView | None:
        where, bound = NO_FILTER.predicate()
        rows = await self._db.fetch_all(
            loops_query(where, LoopsOf.ITSELF),
            {
                **bound,
                **self._loop_params(
                    viewer, loop_id=loop_id, asset_id=None, limit=1, offset=0, sort=ENTITY_SORT_SEEN
                ),
            },
        )
        return _loop_from_row(rows[0], viewer) if rows else None

    def _loop_params(
        self,
        viewer: Viewer,
        *,
        loop_id: str | None,
        asset_id: str | None,
        limit: int,
        offset: int = 0,
        sort: str = ENTITY_SORT_SEEN,
        loop_tag: str | None = None,
        called: str | None = None,
    ) -> dict[str, object]:
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            "loop_id": loop_id,
            "loop_asset_id": asset_id,
            "loop_tag": loop_tag,
            "loop_called": _like_anywhere(called) if called else None,
            "entity_sort": _entity_sort(sort),
            "limit": limit,
            "offset": offset,
        }

    async def position_of_loop(
        self,
        viewer: Viewer,
        loop_id: str,
        *,
        sort: str = ENTITY_SORT_SEEN,
        asset_id: str | None = None,
        asset_filter: AssetFilter = NO_FILTER,
        tag: str | None = None,
        called: str | None = None,
    ) -> int | None:
        if not _is_object_id(loop_id):
            return None

        where, bound = asset_filter.predicate()
        rows = await self._db.fetch_all(
            loops_position(where, _which(asset_id)),
            {
                **bound,
                **self._loop_params(
                    viewer,
                    loop_id=None,
                    asset_id=asset_id,
                    limit=1,
                    sort=sort,
                    loop_tag=tag,
                    called=called,
                ),
                "position_of": loop_id,
            },
        )
        if not rows:
            return None
        return int(rows[0]["position"]) - 1
