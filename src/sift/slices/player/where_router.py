# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a file is on disk, for an admin's window to show it in the system's file manager.

Apart from `/local-file`, which feeds a drag out of Sift and so names no path for a file that holds
a place: showing a file in its folder takes nothing out, so it is answered for every file.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.front_door import came_from_outside
from sift.kernel.http import is_local_request
from sift.kernel.reach import refuse_one
from sift.kernel.wire import Wire
from sift.slices.auth import require_admin
from sift.slices.player.router import _machine_independent
from sift.slices.player.router_common import _missing

router = APIRouter()


class FileWhere(Wire):
    """Where one file is. Either may be None; the window decides which it can use."""

    path: str | None = None
    """The absolute path, answered only to a caller on this computer."""

    shared_path: str | None = None
    """The same file named so it means the same thing on any computer (a network share), or None."""


@router.get("/assets/{asset_id}/where")
async def where_the_file_is(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FileWhere:
    """Where the file is, so the window can show it in its folder. Opens nothing."""
    # As `/local-file`: a file held back by a shut vault is refused, and said so to its owner.
    asset = await access.open_asset(viewer, asset_id)
    if asset is None:
        raise await refuse_one(access, viewer, asset_id, _missing)
    located = await access.locate(viewer, asset.id)
    if located is None:
        raise _missing()
    local = not came_from_outside(request) and is_local_request(
        request.client.host if request.client else None, request.headers.keys()
    )
    return FileWhere(
        path=str(located) if local else None,
        shared_path=_machine_independent(located),
    )
