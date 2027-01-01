# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence

from sift.kernel.access.constraints import (
    NO_FILTER,
    AssetFilter,
    EntityNarrowing,
)
from sift.kernel.access.repository.assets import (
    point_query,
    shuffle_binds,
)
from sift.kernel.access.repository.entities import (
    entity_facet_query,
)
from sift.kernel.access.repository.folders import visible_folders_query
from sift.kernel.access.repository.grants import (
    _AN_ADMIN,
    _USER_BY_ID,
)
from sift.kernel.access.repository.views import (
    AccessError,
    FacetCount,
    Folder,
    _folder_from_row,
    _is_object_id,
)
from sift.kernel.access.viewer import Concealment, ObjectType, Role, Viewer
from sift.kernel.content import (
    ContentStore,
)
from sift.kernel.db import Database, Row, point_read
from sift.kernel.log import get_logger
from sift.kernel.paging import MAX_PAGE_SIZE

log = get_logger(__name__)

_POINT_WHERE, _POINT_BOUND = NO_FILTER.predicate()
_ONE_ASSET = point_read("access.one_asset", point_query(_POINT_WHERE))


class RepositoryCore:
    def __init__(
        self,
        database: Database,
        content: ContentStore,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._content = content
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    async def load_viewer(
        self,
        user_id: str,
        *,
        show_hidden: bool = False,
        concealment: Concealment = Concealment.FULLY_GONE,
    ) -> Viewer | None:
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        if row is None:
            return None
        return Viewer(
            id=row["id"],
            role=Role(row["role"]),
            show_hidden=show_hidden,
            concealment=concealment,
            cache_stamp=int(row["cache_stamp"]),
        )

    @staticmethod
    def viewer_read(user_id: str, role: str, cache_stamp: int) -> Viewer:
        return Viewer(id=user_id, role=Role(role), cache_stamp=cache_stamp)

    async def an_admin(self) -> str | None:
        row = await self._db.fetch_one(_AN_ADMIN, ())
        return None if row is None else str(row["id"])

    async def _entity_facets(
        self,
        subject: str,
        facet: str,
        *,
        asset_filter: AssetFilter,
        narrowing: EntityNarrowing,
        params: dict[str, object],
        match: str | None = None,
        among: Sequence[str] | None = None,
    ) -> list[FacetCount]:
        where, bound = asset_filter.predicate()
        narrowed, picked = narrowing.predicate()
        matched = match is not None and bool(match.strip())
        searched = {"match": (match or "").strip()} if matched else {}
        if among is not None:
            searched = {"among": json.dumps([one.strip().upper() for one in among])}
        rows = await self._db.fetch_all(
            entity_facet_query(
                subject, facet, where, narrowed, matched=matched, among=among is not None
            ),
            bound | picked | params | searched,
        )
        return [
            FacetCount(
                value=str(row["facet_value"]),
                count=int(row["facet_count"]),
                label=None if row["facet_label"] is None else str(row["facet_label"]),
            )
            for row in rows
        ]

    async def _by_ids[T](
        self,
        statement: str,
        ids: Sequence[str],
        params: Callable[[int], dict[str, object]],
        build: Callable[[Row], T],
    ) -> list[T]:
        wanted = sorted(set(ids))
        found: list[T] = []
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            chunk = wanted[start : start + MAX_PAGE_SIZE]
            bound = self._unfiltered() | params(len(chunk)) | {"ids": json.dumps(chunk), "by_id": 1}
            found.extend(build(row) for row in await self._db.fetch_all(statement, bound))
        return found

    def reveals_named_rows(self, viewer: Viewer | None) -> bool:
        return viewer is not None and viewer.show_hidden

    def _reveal_named(self, viewer: Viewer | None) -> int:
        return 1 if self.reveals_named_rows(viewer) else 0

    @staticmethod
    def _lists_empty_rows(viewer: Viewer, asset_filter: AssetFilter) -> int:
        return 1 if viewer.is_admin and asset_filter is NO_FILTER else 0

    @staticmethod
    def _unfiltered() -> dict[str, object]:
        return NO_FILTER.predicate()[1]

    @staticmethod
    def _check_object(object_type: ObjectType, object_id: str | None) -> None:
        if object_type is ObjectType.GLOBAL:
            if object_id is not None:
                raise AccessError("a global grant names no object")
        elif object_id is None:
            raise AccessError(f"a {object_type.value} grant needs an object to name")

    @staticmethod
    def _reveal_existence(viewer: Viewer) -> int:
        revealed = viewer.show_hidden or viewer.concealment is Concealment.PLACEHOLDER
        return 1 if revealed else 0

    def _params(
        self,
        viewer: Viewer,
        *,
        asset_id: str | None,
        reveal: int,
        limit: int,
        offset: int,
        tag_id: str | None = None,
        collection_id: str | None = None,
        photo_set_id: str | None = None,
        hidden_only: bool = False,
        pinned_first: bool = False,
        seed: int | None = None,
        library: int | None = None,
        bound: Mapping[str, object],
    ) -> dict[str, object]:
        return {
            "viewer": viewer.id,
            "is_admin": 1 if viewer.is_admin else 0,
            "asset_id": asset_id,
            "reveal": reveal,
            "limit": limit,
            "offset": offset,
            "tag_id": tag_id,
            "collection_id": collection_id,
            "photo_set_id": photo_set_id,
            "hidden_only": 1 if hidden_only else 0,
            "pinned_first": 1 if pinned_first else 0,
            **shuffle_binds(seed, library),
            **bound,
        }

    async def _one(self, viewer: Viewer, asset_id: str, *, reveal: int) -> Row | None:
        if not _is_object_id(asset_id):
            return None
        rows = await self._db.fetch_all(
            _ONE_ASSET,
            self._params(
                viewer, asset_id=asset_id, reveal=reveal, limit=1, offset=0, bound=_POINT_BOUND
            ),
        )
        return rows[0] if rows else None

    async def _folders(
        self,
        viewer: Viewer,
        *,
        folder_id: str | None = None,
        folder_ids: Sequence[str] | None = None,
        parent_id: str | None = None,
        root_id: str | None = None,
        top_level: bool = False,
        places: Sequence[tuple[str, str]] | None = None,
    ) -> list[Folder]:
        named = folder_id is not None or folder_ids is not None or places is not None
        rows = await self._db.fetch_all(
            visible_folders_query(admin=viewer.is_admin, named=named),
            {
                "viewer": viewer.id,
                "is_admin": 1 if viewer.is_admin else 0,
                "folder_id": folder_id,
                "folder_ids": None if folder_ids is None else json.dumps(list(folder_ids)),
                "parent_id": parent_id,
                "root_id": root_id,
                "top_level": 1 if top_level else 0,
                "places": None if places is None else json.dumps([list(one) for one in places]),
                "reveal": self._reveal_existence(viewer),
            },
        )
        return [_folder_from_row(row) for row in rows]

    def _log_denied(self, viewer: Viewer, object_id: str) -> None:
        log.info("access.denied", viewer_id=viewer.id, object_id=object_id)
