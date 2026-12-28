# SPDX-License-Identifier: AGPL-3.0-or-later
"""Change location's endpoints: admin-only, as every route naming a library folder's path is."""

from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.sentences_failed import FAILED
from sift.kernel.access.sentences_ledger import Group
from sift.kernel.access.sentences_pieces import Line, Piece, text_of, thing
from sift.kernel.access.sentences_things import files_listed
from sift.kernel.content import LibraryError, LibraryStore, Root
from sift.kernel.content.library import FolderNotAnswering, ask_folder
from sift.kernel.jobs import JobQueue
from sift.kernel.log import get_logger
from sift.kernel.paths import is_writable
from sift.kernel.seams import SettingsSeam
from sift.kernel.where import blurred, profile_to_blur
from sift.kernel.wire import details_on, pieces_of
from sift.kernel.wiring import part_or_none
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.library_roots.jobs import queue_scan
from sift.slices.library_roots.models import (
    FolderCheckView,
    LastLocationChange,
    LocationChange,
    LocationChangeAsked,
    LocationChanged,
    LocationCheckAsked,
    LocationCheckView,
    LocationPlanView,
    PlannedFolderView,
)
from sift.slices.library_roots.router import _refused, _rewatch, _root_view, _service
from sift.slices.library_roots.service import LibraryService

if TYPE_CHECKING:
    from sift.slices.library_roots.relocating import Planned
    from sift.slices.library_roots.relocation_check import Check, CheckedFile, FolderCheck

log = get_logger(__name__)

# Served under the library router, which gives it its prefix.
location_router = APIRouter(tags=["library"])

#: Where backups are saved, which a change of location names when it was in the old place too.
BACKUP_FOLDER_KEY = "backup.folder"

#: How long a drive letter is given to say which share it names before the plan is refused.
DRIVE_ANSWER_SECONDS = 10.0


async def _offered(viewer: Viewer, library: LibraryStore, asked: LocationChange) -> list[Planned]:
    """The library folders under the old start; one in Hidden only while Hidden is open."""
    from sift.slices.library_roots import relocating

    hidden = set() if viewer.show_hidden else await library.hidden_roots(viewer.id)
    roots = await library.roots()
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(
                relocating.plan, roots, asked.old_start, asked.new_start, hidden=hidden
            ),
            DRIVE_ANSWER_SECONDS,
        )
    except LibraryError as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal
    except TimeoutError as silent:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Windows didn't say which network share a drive letter points to. Choose the "
            "share itself instead of its drive letter.",
        ) from silent


async def _which(
    access: Repository, viewer: Viewer, one: FolderCheck
) -> tuple[Line, tuple[Group, ...]]:
    """What one folder's result says and lists for this viewer. A file they may not be shown is
    counted in the sentence and named nowhere."""
    if one.state != "done" or one.unreadable or one.sample_differs or not one.same:
        return one.line(), ()
    listed = [*one.missing_files, *one.other_size_files]
    standing = await access.standing_of(viewer, [key for each in listed for key in each.assets])
    shown = {key for key, concealed in standing.items() if not concealed or viewer.show_hidden}
    single: list[Piece | None] = []
    groups: list[Group] = []
    for files, count, what in (
        (one.missing_files, one.missing, "missing"),
        (one.other_size_files, one.other_size, "with a different size"),
    ):
        named = tuple(_checked(each) for each in files if shown.issuperset(each.assets))
        single.append(named[0] if count == 1 and named else None)
        if count > 1 and named:
            total = count - (len(files) - len(named))
            words = f"{files_listed(len(named), total)} {what}"
            groups.append(Group(kind=FAILED, words=words, things=named))
    return one.line(*single), tuple(groups)


def _checked(one: CheckedFile) -> Piece:
    """The file by its path under the folder: a way to it, or plain where it stands for several
    or for none."""
    if len(one.assets) == 1:
        return thing("asset", one.assets[0], one.rel_path)
    return Piece(one.rel_path)


async def _check_view(
    check: Check, profile: PurePath | None, *, access: Repository, viewer: Viewer
) -> LocationCheckView:
    said = [await _which(access, viewer, one) for one in check.folders]
    return LocationCheckView(
        id=check.id,
        state=check.state,
        folders=[
            FolderCheckView(
                root_id=one.root_id,
                name=one.name,
                path=blurred(str(one.old_path), profile),
                new_path=blurred(str(one.new_path), profile),
                state=one.state,
                folders_listed=one.folders_listed,
                files_found=one.files_found,
                known=one.known,
                same=one.same,
                missing=one.missing,
                other_size=one.other_size,
                unknown=one.unknown,
                sampled=one.sampled,
                verdict=one.verdict,
                said=text_of(line),
                said_pieces=pieces_of(line),
                which=details_on(groups),
            )
            for one, (line, groups) in zip(check.folders, said, strict=True)
        ],
    )


@location_router.post("/roots/change-location/plan", dependencies=[Depends(csrf_protect)])
async def plan_location_change(
    body: LocationChange,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    preferences: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> LocationPlanView:
    """Which library folders are under the old start, and where each would be. Reads no disk."""
    profile = await profile_to_blur(viewer, preferences)
    return LocationPlanView(
        folders=[
            PlannedFolderView(
                root_id=one.root.id,
                name=one.root.name,
                path=blurred(one.root.abs_path, profile),
                new_path=blurred(str(one.new_path), profile),
            )
            for one in await _offered(viewer, library, body)
        ]
    )


@location_router.post("/roots/change-location/check", dependencies=[Depends(csrf_protect)])
async def check_location_change(
    body: LocationCheckAsked,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    service: Annotated[LibraryService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    preferences: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> LocationCheckView:
    """Start comparing what the library knows with what is at the new place, in the background."""
    offered = {one.root.id: one for one in await _offered(viewer, library, body)}
    if any(root_id not in offered for root_id in body.root_ids):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "That library folder isn't in the old location."
        )
    # Never empty: at least one id is asked for, and every one is offered.
    check = await service.relocations.start(
        [offered[root_id] for root_id in dict.fromkeys(body.root_ids)],
        old_start=body.old_start.strip(),
        new_start=body.new_start.strip(),
    )
    profile = await profile_to_blur(viewer, preferences)
    return await _check_view(check, profile, access=access, viewer=viewer)


@location_router.get("/roots/change-location/check/{check_id}")
async def location_check(
    check_id: str,
    service: Annotated[LibraryService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    preferences: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> LocationCheckView:
    """A check as it stands; asked again while it runs. Checks are kept in memory, so one from
    before a restart is gone (410), which an admin is told apart from a page that isn't there."""
    check = service.relocations.get(check_id)
    if check is None:
        raise HTTPException(
            status.HTTP_410_GONE, "That check has expired. Check the new location again."
        )
    profile = await profile_to_blur(viewer, preferences)
    return await _check_view(check, profile, access=access, viewer=viewer)


@location_router.delete(
    "/roots/change-location/check/{check_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def cancel_location_check(
    check_id: str,
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Stop a check; one no longer in hand is already stopped."""
    service.relocations.cancel(check_id)


@location_router.get("/roots/change-location/last")
async def last_location_change(
    library: Annotated[LibraryStore, Depends(wiring.library)],
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> LastLocationChange | None:
    """The newest change of location, for an Undo; None when there is none, or none to show."""
    last = await service.relocations.last()
    if last is None:
        return None
    hidden = set() if viewer.show_hidden else await library.hidden_roots(viewer.id)
    shown = [root_id for root_id in last.roots if root_id not in hidden]
    if not shown:
        return None
    return LastLocationChange(
        id=last.id,
        moved_at=last.moved_at,
        from_start=last.from_start,
        to_start=last.to_start,
        root_ids=shown,
    )


@location_router.post("/roots/change-location", dependencies=[Depends(csrf_protect)])
async def change_location(
    body: LocationChangeAsked,
    request: Request,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    service: Annotated[LibraryService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    preferences: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> LocationChanged:
    """Point the chosen library folders at their new place together, keeping everything Sift
    knows about every file; then scan them, which finds what the check found."""
    check = service.relocations.get(body.check_id)
    old_start = check.old_start if check is not None else ""
    try:
        moved = await service.relocations.apply(
            body.check_id, body.root_ids, go_on=body.go_on, moved_by=viewer.id
        )
    except LibraryError as refusal:
        raise _refused(refusal) from refusal
    await _rewatch(request)
    await _grants_follow(library, moved)
    notes = [
        "Sift didn't copy, move or delete any file. Keep the old copy until Sift has scanned the "
        "new location."
    ]
    if await _scan_new_places(request, queue, moved, viewer):
        notes.append(
            "Sift first measures how fast the new location is, then scans the files there."
        )
    profile = await profile_to_blur(viewer, preferences)
    notes += await _still_to_do(moved, old_start, preferences, profile)
    hidden = await library.hidden_roots(viewer.id)
    return LocationChanged(
        moved=[_root_view(root, profile=profile, hidden=root.id in hidden) for root in moved],
        notes=notes,
    )


async def _grants_follow(library: LibraryStore, moved: list[Root]) -> None:
    """The folder picker may open the new places, and gives back the old ones nothing uses."""
    for root in moved:
        try:
            await library.ensure_grant(Path(root.abs_path))
        except LibraryError:
            # The picker's confinement only: a library folder is read without a grant.
            log.info("library.relocated_without_grant", root_id=root.id)
    await library.release_unused_grants()


async def _scan_new_places(
    request: Request, queue: JobQueue, moved: list[Root], viewer: Viewer
) -> bool:
    """A scan of each new place; a storage never measured is measured briefly first, as for a
    folder added there. Whether one was."""
    react = part_or_none(request, wiring.ON_FOLDER_ADDED)
    measuring = False
    for root in moved:
        taken = await react(root.id, viewer.id, True) if react is not None else False
        measuring = measuring or taken
        if not taken:
            await queue_scan(queue, {"root_id": root.id}, requested_by=viewer.id)
    return measuring


async def _refuses_writes(folder: Path) -> bool:
    """Whether the folder said Sift can't write in it; one that does not answer has not said so."""
    try:
        return not await ask_folder(folder, partial(is_writable, folder))
    except FolderNotAnswering:
        return False


async def _still_to_do(
    moved: list[Root], old_start: str, preferences: SettingsSeam, profile: PurePath | None
) -> list[str]:
    """What holds a path and did not follow, in sentences: a new place Sift can't write in, and a
    backup folder in the old place."""
    from sift.slices.library_roots import relocating

    notes = [
        f"Sift can't write at the new location of {root.name}, so downloads, Organize and "
        "deleting can't change files there."
        for root in moved
        if await _refuses_writes(Path(root.abs_path))
    ]
    backups = str(await preferences.get_app(BACKUP_FOLDER_KEY) or "").strip()
    if backups and old_start and relocating.under(Path(old_start), Path(backups)) is not None:
        notes.append(
            f"Your backup folder is still {blurred(backups, profile)}. If you moved the backups "
            "too, choose the backup folder again in Settings > Backup and restore."
        )
    return notes
