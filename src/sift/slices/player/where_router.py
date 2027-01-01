# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.front_door import on_sifts_own_device
from sift.kernel.reach import refuse_one
from sift.kernel.wire import Wire
from sift.slices.auth import require_admin
from sift.slices.player.router import _machine_independent
from sift.slices.player.router_common import _missing

router = APIRouter()


class FileWhere(Wire):
    """Where one file is. Either may be None; the window decides which it can use."""

    path: str | None = None

    shared_path: str | None = None


@router.get("/assets/{asset_id}/where")
async def where_the_file_is(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FileWhere:
    """Where the file is, so the window can show it in its folder. Opens nothing."""
    asset = await access.open_asset(viewer, asset_id)
    if asset is None:
        raise await refuse_one(access, viewer, asset_id, _missing)
    located = await access.locate(viewer, asset.id)
    if located is None:
        raise _missing()
    return FileWhere(
        path=str(located) if on_sifts_own_device(request) else None,
        shared_path=_machine_independent(located),
    )
