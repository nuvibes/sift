# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access.constraints import (
    NO_FILTER,
    NO_NARROWING,
    AssetFilter,
    EntityNarrowing,
)
from sift.kernel.access.kept_counts import only_in_hidden
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.entities import (
    ENTITY_SORT_SEEN,
    _entity_sort,
    photo_sets_position,
    photo_sets_query,
)
from sift.kernel.access.repository.views import (
    FacetCount,
    PhotoSetPage,
    PhotoSetView,
    _is_object_id,
    _like_anywhere,
    _like_prefix,
    _photo_set_from_row,
)
from sift.kernel.access.repository.wall_photo_sets import PHOTO_SET_BY_ID
from sift.kernel.access.repository.walls import (
    hidden_by,
    own_tags_of,
    plain_order,
    shown,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE

_KEPT_SET = only_in_hidden(reader=":viewer", kind="'photo_set'", object_id="ps.id")
_NAMES_OF_SHOWN = (
    "SELECT ps.id AS id, ps.name AS name FROM photo_sets ps"  # noqa: S608
    " WHERE ps.id IN (SELECT value FROM json_each(:ids))"
    f" AND {not_being_deleted('ps.id')}"
    f" AND {shown('photo_set', 'ps')}"
    " AND (:reveal_named = 1 OR ("
    f"ps.id NOT IN ({hidden_by('photo_set_user_state', 'photo_set_id')})"
    f" AND NOT EXISTS (SELECT 1 FROM {_KEPT_SET} hc WHERE hc.user_id = :viewer"
    " AND hc.kind = 'photo_set' AND hc.object_id = ps.id"
    " AND hc.concealed > 0 AND hc.permitted <= hc.concealed)))"
)


class PhotoSetReads(RepositoryCore):
    async def photo_set_facets(
        self,
        viewer: Viewer,
        facet: str,
        *,
        limit: int = 24,
        prefix: str = "",
        anywhere: bool = False,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        match: str | None = None,
    ) -> list[FacetCount]:
        return await self._entity_facets(
            "photo_set",
            facet,
            asset_filter=asset_filter,
            narrowing=narrowing,
            match=match,
            params=self._photo_set_params(
                viewer,
                photo_set_id=None,
                prefix=prefix,
                anywhere=anywhere,
                limit=max(1, min(limit, MAX_PAGE_SIZE)),
                asset_filter=asset_filter,
            ),
        )

    async def list_photo_sets(
        self,
        viewer: Viewer,
        prefix: str = "",
        *,
        limit: int = 20,
        offset: int = 0,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> PhotoSetPage:
        if limit < 1:
            raise ValueError("a photo set list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)
        if offset < 0:
            raise ValueError("a page cannot start before the first row")

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        params = self._photo_set_params(
            viewer,
            photo_set_id=None,
            prefix=prefix,
            anywhere=anywhere,
            limit=limit,
            offset=offset,
            sort=sort,
            asset_filter=asset_filter,
            count_narrowed=count_narrowed,
        )
        rows = await self._db.fetch_all(
            photo_sets_query(
                where, narrowed, plain=plain_order(params, "photo_set_id", "own_tags")
            ),
            {**bound, **picked, **params},
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return PhotoSetPage(items=[_photo_set_from_row(row) for row in rows], total=total)

    async def visible_photo_set(self, viewer: Viewer, photo_set_id: str) -> PhotoSetView | None:
        _where, bound = NO_FILTER.predicate()
        rows = await self._db.fetch_all(
            PHOTO_SET_BY_ID,
            {
                **bound,
                **self._photo_set_params(
                    viewer, photo_set_id=photo_set_id, limit=1, offset=0, sort=ENTITY_SORT_SEEN
                ),
            },
        )
        return _photo_set_from_row(rows[0]) if rows else None

    async def photo_set_names(self, viewer: Viewer, photo_set_ids: Sequence[str]) -> dict[str, str]:
        wanted = [one for one in dict.fromkeys(photo_set_ids) if _is_object_id(one)]
        named: dict[str, str] = {}
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            rows = await self._db.fetch_all(
                # nosemgrep: sift-no-string-built-sql
                _NAMES_OF_SHOWN,
                {
                    "viewer": viewer.id,
                    "is_admin": 1 if viewer.is_admin else 0,
                    "reveal_named": self._reveal_named(viewer),
                    "ids": json.dumps(wanted[start : start + MAX_PAGE_SIZE]),
                },
            )
            named.update((str(row["id"]), str(row["name"])) for row in rows)
        return named

    def _photo_set_params(
        self,
        viewer: Viewer,
        *,
        photo_set_id: str | None,
        prefix: str = "",
        anywhere: bool = False,
        limit: int,
        offset: int = 0,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        count_narrowed: bool = False,
    ) -> dict[str, object]:
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "list_empty": self._lists_empty_rows(viewer, asset_filter),
            "own_tags": own_tags_of(asset_filter),
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            "by_id": 1 if photo_set_id is not None else 0,
            "photo_set_id": photo_set_id,
            "prefix": prefix,
            "like": _like_anywhere(prefix) if anywhere else _like_prefix(prefix),
            "entity_sort": _entity_sort(sort),
            "count_narrowed": 1 if count_narrowed else 0,
            "limit": limit,
            "offset": offset,
        }

    async def position_of_photo_set(
        self,
        viewer: Viewer,
        photo_set_id: str,
        prefix: str = "",
        *,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> int | None:
        if not _is_object_id(photo_set_id):
            return None

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        rows = await self._db.fetch_all(
            photo_sets_position(where, narrowed),
            {
                **bound,
                **picked,
                **self._photo_set_params(
                    viewer,
                    photo_set_id=None,
                    prefix=prefix,
                    anywhere=anywhere,
                    limit=1,
                    sort=sort,
                    asset_filter=asset_filter,
                    count_narrowed=count_narrowed,
                ),
                "position_of": photo_set_id,
            },
        )
        if not rows:
            return None
        return int(rows[0]["position"]) - 1
