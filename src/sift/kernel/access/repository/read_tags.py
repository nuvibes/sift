# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access.constraints import (
    NO_FILTER,
    NO_NARROWING,
    AssetFilter,
    EntityNarrowing,
)
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.entities import (
    ENTITY_SORT_SEEN,
    TAG_BY_ID,
    TAGS_BY_ID,
    _entity_sort,
    tags_position,
    tags_query,
)
from sift.kernel.access.repository.views import (
    FacetCount,
    ShownCover,
    TagPage,
    TagSuggestion,
    _is_object_id,
    _like_anywhere,
    _like_prefix,
    _shown_cover,
    _tag_from_row,
)
from sift.kernel.access.repository.walls import covers_by_ids, plain_order, shown_by_ids
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE

_TAG_COVERS_BY_IDS = covers_by_ids(TAGS_BY_ID, "TAGS_BY_ID")

_TAGS_SHOWN_BY_IDS = shown_by_ids(TAGS_BY_ID, "TAGS_BY_ID")


class TagReads(RepositoryCore):
    async def tag_facets(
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
            "tag",
            facet,
            asset_filter=asset_filter,
            narrowing=narrowing,
            match=match,
            params=self._tag_params(
                viewer,
                tag_id=None,
                prefix=prefix,
                anywhere=anywhere,
                limit=max(1, min(limit, MAX_PAGE_SIZE)),
                asset_filter=asset_filter,
            ),
        )

    async def suggest_tags(
        self, viewer: Viewer, prefix: str = "", *, limit: int = 20, anywhere: bool = False
    ) -> list[TagSuggestion]:
        return (await self.list_tags(viewer, prefix, limit=limit, anywhere=anywhere)).items

    async def list_tags(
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
    ) -> TagPage:
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)
        if offset < 0:
            raise ValueError("a page cannot start before the first row")

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        params = self._tag_params(
            viewer,
            tag_id=None,
            prefix=prefix,
            anywhere=anywhere,
            limit=limit,
            offset=offset,
            sort=sort,
            asset_filter=asset_filter,
            count_narrowed=count_narrowed,
        )
        rows = await self._db.fetch_all(
            tags_query(where, narrowed, plain=plain_order(params, "tag_id")),
            bound | picked | params,
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return TagPage(items=[_tag_from_row(row) for row in rows], total=total)

    def _tag_params(
        self,
        viewer: Viewer,
        *,
        tag_id: str | None,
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
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            "by_id": 1 if tag_id is not None else 0,
            "tag_id": tag_id,
            "prefix": prefix,
            "like": _like_anywhere(prefix) if anywhere else _like_prefix(prefix),
            "entity_sort": _entity_sort(sort),
            "count_narrowed": 1 if count_narrowed else 0,
            "limit": limit,
            "offset": offset,
        }

    async def visible_tag(self, viewer: Viewer, tag_id: str) -> TagSuggestion | None:
        if not _is_object_id(tag_id):
            return None
        rows = await self._db.fetch_all(
            TAG_BY_ID, self._unfiltered() | self._tag_params(viewer, tag_id=tag_id, limit=1)
        )
        if not rows:
            self._log_denied(viewer, tag_id)
            return None
        return _tag_from_row(rows[0])

    async def visible_tags(
        self, viewer: Viewer, tag_ids: Sequence[str]
    ) -> dict[str, TagSuggestion]:
        return {
            one.id: one
            for one in await self._by_ids(
                TAGS_BY_ID,
                tag_ids,
                lambda chunk: self._tag_params(viewer, tag_id=None, limit=chunk),
                _tag_from_row,
            )
        }

    async def tag_covers(self, viewer: Viewer, tag_ids: Sequence[str]) -> dict[str, ShownCover]:
        return {
            one.id: one
            for one in await self._by_ids(
                _TAG_COVERS_BY_IDS,
                tag_ids,
                lambda chunk: self._tag_params(viewer, tag_id=None, limit=chunk),
                _shown_cover,
            )
        }

    async def tags_shown(self, viewer: Viewer, tag_ids: Sequence[str]) -> set[str]:
        return set(
            await self._by_ids(
                _TAGS_SHOWN_BY_IDS,
                tag_ids,
                lambda chunk: self._tag_params(viewer, tag_id=None, limit=chunk),
                lambda row: str(row["id"]),
            )
        )

    async def position_of_tag(
        self,
        viewer: Viewer,
        tag_id: str,
        prefix: str = "",
        *,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> int | None:
        if not _is_object_id(tag_id):
            return None

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        rows = await self._db.fetch_all(
            tags_position(where, narrowed),
            bound
            | picked
            | self._tag_params(
                viewer,
                tag_id=None,
                prefix=prefix,
                anywhere=anywhere,
                limit=1,
                sort=sort,
                asset_filter=asset_filter,
                count_narrowed=count_narrowed,
            )
            | {"position_of": tag_id},
        )
        if not rows:
            return None
        return int(rows[0]["position"]) - 1
