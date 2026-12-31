# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saving a file to a device, with no location in it, and the record of who saved what."""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse

from sift.kernel import lanes, places, places_kept, wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.ingress import media_name
from sift.kernel.long_paths import system_path
from sift.kernel.reach import refuse_one
from sift.kernel.storage_waits import HeardPath, heard
from sift.kernel.wiring import SETTINGS_HUB, part_of
from sift.slices.auth import current_viewer, require_admin
from sift.slices.browse.models import SaveLogResponse, SaveRecord
from sift.slices.browse.router import _missing, _service, log
from sift.slices.browse.service import BrowseService

router = APIRouter(tags=["browse"])


#: The app setting that decides whether a guest may keep a copy. Read from the database on every
#: request that needs it, never cached, never copied into a session.
SAVE_TO_DEVICE_KEY = "guests.can_save_to_device"


#: Where a copy of a file with its location taken out waits while it is sent to somebody's device:
#: a folder of Sift's own cache, never beside the file in the library.
OUTGOING_DIR_NAME = places.OUTGOING_FOLDER


async def _guests_may_save(request: Request) -> bool:
    """Read the capability, now, from the database."""
    value = await part_of(request, SETTINGS_HUB).get_app(SAVE_TO_DEVICE_KEY)
    return bool(value)


def _refuse_cross_site(request: Request) -> None:
    """Refuse a request another site sent the browser here to make."""
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "that request didn't come from Sift")


@router.get("/assets/{asset_id}/save-to-device")
async def save_to_device(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[BrowseService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """Hand over a file this viewer can already see, with no location in it."""
    _refuse_cross_site(request)

    path = await access.locate(viewer, asset_id)
    if path is None:
        raise await refuse_one(access, viewer, asset_id, _missing)

    if not viewer.is_admin and not await _guests_may_save(request):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "an admin has turned off saving files to your device"
        )

    # The bytes are asked for BEFORE the save is recorded, and that ordering is load-bearing rather
    # than a nicety.
    try:
        there = await lanes.ask(path, partial(os.path.isfile, system_path(path)))
    except lanes.StoppedAnswering:
        there = False
    if not there:
        raise _missing()

    # A HEAD is the same question WITHOUT the bytes, which is what makes it the right thing for a
    # client to ask before it claims a download happened.
    if request.method == "HEAD":
        try:
            await heard(path, lambda waited: places.places_in(HeardPath(path, waited)))
        except places.CannotRemovePlaces as refusal:
            raise _cannot_take_the_place_out() from refusal
        except lanes.StoppedAnswering:
            raise _missing() from None
        return FileResponse(system_path(path), media_type="application/octet-stream")

    # THE COPY THAT LEAVES CARRIES NO LOCATION: where a picture was taken never leaves in anything
    # Sift hands out.
    try:
        # Given up only when the file's disk stops answering, never for how long the copy takes.
        outgoing = wiring.settings(request).cache_dir / OUTGOING_DIR_NAME
        unplaced = await heard(
            path, lambda waited: places_kept.kept_copy(HeardPath(path, waited), outgoing)
        )
    except places.CannotRemovePlaces as refusal:
        raise _cannot_take_the_place_out() from refusal
    except lanes.StoppedAnswering:
        raise _missing() from None

    await service.record_save(viewer, asset_id)
    log.info("browse.saved_to_device", viewer_id=viewer.id, asset_id=asset_id)
    # The name the file was imported under, not the name it happens to have on disk.
    asset = await access.open_asset(viewer, asset_id)
    filename = media_name((asset.original_filename if asset else None) or path.name, path)
    return FileResponse(
        system_path(unplaced or path), filename=filename, media_type="application/octet-stream"
    )


def _cannot_take_the_place_out() -> HTTPException:
    """The refusal of a file whose location cannot be taken out, one sentence for the GET and the
    HEAD that asks before it."""
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Sift couldn't remove the GPS location from this file, so the file wasn't saved to "
        "your device.",
    )


@router.get("/save-log")
async def save_log(
    service: Annotated[BrowseService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SaveLogResponse:
    """Who saved what, and when. Admin-only."""
    rows, total = await service.saves(limit=limit, offset=offset)
    return SaveLogResponse(items=[SaveRecord(**_record(row)) for row in rows], total=total)


@router.head("/assets/{asset_id}/save-to-device", include_in_schema=False)
async def save_to_device_head(
    asset_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[BrowseService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> Response:
    """The same question without the bytes: may I have this file, and is it still there?"""
    return await save_to_device(asset_id, request, access, service, viewer)


def _record(row: Mapping[str, Any]) -> dict[str, Any]:
    return dict(row)
