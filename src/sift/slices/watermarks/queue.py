# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from sift.kernel.access import Viewer
from sift.kernel.workbench import ASSET, Preview
from sift.slices.watermarks.service import QUEUE, WatermarkService

PREVIEW = 4


class WatermarkFilings:
    name = QUEUE
    reversible = True

    def __init__(self, service: WatermarkService) -> None:
        self._service = service

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        wanted = _record(payload)[2][:PREVIEW]
        if not wanted:
            return ()
        allowed = await self._service.visible_of(viewer, wanted)
        return tuple(
            Preview(kind=ASSET, id=one, href=f"/asset/{one}") for one in wanted if one in allowed
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        username_id, site, assets = _record(payload)
        if not assets or not (username_id or site):
            return False
        return await self._service.take_back(
            username_id=username_id or None, site=site or None, asset_ids=assets
        )


def _record(payload: str) -> tuple[str, str, list[str]]:
    try:
        found = json.loads(payload)
    except (TypeError, ValueError):
        return "", "", []
    if not isinstance(found, dict) or found.get("kind") != "filed":
        return "", "", []
    assets = found.get("assets")
    return (
        str(found.get("username_id") or ""),
        str(found.get("site") or found.get("platform") or ""),
        [str(one) for one in assets] if isinstance(assets, list) else [],
    )
