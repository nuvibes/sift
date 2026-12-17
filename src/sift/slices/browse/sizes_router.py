# SPDX-License-Identifier: AGPL-3.0-or-later
"""How big a selection of files is, for the bar that counts it."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.wire import Wire
from sift.slices.auth import csrf_protect, current_viewer
from sift.slices.browse.models import MembershipAsk

router = APIRouter()


class SelectionSize(Wire):
    """The bytes of the files asked about that the asker may see, and how many of them had a size.

    A file that is not there, not theirs, or held back by a shut vault adds nothing to either, so a
    `counted` below the number asked about says the total is not the whole selection's."""

    size_bytes: int = 0
    counted: int = 0


@router.post("/assets/sizes", dependencies=[Depends(csrf_protect)])
async def sizes_of_assets(
    body: MembershipAsk,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> SelectionSize:
    """How big these files are together. **This writes nothing.**"""
    size_bytes, counted = await access.sizes_of(viewer, body.asset_ids)
    return SelectionSize(size_bytes=size_bytes, counted=counted)
