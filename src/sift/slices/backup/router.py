# SPDX-License-Identifier: AGPL-3.0-or-later
"""The backup endpoints, every one admin-only, enforced here on the server."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from sift.kernel.access import Viewer
from sift.kernel.jobs.clock import reschedule
from sift.kernel.long_paths import system_path
from sift.kernel.settings_registry import SettingError
from sift.kernel.wiring import QUEUE, part_of
from sift.slices.auth import SERVICE as AUTH
from sift.slices.auth import csrf_protect, require_admin, token_from
from sift.slices.backup.jobs import ask_to_save
from sift.slices.backup.keeping import Keeping, KeptBackup
from sift.slices.backup.models import (
    MAX_KEEP,
    BackupStarted,
    ContentPart,
    ContentsView,
    KeepingView,
    KeptBackupView,
    PruneRequest,
    RestoreResult,
    ScheduleUpdate,
    ScheduleView,
    UnmarkedBackupsView,
    UnmarkedBackupView,
)
from sift.slices.backup.retention import Reason, Tiers
from sift.slices.backup.service import (
    AT_KEY,
    DAILY_KEY,
    EVERY_DAYS_KEY,
    FOLDER_KEY,
    KEEP_KEY,
    MAX_KEEP_DAYS,
    MAX_KEEP_MONTHS,
    MAX_KEEP_WEEKS,
    MONTHLY_KEY,
    SERVICE,
    WEEKLY_KEY,
    BackupError,
    BackupService,
    Busy,
    DestinationRefused,
    NotThere,
)

router = APIRouter(prefix="/backup", tags=["backup"])

#: Read in pieces, so an upload can never exhaust the machine's memory.
_CHUNK = 1024 * 1024


def _service(request: Request) -> BackupService:
    return part_of(request, SERVICE)


def _refusal(error: BackupError) -> HTTPException:
    """Each refusal with its own status and sentence: 422 for the file, 409 for the folder."""
    if isinstance(error, (DestinationRefused, Busy)):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    if isinstance(error, NotThere):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


@router.post(
    "/export",
    response_model=BackupStarted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(csrf_protect)],
)
async def export_now(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
) -> BackupStarted:
    """Queue a backup into the backup folder, kept as saved by hand, and answer immediately.

    202: the backup is a task, minutes long on a large library, which the screen follows. A
    backup already asked for, or other work holding the library, is a 409 with its sentence.
    """
    try:
        job_id = await ask_to_save(_service(request), part_of(request, QUEUE), admin)
    except BackupError as error:
        raise _refusal(error) from error
    return BackupStarted(job_id=job_id)


@router.get("/saved/{name}", response_class=FileResponse)
async def copy_of(
    name: str,
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> FileResponse:
    """A copy of one listed backup for a browser on another device; any other name is a 404."""
    try:
        found = await _service(request).left_alone_file(name)
    except BackupError as error:
        raise _refusal(error) from error
    kind = "application/zip" if found.suffix == ".zip" else "application/octet-stream"
    return FileResponse(system_path(found), media_type=kind, filename=found.name)


@router.get("/contents", response_model=ContentsView)
async def contents(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> ContentsView:
    """What the next backup would hold beside the database, with the sizes measured so far."""
    service = _service(request)
    listed = await service.contents()
    return ContentsView(
        parts=[ContentPart(**one) for one in listed], measuring=service.sizes.measuring
    )


@router.post("/restore", response_model=RestoreResult, dependencies=[Depends(csrf_protect)])
async def restore(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
    file: Annotated[UploadFile, File()],
) -> RestoreResult:
    """Put a backup back, proving first that it is one and that this Sift can read it.

    The library that came back keeps the restoring admin signed in as they are now, with their
    present password, PIN and sign-in code; every other session and invite link from the backup's
    day is ended, and Hidden is shut."""
    service = _service(request)
    auth_service = part_of(request, AUTH)
    kept = await auth_service.keeping(admin.id, token_from(request))
    staged = await service.staged()
    try:
        # Opened and written on a thread, so an upload of gigabytes stalls nothing else.
        with await asyncio.to_thread(staged.open, "wb") as sink:
            while chunk := await file.read(_CHUNK):
                await asyncio.to_thread(sink.write, chunk)
        manifest = await service.restore(
            staged, admin, signed_in=lambda: auth_service.after_restore(kept)
        )
    except BackupError as error:
        raise _refusal(error) from error
    finally:
        await service.discard(staged)

    return RestoreResult(
        app_version=manifest["app_version"],
        created_at=manifest["created_at"],
        carried=list(manifest["carried"]),
    )


@router.get("/schedule", response_model=ScheduleView)
async def read_schedule(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> ScheduleView:
    """The automatic-backup settings as saved, and whether the folder is Sift's own."""
    return await _schedule_view(_service(request))


async def _schedule_view(service: BackupService) -> ScheduleView:
    folder = str(await service.setting(FOLDER_KEY) or "")
    return ScheduleView(
        every_days=int(await service.setting(EVERY_DAYS_KEY)),
        at=str(await service.setting(AT_KEY)),
        keep=int(await service.setting(KEEP_KEY)),
        daily=int(await service.setting(DAILY_KEY)),
        weekly=int(await service.setting(WEEKLY_KEY)),
        monthly=int(await service.setting(MONTHLY_KEY)),
        folder=folder,
        beside_sift_data=not folder.strip(),
        working=service.working,
    )


@router.put("/schedule", response_model=ScheduleView, dependencies=[Depends(csrf_protect)])
async def update_schedule(
    body: ScheduleUpdate,
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
) -> ScheduleView:
    """Save the schedule, checking the folder now as well as at run time."""
    service = _service(request)
    try:
        figures = {
            key: value
            for key, value in (
                (KEEP_KEY, body.keep),
                (DAILY_KEY, body.daily),
                (WEEKLY_KEY, body.weekly),
                (MONTHLY_KEY, body.monthly),
            )
            if value is not None
        }
        await service.set_schedule(
            admin,
            figures=figures,
            folder=body.folder,
            every_days=body.every_days,
            at=body.at,
        )
    except BackupError as error:
        raise _refusal(error) from error
    except SettingError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error

    await reschedule("backup")
    # Read back rather than echoed: a field left out kept what was stored.
    return await _schedule_view(service)


@router.get("/unmarked", response_model=UnmarkedBackupsView)
async def unmarked(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
) -> UnmarkedBackupsView:
    """The backups whose names carry no library's mark, which no rule deletes, with sizes."""
    return await _unmarked_view(_service(request))


async def _unmarked_view(service: BackupService) -> UnmarkedBackupsView:
    folder = await service.folder_now()
    return UnmarkedBackupsView(
        backups=[
            UnmarkedBackupView(
                name=one.name,
                taken_at=one.taken_at,
                size_bytes=one.size_bytes,
                saved=one.saved,
                path="" if folder is None else str(folder / one.name),
            )
            for one in await service.unmarked()
        ],
        recycle_bin=await service.recycles(),
        folder="" if folder is None else str(folder),
    )


@router.delete(
    "/unmarked/{name}",
    response_model=UnmarkedBackupsView,
    dependencies=[Depends(csrf_protect)],
)
async def delete_unmarked(
    name: str,
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
) -> UnmarkedBackupsView:
    """Delete one unmarked backup by the name the list showed, and answer the list as it stands."""
    service = _service(request)
    try:
        await service.delete_unmarked(name, admin)
    except BackupError as error:
        raise _refusal(error) from error
    return await _unmarked_view(service)


def _kept_view(one: KeptBackup, reason: Reason | None) -> KeptBackupView:
    return KeptBackupView(
        name=one.name,
        taken_at=int(one.taken_at),
        size_bytes=one.size_bytes,
        reason=None if reason is None else reason.value,
    )


def _keeping_view(keeping: Keeping) -> KeepingView:
    return KeepingView(
        folder=keeping.folder,
        readable=keeping.readable,
        kept=[_kept_view(one, reason) for one, reason in keeping.kept],
        going=[_kept_view(one, None) for one in keeping.going],
        going_bytes=keeping.going_bytes,
    )


@router.get("/kept", response_model=KeepingView)
async def kept(
    request: Request,
    _admin: Annotated[Viewer, Depends(require_admin)],
    daily: Annotated[int | None, Query(ge=1, le=MAX_KEEP_DAYS)] = None,
    weekly: Annotated[int | None, Query(ge=0, le=MAX_KEEP_WEEKS)] = None,
    monthly: Annotated[int | None, Query(ge=0, le=MAX_KEEP_MONTHS)] = None,
    keep: Annotated[int | None, Query(ge=1, le=MAX_KEEP)] = None,
) -> KeepingView:
    """What these figures would keep and delete in the backup folder now; a figure left out is
    the saved one. Reads only: nothing is deleted here."""
    service = _service(request)
    saved = await service.tiers()
    tiers = Tiers(
        daily=saved.daily if daily is None else daily,
        weekly=saved.weekly if weekly is None else weekly,
        monthly=saved.monthly if monthly is None else monthly,
        newest=saved.newest if keep is None else keep,
    )
    return _keeping_view(await service.keeping(tiers))


@router.post("/kept", response_model=KeepingView, dependencies=[Depends(csrf_protect)])
async def prune(
    body: PruneRequest,
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
) -> KeepingView:
    """Save the figures and delete the backups they let go, only those the screen listed.

    409 while a backup or a restore runs, or when the folder holds other backups than were shown;
    404 when the folder cannot be read. Nothing is deleted on any refusal."""
    service = _service(request)
    tiers = Tiers(daily=body.daily, weekly=body.weekly, monthly=body.monthly, newest=body.keep)
    try:
        keeping = await service.prune(admin, tiers, body.going)
    except BackupError as error:
        raise _refusal(error) from error
    except SettingError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    return _keeping_view(keeping)
