# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import announce_picture, who_may_see_these_files
from sift.kernel.content.hashing import digest_cache_file
from sift.kernel.content.identity_models import (
    PICTURE_KINDS,
    RECIPE_VERSIONS,
    Derivative,
    DerivativeKind,
    FolderMedia,
    _made_for_sql,
    derivative_from_row,
)
from sift.kernel.content.identity_paths import (
    _confined_cache_file,
    check_rel_path,
    derivative_relpath,
    params_key,
)
from sift.kernel.content.identity_probes import SHOWN_APART
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.db import Row, in_clause
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice
from sift.kernel.threads import on_serving_thread

log = get_logger(__name__)

_DERIVATIVES_OF_ASSETS = "SELECT * FROM derivatives WHERE asset_id IN (?*) ORDER BY asset_id, kind"

_ADD_DERIVATIVE = """
INSERT INTO derivatives
       (id, asset_id, kind, rel_cache_path, params, size_bytes, content_hash, recipe_version,
        created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(asset_id, kind, params) DO UPDATE SET
    rel_cache_path = excluded.rel_cache_path,
    size_bytes     = excluded.size_bytes,
    content_hash   = excluded.content_hash,
    recipe_version = excluded.recipe_version,
    created_at     = excluded.created_at
RETURNING *
"""

_DERIVATIVES_OF_ASSET = "SELECT * FROM derivatives WHERE asset_id = ? ORDER BY kind, params"

_DERIVATIVES_OF_KIND = "SELECT * FROM derivatives WHERE kind = ?"

_DELETE_DERIVATIVES_OF_KIND = "DELETE FROM derivatives WHERE kind = ? RETURNING id"

_DERIVATIVE_TOTALS = "SELECT COUNT(*) AS total, COALESCE(SUM(size_bytes), 0) AS bytes FROM derivatives WHERE kind = ?"

_ALL_DERIVATIVE_PATHS = "SELECT rel_cache_path FROM derivatives"

_THUMBNAILABLE = """
SELECT id FROM assets
WHERE probed_at IS NOT NULL
ORDER BY added_at, id
"""

_COUNT_THUMBNAILABLE = "SELECT COUNT(*) AS total FROM assets WHERE probed_at IS NOT NULL"

_LACKING_DERIVATIVE = """
SELECT a.id FROM assets a
WHERE a.id IN (?*)
  AND a.probed_at IS NOT NULL
  AND {{MADE_FOR}}
  AND (NOT EXISTS (SELECT 1 FROM derivatives d
                    WHERE d.asset_id = a.id AND d.kind = ? AND d.recipe_version >= ?)
       OR {{OWED_AGAIN}})
"""

_STILLS_OWED_AGAIN = """
SELECT json_extract(params, '$.at_ms') AS at_ms FROM derivatives
 WHERE asset_id = ? AND kind = ? AND recipe_version < ?
   AND json_extract(params, '$.at_ms') IS NOT NULL
"""


def owed_again(kind: DerivativeKind) -> str:
    return SHOWN_APART if kind in PICTURE_KINDS else "(1 = 0)"


_LACKING_DERIVATIVE_OF = {
    kind: splice(_LACKING_DERIVATIVE, MADE_FOR=_made_for_sql(kind), OWED_AGAIN=owed_again(kind))
    for kind in DerivativeKind
}

_PREVIEWS_OF_ANOTHER_RECIPE = """
SELECT DISTINCT asset_id AS id FROM derivatives
WHERE kind = 'preview' AND params <> ?
ORDER BY asset_id
"""

_COUNT_PREVIEWS_OF_ANOTHER_RECIPE = """
SELECT COUNT(DISTINCT asset_id) AS total FROM derivatives
WHERE kind = 'preview' AND params <> ?
"""

_SUPERSEDED_PREVIEWS = """
SELECT * FROM derivatives
WHERE asset_id = ? AND kind = 'preview' AND params <> ?
"""

_FORGET_DERIVATIVE = "DELETE FROM derivatives WHERE id = ?"

_HEIF_STILLS = """
SELECT a.id AS id, d.created_at AS copied_at
  FROM assets a
  LEFT JOIN derivatives d ON d.asset_id = a.id AND d.kind = 'rendition'
 WHERE a.media_type = 'image' AND COALESCE(a.mime, '') IN ('image/heic', 'image/avif')
   AND a.id > ?
 ORDER BY a.id
 LIMIT ?
"""

_DELETE_DERIVATIVES = "DELETE FROM derivatives WHERE id IN (?*) RETURNING id"

_COPY_PLAYED = "UPDATE derivatives SET played_at = ? WHERE asset_id = ? AND kind = 'remux'"

_COPIES_UNPLAYED = """
SELECT * FROM derivatives INDEXED BY ix_derivatives_copies
 WHERE kind = 'remux' AND MAX(created_at, COALESCE(played_at, 0)) < ?
"""

_STILL_TYPES = frozenset({"image", "gif"})

_STILLS_AMONG = "SELECT id FROM assets WHERE media_type IN ('image','gif') AND id IN (?*)"

_FOLDER_MEDIA = """
SELECT a.id AS id, a.media_type AS media_type, l.rel_path AS rel_path
  FROM asset_locations l
  JOIN assets a ON a.id = l.asset_id
 WHERE l.folder_id = ?
   AND l.member_path IS NULL
   AND l.status = 'present'
 ORDER BY l.rel_path COLLATE NOCASE
"""


class Derivatives(StoreCore):
    async def derivatives_of(self, asset_ids: Sequence[str]) -> dict[str, list[Derivative]]:
        found: dict[str, list[Derivative]] = {}
        wanted = list(dict.fromkeys(asset_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_DERIVATIVES_OF_ASSETS, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                found.setdefault(str(row["asset_id"]), []).append(derivative_from_row(row))
        return found

    async def derivative_paths(self) -> set[str]:
        rows = await self._db.sweep_all(_ALL_DERIVATIVE_PATHS, (), what="cache paths on disk")
        return {str(row["rel_cache_path"]) for row in rows}

    def derivative_path(
        self,
        asset_id: str,
        kind: DerivativeKind,
        *,
        extension: str,
        params: Mapping[str, Any] | None = None,
    ) -> Path:
        relative = derivative_relpath(asset_id, kind, extension=extension, params=params)
        return self._settings.cache_dir / relative

    async def derivative_at(self, rel_cache_path: str) -> Path | None:
        try:
            candidate = self._settings.cache_dir / check_rel_path(rel_cache_path)
        except ValueError:
            raise ValueError("a derivative row names a path that is not a relative path") from None
        return await on_serving_thread(_confined_cache_file, candidate, self._settings.cache_dir)

    async def _write_pictures(
        self, sql: str, params: tuple[Any, ...], *, of: str | None = None
    ) -> list[Row]:
        async with self._db.write() as connection:
            before = connection.total_changes
            rows = list(await connection.execute_fetchall(sql, params))
            if connection.total_changes != before:
                announce_picture(
                    EVERY_ADMIN if of is None else await who_may_see_these_files(connection, [of])
                )
            return rows

    async def add_derivative(
        self,
        asset_id: str,
        kind: DerivativeKind,
        *,
        extension: str,
        params: Mapping[str, Any] | None = None,
        size_bytes: int | None = None,
    ) -> Derivative:
        relative = derivative_relpath(asset_id, kind, extension=extension, params=params)
        digest = (
            await digest_cache_file(self._settings.cache_dir / relative)
            if kind in PICTURE_KINDS
            else None
        )
        rows = await self._write_pictures(
            _ADD_DERIVATIVE,
            (
                new_id(),
                asset_id,
                kind.value,
                relative,
                params_key(params),
                size_bytes,
                digest,
                RECIPE_VERSIONS[kind],
                self._now(),
            ),
            of=asset_id,
        )
        return derivative_from_row(rows[0])

    async def copy_played(self, asset_id: str) -> None:
        await self._db.execute(_COPY_PLAYED, (self._now(), asset_id))

    async def lacking_derivative(self, kind: DerivativeKind, asset_ids: Sequence[str]) -> set[str]:
        if not asset_ids:
            return set()
        sql, params = in_clause(_LACKING_DERIVATIVE_OF[kind], list(asset_ids))
        rows = await self._db.fetch_all(sql, [*params, kind.value, RECIPE_VERSIONS[kind]])
        return {str(row["id"]) for row in rows}

    async def thumbnailable(self) -> list[str]:
        rows = await self._db.sweep_all(_THUMBNAILABLE, what="thumbnailable assets")
        return [row["id"] for row in rows]

    async def previews_of_another_recipe(self, params: Mapping[str, Any]) -> list[str]:
        rows = await self._db.sweep_all(
            _PREVIEWS_OF_ANOTHER_RECIPE, (params_key(params),), what="previews to rebuild"
        )
        return [row["id"] for row in rows]

    async def previews_of_another_recipe_count(self, params: Mapping[str, Any]) -> int:
        (row,) = await self._db.fetch_all(_COUNT_PREVIEWS_OF_ANOTHER_RECIPE, (params_key(params),))
        return int(row["total"])

    async def forget_superseded_previews(
        self, asset_id: str, params: Mapping[str, Any]
    ) -> list[str]:
        rows = await self._db.fetch_all(_SUPERSEDED_PREVIEWS, (asset_id, params_key(params)))
        paths = [str(row["rel_cache_path"]) for row in rows]
        for row in rows:
            await self._write_pictures(_FORGET_DERIVATIVE, (str(row["id"]),), of=asset_id)
        return paths

    async def thumbnailable_count(self) -> int:
        (row,) = await self._db.fetch_all(_COUNT_THUMBNAILABLE, ())
        return int(row["total"])

    async def heif_stills(
        self, *, after: str = "", limit: int = MAX_PAGE_SIZE
    ) -> list[tuple[str, int | None]]:
        rows = await self._db.fetch_all(_HEIF_STILLS, (after, limit))
        return [
            (str(row["id"]), None if row["copied_at"] is None else int(row["copied_at"]))
            for row in rows
        ]

    async def stills_among(self, asset_ids: Sequence[str]) -> list[str]:
        if not asset_ids:
            return []
        query, params = in_clause(_STILLS_AMONG, asset_ids)
        rows = await self._db.fetch_all(query, params)
        still = {str(row["id"]) for row in rows}
        return [asset_id for asset_id in asset_ids if asset_id in still]

    async def folder_media(self, folder_id: str) -> FolderMedia:
        rows = await self._db.fetch_all(_FOLDER_MEDIA, (folder_id,))
        kinds: dict[str, str] = {}
        for row in rows:
            kinds.setdefault(str(row["id"]), str(row["media_type"]))
        stills = [asset_id for asset_id, kind in kinds.items() if kind in _STILL_TYPES]
        return FolderMedia(still_ids=stills, moving=len(kinds) - len(stills))

    async def stills_owed_again(self, asset_id: str) -> list[int]:
        kind = DerivativeKind.THUMB
        rows = await self._db.fetch_all(
            _STILLS_OWED_AGAIN, (asset_id, kind.value, RECIPE_VERSIONS[kind])
        )
        return [int(row["at_ms"]) for row in rows]

    async def derivatives(self, asset_id: str) -> list[Derivative]:
        rows = await self._db.fetch_all(_DERIVATIVES_OF_ASSET, (asset_id,))
        return [derivative_from_row(row) for row in rows]

    async def derivative_totals(self, kind: DerivativeKind) -> tuple[int, int]:
        (row,) = await self._db.fetch_all(_DERIVATIVE_TOTALS, (kind.value,))
        return int(row["total"]), int(row["bytes"])

    async def drop_derivatives(self, kind: DerivativeKind) -> tuple[int, int]:
        rows = await self._db.fetch_all(_DERIVATIVES_OF_KIND, (kind.value,))
        freed = 0
        for row in rows:
            derivative = derivative_from_row(row)
            path = await self.derivative_at(derivative.rel_cache_path)
            if path is None:
                continue
            freed += derivative.size_bytes or 0
            await asyncio.to_thread(path.unlink, True)
        removed = await self._write_pictures(_DELETE_DERIVATIVES_OF_KIND, (kind.value,))
        if removed:
            log.info(
                "content.derivatives_dropped", kind=kind.value, count=len(removed), bytes=freed
            )
        return len(removed), freed

    async def drop_copies_unplayed_since(self, cutoff: int) -> tuple[int, int]:
        rows = await self._db.fetch_all(_COPIES_UNPLAYED, (cutoff,))
        ids: list[str] = []
        freed = 0
        for row in rows:
            derivative = derivative_from_row(row)
            path = await self.derivative_at(derivative.rel_cache_path)
            if path is not None:
                freed += derivative.size_bytes or 0
                await asyncio.to_thread(path.unlink, True)
            ids.append(derivative.id)
        removed = 0
        for start in range(0, len(ids), MAX_PAGE_SIZE):
            sql, params = in_clause(_DELETE_DERIVATIVES, ids[start : start + MAX_PAGE_SIZE])
            removed += len(await self._write_pictures(sql, tuple(params)))
        return removed, freed
