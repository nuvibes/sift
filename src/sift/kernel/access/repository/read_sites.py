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
    _VISIBLE_USERNAMES,
    ENTITY_SORT_SEEN,
    SITE_BY_ID,
    SITES_BY_ID,
    _entity_sort,
    sites_position,
    sites_query,
    usernames_position,
    usernames_query,
)
from sift.kernel.access.repository.views import (
    FacetCount,
    SitePage,
    SiteSuggestion,
    UsernamePage,
    UsernameSuggestion,
    _is_object_id,
    _like_anywhere,
    _like_prefix,
    _site_from_row,
    _username_from_row,
)
from sift.kernel.access.repository.walls import own_tags_of, plain_order, shown_by_ids
from sift.kernel.access.viewer import Viewer
from sift.kernel.paging import MAX_PAGE_SIZE

_SITES_SHOWN_BY_IDS = shown_by_ids(SITES_BY_ID, "SITES_BY_ID")


class SiteReads(RepositoryCore):
    async def site_facets(
        self,
        viewer: Viewer,
        facet: str,
        *,
        limit: int = 24,
        prefix: str = "",
        anywhere: bool = False,
        parent: str | None = None,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        match: str | None = None,
    ) -> list[FacetCount]:
        return await self._entity_facets(
            "site",
            facet,
            asset_filter=asset_filter,
            narrowing=narrowing,
            match=match,
            params=self._site_params(
                viewer,
                site_id=None,
                prefix=prefix,
                anywhere=anywhere,
                limit=max(1, min(limit, MAX_PAGE_SIZE)),
                asset_filter=asset_filter,
                parent=parent,
            ),
        )

    async def list_usernames(
        self,
        viewer: Viewer,
        prefix: str = "",
        *,
        limit: int = 20,
        offset: int = 0,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        site_id: str | None = None,
        person_id: str | None = None,
        unattached: bool | None = None,
        asset_filter: AssetFilter = NO_FILTER,
        name_candidates: bool = False,
    ) -> UsernamePage:
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)
        if offset < 0:
            raise ValueError("a page cannot start before the first row")

        where, bound = asset_filter.predicate()
        params = self._username_params(
            viewer,
            username_id=None,
            site_id=site_id,
            person_id=person_id,
            unattached=unattached,
            prefix=prefix,
            anywhere=anywhere,
            limit=limit,
            offset=offset,
            sort=sort,
            asset_filter=asset_filter,
            name_candidates=name_candidates,
        )
        rows = await self._db.fetch_all(
            usernames_query(
                where,
                plain=plain_order(params, "username_id", "site_id", "person_id", "unattached"),
            ),
            bound | params,
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return UsernamePage(items=[_username_from_row(row) for row in rows], total=total)

    async def position_of_username(
        self,
        viewer: Viewer,
        username_id: str,
        prefix: str = "",
        *,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        site_id: str | None = None,
        person_id: str | None = None,
        unattached: bool | None = None,
        asset_filter: AssetFilter = NO_FILTER,
    ) -> int | None:
        if not _is_object_id(username_id):
            return None

        where, bound = asset_filter.predicate()
        rows = await self._db.fetch_all(
            usernames_position(where),
            bound
            | self._username_params(
                viewer,
                username_id=None,
                site_id=site_id,
                person_id=person_id,
                unattached=unattached,
                prefix=prefix,
                anywhere=anywhere,
                limit=1,
                sort=sort,
                asset_filter=asset_filter,
            )
            | {"position_of": username_id},
        )
        if not rows:
            return None
        return int(rows[0]["position"]) - 1

    async def visible_username(self, viewer: Viewer, username_id: str) -> UsernameSuggestion | None:
        if not _is_object_id(username_id):
            return None
        rows = await self._db.fetch_all(
            _VISIBLE_USERNAMES,
            self._unfiltered() | self._username_params(viewer, username_id=username_id, limit=1),
        )
        if not rows:
            self._log_denied(viewer, username_id)
            return None
        return _username_from_row(rows[0])

    def _username_params(
        self,
        viewer: Viewer,
        *,
        username_id: str | None,
        site_id: str | None = None,
        person_id: str | None = None,
        unattached: bool | None = None,
        prefix: str = "",
        anywhere: bool = False,
        limit: int,
        offset: int = 0,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        name_candidates: bool = False,
    ) -> dict[str, object]:
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "list_empty": self._lists_empty_rows(viewer, asset_filter),
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            "username_id": username_id,
            "site_id": site_id,
            "person_id": person_id,
            "unattached": None if unattached is None else (1 if unattached else 0),
            "prefix": prefix,
            "like": _like_anywhere(prefix) if anywhere else _like_prefix(prefix),
            "entity_sort": _entity_sort(sort),
            "name_candidates": 1 if name_candidates else 0,
            "limit": limit,
            "offset": offset,
        }

    async def suggest_sites(
        self,
        viewer: Viewer,
        prefix: str = "",
        *,
        limit: int = 20,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
    ) -> list[SiteSuggestion]:
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        return (
            await self.list_sites(viewer, prefix, limit=limit, anywhere=anywhere, sort=sort)
        ).items

    async def list_sites(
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
        parent: str | None = None,
        count_narrowed: bool = False,
    ) -> SitePage:
        if limit < 1:
            raise ValueError("a suggestion list needs at least one row")
        limit = min(limit, MAX_PAGE_SIZE)
        if offset < 0:
            raise ValueError("a page cannot start before the first row")

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        params = self._site_params(
            viewer,
            site_id=None,
            prefix=prefix,
            anywhere=anywhere,
            limit=limit,
            offset=offset,
            sort=sort,
            asset_filter=asset_filter,
            parent=parent,
            count_narrowed=count_narrowed,
        )
        rows = await self._db.fetch_all(
            sites_query(
                where, narrowed, plain=plain_order(params, "site_id", "parent_id", "own_tags")
            ),
            bound | picked | params,
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return SitePage(items=[_site_from_row(row) for row in rows], total=total)

    def _site_params(
        self,
        viewer: Viewer,
        *,
        site_id: str | None,
        prefix: str = "",
        anywhere: bool = False,
        limit: int,
        offset: int = 0,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        parent: str | None = None,
        count_narrowed: bool = False,
    ) -> dict[str, object]:
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "list_empty": self._lists_empty_rows(viewer, asset_filter),
            "own_tags": own_tags_of(asset_filter),
            "reveal": self._reveal_existence(viewer),
            "reveal_named": self._reveal_named(viewer),
            "by_id": 1 if site_id is not None else 0,
            "site_id": site_id,
            "parent_id": parent,
            "prefix": prefix,
            "like": _like_anywhere(prefix) if anywhere else _like_prefix(prefix),
            "entity_sort": _entity_sort(sort),
            "count_narrowed": 1 if count_narrowed else 0,
            "limit": limit,
            "offset": offset,
        }

    async def position_of_site(
        self,
        viewer: Viewer,
        site_id: str,
        prefix: str = "",
        *,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        parent: str | None = None,
        count_narrowed: bool = False,
    ) -> int | None:
        if not _is_object_id(site_id):
            return None

        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        rows = await self._db.fetch_all(
            sites_position(where, narrowed),
            bound
            | picked
            | self._site_params(
                viewer,
                site_id=None,
                prefix=prefix,
                anywhere=anywhere,
                limit=1,
                sort=sort,
                asset_filter=asset_filter,
                parent=parent,
                count_narrowed=count_narrowed,
            )
            | {"position_of": site_id},
        )
        if not rows:
            return None
        return int(rows[0]["position"]) - 1

    async def visible_site(self, viewer: Viewer, site_id: str) -> SiteSuggestion | None:
        if not _is_object_id(site_id):
            return None
        rows = await self._db.fetch_all(
            SITE_BY_ID,
            self._unfiltered() | self._site_params(viewer, site_id=site_id, limit=1),
        )
        if not rows:
            self._log_denied(viewer, site_id)
            return None
        return _site_from_row(rows[0])

    async def visible_sites(
        self, viewer: Viewer, site_ids: Sequence[str]
    ) -> dict[str, SiteSuggestion]:
        return {
            one.id: one
            for one in await self._by_ids(
                SITES_BY_ID,
                site_ids,
                lambda chunk: self._site_params(viewer, site_id=None, limit=chunk),
                _site_from_row,
            )
        }

    async def sites_shown(self, viewer: Viewer, site_ids: Sequence[str]) -> set[str]:
        return set(
            await self._by_ids(
                _SITES_SHOWN_BY_IDS,
                site_ids,
                lambda chunk: self._site_params(viewer, site_id=None, limit=chunk),
                lambda row: str(row["id"]),
            )
        )
