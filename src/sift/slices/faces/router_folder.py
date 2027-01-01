# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
import tempfile
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    status,
)
from starlette.datastructures import UploadFile as StarletteUpload
from starlette.exceptions import HTTPException as StarletteHTTPException

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.content import LibraryError, LibraryStore, resolve_directory
from sift.kernel.content.library import FolderNotAnswering, ask_folder
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.wire import Wire
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.faces import folder_import
from sift.slices.faces.folder_import import BESIDE_WORDS, FACE_FOLDER_IMPORT, headed
from sift.slices.faces.models import Finding
from sift.slices.faces.models_http import FolderByPath, FolderImportStarted
from sift.slices.faces.router_common import (
    _off,
    _service,
    log,
)
from sift.slices.faces.service import (
    FaceService,
)
from sift.slices.faces.store_left_out import LeftOutStore

router = APIRouter(tags=["faces"])


def _stage(destination: Path, body: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(body)


_FOLDER_BODY = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "required": ["files"],
                "properties": {
                    "files": {"type": "array", "items": {"type": "string", "format": "binary"}},
                },
            }
        }
    },
}


@dataclass(frozen=True, slots=True)
class FolderUpload:
    files: list[StarletteUpload]


async def _read_folder_form(request: Request) -> AsyncIterator[FolderUpload]:
    # quirk: FastAPI parses a declared form with the default cap of a thousand files, and cannot be told another
    try:
        form = await request.form(max_files=folder_import.MAX_FOLDER_FILES + 1, max_fields=8)
    except StarletteHTTPException as error:
        if "too many files" in str(error.detail).casefold():
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                _too_many_files(),
            ) from error
        raise
    try:
        files = [one for one in form.getlist("files") if isinstance(one, StarletteUpload)]
        if not files:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a folder to import.")
        yield FolderUpload(files=files)
    finally:
        await form.close()


def _safe_relative(name: str) -> PurePosixPath | None:
    cleaned = PurePosixPath(name.replace("\\", "/"))
    if cleaned.is_absolute() or not cleaned.parts:
        return None
    if any(part in {"", ".", ".."} for part in cleaned.parts):
        return None
    if any(":" in part for part in cleaned.parts):
        return None
    return cleaned


def _drop_the_chosen_folder(paths: Sequence[PurePosixPath]) -> list[PurePosixPath]:
    # quirk: A browser puts the chosen folder's own name in front of every path it sends
    if not paths:
        return []
    first = {path.parts[0] for path in paths}
    if len(first) != 1 or any(len(path.parts) < 3 for path in paths):
        return list(paths)
    return [PurePosixPath(*path.parts[1:]) for path in paths]


def _too_many_files() -> str:
    return (
        f"That's more than {folder_import.MAX_FOLDER_FILES:,} files. Import the folder in"
        " smaller parts."
    )


def _unstage(folder: Path) -> None:
    # nosemgrep: sift-no-file-removal-outside-delete-trash
    shutil.rmtree(folder, ignore_errors=True)


async def _queue_import(queue: JobQueue, viewer: Viewer, payload: dict[str, object]) -> str:
    return await queue.enqueue(FACE_FOLDER_IMPORT, payload, requested_by=viewer.id, max_attempts=1)


@router.post(
    "/faces/references/folder/path",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(csrf_protect)],
)
async def import_reference_folder_by_path(
    body: FolderByPath,
    viewer: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[FaceService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
) -> FolderImportStarted:
    """Import a folder of people that sits on the machine Sift runs on, read by Sift from its path.

    The folder must be inside one Sift has been given (`Settings > Library` and the folder dialog
    give them): the same confinement the folder picker keeps, so this door reads nothing the picker
    could not show. Answers immediately with the task; the folder is read by the task.
    """
    if not await service.enabled():
        raise _off()
    try:
        folder = await ask_folder(Path(body.path), partial(resolve_directory, Path(body.path)))
    except FolderNotAnswering as silent:
        raise HTTPException(status.HTTP_409_CONFLICT, str(silent)) from silent
    except LibraryError as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal
    covering = [
        grant
        for grant in await library.grants()
        if folder_import.inside(folder, Path(grant.abs_path))
    ]
    if not covering:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Sift doesn't have access to that folder. Choose it again.",
        )
    grant = covering[0]
    within = folder.relative_to(Path(grant.abs_path)).as_posix()
    job_id = await _queue_import(
        queue, viewer, {"grant": grant.id, "within": "" if within == "." else within}
    )
    log.info("faces.folder.queued", door="path")
    return FolderImportStarted(job_id=job_id)


@router.post(
    "/faces/references/folder",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(csrf_protect)],
    openapi_extra={"requestBody": _FOLDER_BODY},
)
async def import_reference_folder(
    # quirk: FastAPI runs a route's dependencies in the order its parameters are declared
    viewer: Annotated[Viewer, Depends(require_admin)],
    upload: Annotated[FolderUpload, Depends(_read_folder_form)],
    service: Annotated[FaceService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> FolderImportStarted:
    """Take in a folder of folders sent from a browser on another device: one per person, full of
    pictures of them, the folder a file sat in being the person's name.

    The files are copied under Sift's cache and the same task as the path door reads them, so the
    request ends when the upload does. The copy goes when the task ends.
    """
    if not await service.enabled():
        raise _off()

    files = upload.files
    claimed = [(_safe_relative(one.filename or ""), one) for one in files]
    if any(path is None for path, _ in claimed):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "One of those files isn't inside the folder you chose."
        )
    if len(claimed) > folder_import.MAX_FOLDER_FILES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, _too_many_files())

    sent_paths = [path for path, _ in claimed if path is not None]
    paths = _drop_the_chosen_folder(sent_paths)
    named = sent_paths[0].parts[0] if sent_paths and paths != sent_paths else None
    root = Path(
        await asyncio.to_thread(
            tempfile.mkdtemp, prefix=folder_import.STAGED_PREFIX, dir=service.scratch_root()
        )
    )
    try:
        written = 0
        for path, sent in zip(paths, [one for _, one in claimed], strict=True):
            if len(path.parts) < 2:
                continue
            body = await sent.read()
            written += len(body)
            if written > folder_import.MAX_FOLDER_BYTES:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "That folder is too large. Import it in smaller parts.",
                )
            await asyncio.to_thread(_stage, root / Path(*path.parts), body)
        job_id = await _queue_import(
            queue, viewer, {"staged": root.name, **({"named": named} if named else {})}
        )
    except BaseException:
        await asyncio.to_thread(_unstage, root)
        raise
    log.info("faces.folder.queued", door="upload")
    return FolderImportStarted(job_id=job_id)


class LeftOutFiles(Wire):
    """What a folder import counts under one reason: photos left out, files that are no photo, or
    folders to check."""

    reason: str
    words: str
    files: list[str]


class FolderLeftOut(Wire):
    """What a folder import's report counts, in its order: the photos left out, most common reason
    first, then the files that are no photo and the folders to check. Each path is inside the chosen
    folder."""

    left_out: list[LeftOutFiles]


@router.get("/faces/references/folder/{job_id}/left-out")
async def folder_left_out(
    job_id: str,
    viewer: Annotated[Viewer, Depends(require_admin)],
    database: Annotated[Database, Depends(wiring.database)],
) -> FolderLeftOut:
    """The files behind each count of a folder import's report. Only the latest import has any."""
    by_reason: dict[str, list[str]] = {}
    for file, reason in await LeftOutStore(database).of(job_id):
        by_reason.setdefault(reason, []).append(file)
    beside = [reason.value for reason in BESIDE_WORDS]
    ordered = sorted(
        by_reason.items(),
        key=lambda item: (beside.index(item[0]) + 1 if item[0] in beside else 0, -len(item[1])),
    )
    return FolderLeftOut(
        left_out=[
            LeftOutFiles(reason=reason, words=headed(Finding(reason), len(files)), files=files)
            for reason, files in ordered
        ]
    )
