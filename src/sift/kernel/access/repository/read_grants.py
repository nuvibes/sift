# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access.repository.core import RepositoryCore
from sift.kernel.access.repository.grants import (
    _ANY_GRANT_AT_ALL,
    _EFFECTIVE_ASSET_MARKS,
    _EFFECTIVE_FOLDER_MARKS,
    _GRANT_MARKS,
    _GRANT_SOURCES_FOR_ASSET,
    _GRANT_SOURCES_FOR_FOLDER,
    _GRANT_SOURCES_FOR_OBJECT,
    _GRANTED_AMONG,
    _GRANTEE,
    _GRANTS_ON_OBJECT,
    _VAULT_SOURCES_FOR_ASSET,
    _VAULT_SOURCES_FOR_FOLDER,
    _VAULT_SOURCES_FOR_OBJECT,
)
from sift.kernel.access.repository.views import (
    Grant,
    GrantMark,
    GrantSource,
    VaultSource,
    _grant_from_row,
    _is_object_id,
)
from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.viewer import ConcealerType, Effect, ObjectType, Role, Viewer
from sift.kernel.db import Row, in_clause
from sift.kernel.ids import is_id
from sift.kernel.sql_splice import splice

_SITE_MARKS = splice(
    """
WITH
wanted(site_id) AS (
  SELECT value FROM json_each(:site_ids)
),
standing(site_id, restricted, shared, signs_in) AS (
  SELECT w.site_id, MAX(g.effect = 'restrict'), MAX(g.effect = 'share'),
         (SELECT u.disabled = 0 FROM users u WHERE u.id = g.subject_user_id)
    FROM wanted w
    JOIN ({{SITE_REACH}}) reach ON reach.site_id = w.site_id
    JOIN acl_grants g ON g.object_type = 'site' AND g.object_id = reach.ancestor_id
   GROUP BY w.site_id, g.subject_user_id
)
SELECT w.site_id AS object_id,
       COALESCE(MAX(CASE WHEN st.restricted = 0 AND st.shared = 1 THEN 1 ELSE 0 END), 0) AS shared,
       COALESCE(MAX(st.restricted), 0) AS restricted,
       EXISTS (SELECT 1 FROM acl_grants own
                WHERE own.object_type = 'site' AND own.object_id = w.site_id
                  AND own.effect = 'share') AS shared_here,
       EXISTS (SELECT 1 FROM acl_grants own
                WHERE own.object_type = 'site' AND own.object_id = w.site_id
                  AND own.effect = 'restrict') AS restricted_here,
       COALESCE(MAX(st.signs_in AND st.restricted = 0 AND st.shared = 1), 0) AS signs_in
  FROM wanted w
  LEFT JOIN standing st ON st.site_id = w.site_id
 GROUP BY w.site_id
""",
    SITE_REACH=SITE_REACH,
)


def _guests_off(row: Row) -> bool:
    return bool(row["shared"]) and not row["signs_in"]


def _effective_mark(row: Row) -> GrantMark:
    return GrantMark(
        shared=bool(row["shared"]),
        restricted=bool(row["restricted"]),
        shared_here=bool(row["shared_here"]),
        restricted_here=bool(row["restricted_here"]),
        guests_off=_guests_off(row),
    )


class GrantReads(RepositoryCore):
    async def grantee(self, user_id: str) -> Viewer | None:
        row = await self._db.fetch_one(_GRANTEE, (user_id,))
        return None if row is None else Viewer(id=str(row["id"]), role=Role(row["role"]))

    async def grants_on(self, object_type: ObjectType, object_id: str | None) -> list[Grant]:
        self._check_object(object_type, object_id)
        rows = await self._db.fetch_all(_GRANTS_ON_OBJECT, (object_type.value, object_id))
        return [_grant_from_row(row) for row in rows]

    async def granted_among(self, object_type: ObjectType, object_ids: Sequence[str]) -> set[str]:
        asked = {"type": object_type.value, "ids": json.dumps(list(object_ids))}
        rows = await self._db.fetch_all(_GRANTED_AMONG, asked)
        return {str(row["id"]) for row in rows}

    async def _grant_marks(
        self, object_type: ObjectType, object_ids: Sequence[str]
    ) -> dict[str, GrantMark]:
        wanted = [object_id for object_id in object_ids if is_id(object_id)]
        if not wanted:
            return {}
        sql, values = in_clause(_GRANT_MARKS, wanted)
        rows = await self._db.fetch_all(sql, [object_type.value, *values])
        return {
            str(row["object_id"]): GrantMark(
                shared=bool(row["shared"]),
                restricted=bool(row["restricted"]),
                shared_here=bool(row["shared"]),
                restricted_here=bool(row["restricted"]),
                guests_off=_guests_off(row),
            )
            for row in rows
        }

    async def visible_marks(
        self, viewer: Viewer, object_type: ObjectType, object_ids: Sequence[str]
    ) -> dict[str, GrantMark]:
        if not viewer.is_admin or not object_ids:
            return {}
        if object_type is ObjectType.ITEM:
            return await self._asset_marks(object_ids)
        if object_type is ObjectType.FOLDER:
            return await self._folder_marks(object_ids)
        if object_type is ObjectType.SITE:
            return await self._site_marks(object_ids)
        return await self._grant_marks(object_type, object_ids)

    async def grant_sources(
        self, object_type: ObjectType, object_id: str | None
    ) -> list[GrantSource]:
        if object_type is ObjectType.ITEM:
            if not _is_object_id(object_id):
                return []
            rows = await self._db.fetch_all(
                _GRANT_SOURCES_FOR_ASSET, {"asset_ids": json.dumps([object_id])}
            )
        elif object_type is ObjectType.FOLDER:
            if not _is_object_id(object_id):
                return []
            rows = await self._db.fetch_all(_GRANT_SOURCES_FOR_FOLDER, {"folder_id": object_id})
        else:
            rows = await self._db.fetch_all(
                _GRANT_SOURCES_FOR_OBJECT,
                {"object_type": object_type.value, "object_id": object_id},
            )
        return [
            GrantSource(
                subject_user_id=str(row["subject_user_id"]),
                username=str(row["username"]),
                effect=Effect(row["effect"]),
                source_type=ObjectType(str(row["source_type"])),
                source_id=None if row["source_id"] is None else str(row["source_id"]),
                source_name=None if row["source_name"] is None else str(row["source_name"]),
            )
            for row in rows
        ]

    async def vault_sources(
        self, viewer: Viewer, object_type: ObjectType, object_id: str | None
    ) -> list[VaultSource]:
        if object_type is ObjectType.ITEM:
            if not _is_object_id(object_id):
                return []
            rows = await self._db.fetch_all(
                _VAULT_SOURCES_FOR_ASSET, {"asset_id": object_id, "viewer": viewer.id}
            )
        elif object_type is ObjectType.FOLDER:
            if not _is_object_id(object_id):
                return []
            rows = await self._db.fetch_all(
                _VAULT_SOURCES_FOR_FOLDER, {"folder_id": object_id, "viewer": viewer.id}
            )
        elif object_id is None:
            return []
        else:
            rows = await self._db.fetch_all(
                _VAULT_SOURCES_FOR_OBJECT,
                {
                    "object_type": object_type.value,
                    "object_id": object_id,
                    "viewer": viewer.id,
                },
            )
        return [
            VaultSource(
                source_type=ConcealerType(str(row["source_type"])),
                source_id=None if row["source_id"] is None else str(row["source_id"]),
                source_name=None if row["source_name"] is None else str(row["source_name"]),
                here=bool(row["here"]),
            )
            for row in rows
        ]

    async def _folder_marks(self, folder_ids: Sequence[str]) -> dict[str, GrantMark]:
        wanted = [folder_id for folder_id in folder_ids if is_id(folder_id)]
        if not wanted:
            return {}
        if await self._db.fetch_one(_ANY_GRANT_AT_ALL) is None:
            return {}
        rows = await self._db.fetch_all(_EFFECTIVE_FOLDER_MARKS, {"folder_ids": json.dumps(wanted)})
        marks = {str(row["object_id"]): _effective_mark(row) for row in rows}
        return {
            folder_id: mark for folder_id, mark in marks.items() if mark.shared or mark.restricted
        }

    async def _site_marks(self, site_ids: Sequence[str]) -> dict[str, GrantMark]:
        wanted = [site_id for site_id in site_ids if is_id(site_id)]
        if not wanted:
            return {}
        if await self._db.fetch_one(_ANY_GRANT_AT_ALL) is None:
            return {}
        rows = await self._db.fetch_all(_SITE_MARKS, {"site_ids": json.dumps(wanted)})
        marks = {str(row["object_id"]): _effective_mark(row) for row in rows}
        return {site_id: mark for site_id, mark in marks.items() if mark.shared or mark.restricted}

    async def _asset_marks(self, asset_ids: Sequence[str]) -> dict[str, GrantMark]:
        wanted = [asset_id for asset_id in asset_ids if is_id(asset_id)]
        if not wanted:
            return {}
        if await self._db.fetch_one(_ANY_GRANT_AT_ALL) is None:
            return {}
        rows = await self._db.fetch_all(_EFFECTIVE_ASSET_MARKS, {"asset_ids": json.dumps(wanted)})
        marks = {str(row["object_id"]): _effective_mark(row) for row in rows}
        return {
            asset_id: mark for asset_id, mark in marks.items() if mark.shared or mark.restricted
        }
