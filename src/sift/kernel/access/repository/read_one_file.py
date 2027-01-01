# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from sift.kernel.access.constraints import (
    PREDICATES,
)
from sift.kernel.access.repository.assets import (
    _BEST_DERIVATIVE_OF_ASSET,
    _DERIVATIVE_OF_ASSET,
    _LOCATIONS_OF_ASSET,
)
from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.views import (
    AssetView,
    Enrichment,
    ServedDerivative,
    _asset_view,
    _is_object_id,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.archives import ArchiveRefused
from sift.kernel.content import (
    Asset,
    DerivativeKind,
    Location,
    LocationStatus,
    asset_from_row,
    location_from_row,
    params_key,
)
from sift.kernel.content.opened import OpenedFile
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.serving import art_version


@dataclass(frozen=True, slots=True)
class FileRecord:
    view: AssetView
    locations: tuple[Location, ...] = ()
    name_on_disk: str | None = None


_ENRICHED_NAMES = ("stash", "faces", "folder", "filename", "watermark")
_ENRICHED_COLUMNS = ", ".join(
    f"{PREDICATES[f'enriched_{way}']} AS {way}" for way in _ENRICHED_NAMES
)
_ENRICHED_WAYS = f"SELECT {_ENRICHED_COLUMNS} FROM assets a WHERE a.id = ?"  # noqa: S608

_ENRICHED_BOXES = """
SELECT sb.name AS name, sb.slug AS slug
  FROM asset_stash_box_matches sm
  JOIN stash_boxes sb ON sb.id = sm.box_id
 WHERE sm.asset_id = ? AND sm.state = 'applied'
 ORDER BY sm.decided_at DESC, sb.name ASC
"""


_FILING_BOXES = """
SELECT sb.name AS name, sb.slug AS slug
  FROM stash_boxes sb
 WHERE sb.id IN (
   SELECT box_id FROM asset_people WHERE asset_id = ? AND source = 'stash_box'
   UNION SELECT box_id FROM asset_tags WHERE asset_id = ? AND source = 'stash_box'
   UNION SELECT box_id FROM asset_usernames WHERE asset_id = ? AND source = 'stash_box'
 )
 ORDER BY sb.name ASC
"""


class OneFileReads(RepositoryCore):
    async def enriched_by(self, asset_id: str) -> list[Enrichment]:
        if not _is_object_id(asset_id):
            return []
        statement = _ENRICHED_WAYS
        # fmt: off
        row = await self._db.fetch_one(statement, (asset_id,))  # nosemgrep: sift-no-string-built-sql
        # fmt: on
        if row is None:
            return []
        found: list[Enrichment] = []
        for way in _ENRICHED_NAMES:
            if not row[way]:
                continue
            if way != "stash":
                found.append(Enrichment(via=way))
                continue
            boxes = await self._db.fetch_all(_ENRICHED_BOXES, (asset_id,))
            if not boxes:
                boxes = await self._db.fetch_all(_FILING_BOXES, (asset_id,) * 3)
            found.extend(
                Enrichment(
                    via=way,
                    name=str(box["name"]),
                    box=None if box["slug"] is None else str(box["slug"]),
                )
                for box in boxes
            )
            if not boxes:
                found.append(Enrichment(via=way))
        return found

    async def get_asset(self, viewer: Viewer, asset_id: str) -> AssetView | None:
        row = await self._one(viewer, asset_id, reveal=self._reveal_existence(viewer))
        if row is None:
            self._log_denied(viewer, asset_id)
            return None
        return _asset_view(row, viewer)

    async def file_record(self, viewer: Viewer, asset_id: str) -> FileRecord | None:
        view = await self.get_asset(viewer, asset_id)
        if view is None:
            return None
        if view.concealed and not viewer.show_hidden:
            return FileRecord(view)
        rows = await self._db.fetch_all(_LOCATIONS_OF_ASSET, (asset_id,))
        places = tuple(location_from_row(row) for row in rows)
        present = next((one for one in places if one.status is LocationStatus.PRESENT), None)
        return FileRecord(
            view, places, None if present is None else PurePosixPath(present.rel_path).name
        )

    async def open_asset(self, viewer: Viewer, asset_id: str) -> Asset | None:
        row = await self._one(viewer, asset_id, reveal=1 if viewer.show_hidden else 0)
        if row is None:
            self._log_denied(viewer, asset_id)
            return None
        return asset_from_row(row)

    async def can_view(self, viewer: Viewer, asset_id: str) -> bool:
        return await self.open_asset(viewer, asset_id) is not None

    async def is_concealed(self, user_id: str, asset_id: str) -> bool:
        plain = await self.load_viewer(user_id)
        if plain is None:
            return False
        if await self._one(plain, asset_id, reveal=0) is not None:
            return False
        return await self._one(plain, asset_id, reveal=1) is not None

    async def locations(self, viewer: Viewer, asset_id: str) -> list[Location]:
        if await self.open_asset(viewer, asset_id) is None:
            return []
        rows = await self._db.fetch_all(_LOCATIONS_OF_ASSET, (asset_id,))
        return [location_from_row(row) for row in rows]

    async def locate(self, viewer: Viewer, asset_id: str) -> Path | None:
        if await self.open_asset(viewer, asset_id) is None:
            return None
        rows = await self._db.fetch_all(_LOCATIONS_OF_ASSET, (asset_id,))
        for row in rows:
            location = location_from_row(row)
            if location.status is LocationStatus.PRESENT:
                try:
                    return await self._content.path_of(location)
                except ArchiveRefused:
                    continue
        return None

    async def open_to_watch(
        self, viewer: Viewer, asset_id: str, *, listed: list[float] | None = None
    ) -> OpenedFile | None:
        if await self.open_asset(viewer, asset_id) is None:
            return None
        rows = await self._db.fetch_all(_LOCATIONS_OF_ASSET, (asset_id,))
        if listed is not None:
            listed.append(time.perf_counter())
        for row in rows:
            location = location_from_row(row)
            if location.status is LocationStatus.PRESENT:
                try:
                    return await self._content.open_to_watch(location)
                except (ArchiveRefused, OSError, StoppedAnswering):
                    continue
        return None

    async def locate_derivative(
        self,
        viewer: Viewer,
        asset_id: str,
        kind: DerivativeKind,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> Path | None:
        served = await self.serve_derivative(viewer, asset_id, kind, params=params)
        return served.path if served is not None else None

    async def serve_derivative(
        self,
        viewer: Viewer,
        asset_id: str,
        kind: DerivativeKind,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> ServedDerivative | None:
        return await self._served(
            viewer, asset_id, _DERIVATIVE_OF_ASSET, (asset_id, kind.value, params_key(params))
        )

    async def serve_newest_derivative(
        self, viewer: Viewer, asset_id: str, kind: DerivativeKind
    ) -> ServedDerivative | None:
        return await self._served(
            viewer, asset_id, _BEST_DERIVATIVE_OF_ASSET, (asset_id, kind.value)
        )

    async def _served(
        self,
        viewer: Viewer,
        asset_id: str,
        statement: Any,
        arguments: tuple[Any, ...],
    ) -> ServedDerivative | None:
        row = await self._one(viewer, asset_id, reveal=1 if viewer.show_hidden else 0)
        if row is None:
            self._log_denied(viewer, asset_id)
            return None
        found = await self._db.fetch_one(statement, arguments)
        if found is None:
            return None
        path = await self._content.derivative_at(found["rel_cache_path"])
        if path is None:
            return None
        keepable = found["content_hash"] is not None
        return ServedDerivative(
            path=path,
            version=art_version(row["art_marks"], viewer.cache_stamp) if keepable else None,
            concealed=bool(row["concealed"]),
        )
