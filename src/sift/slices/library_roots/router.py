# SPDX-License-Identifier: AGPL-3.0-or-later
"""The library's endpoints: the roots, admin-only, and the folder tree, scoped to whoever asks."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePath, PurePosixPath
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status

from sift.kernel import lanes, wiring
from sift.kernel.access import (
    Folder,
    FolderContents,
    GrantMark,
    ObjectType,
    Repository,
    Viewer,
)
from sift.kernel.access.catalog import marked_folders
from sift.kernel.access.held_follows import follow_again, still_hidden_through
from sift.kernel.access.history_sources import folder_ids
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce
from sift.kernel.config import Settings
from sift.kernel.content import FolderRow, LibraryError, LibraryStore, Root, RootKind
from sift.kernel.content.library import (
    FolderMissing,
    FolderNotAnswering,
    FolderSilent,
    named_after,
)
from sift.kernel.db import Database
from sift.kernel.hardware import machine_name
from sift.kernel.jobs import WAITED_ON_PRIORITY, JobQueue
from sift.kernel.ledger import Actor
from sift.kernel.library_write import LibraryWriteRefused, check_folder_may_change
from sift.kernel.log import get_logger
from sift.kernel.long_paths import stat_whole
from sift.kernel.paths import PathEscape, Presence, confine, is_writable, presence
from sift.kernel.seams import SettingsSeam
from sift.kernel.told_outside import answering_outside, folder_by_name
from sift.kernel.vocabulary import Subject
from sift.kernel.where import blurred, profile_to_blur
from sift.kernel.wiring import part_of, part_or_none
from sift.kernel.workbench import Recorder
from sift.slices.auth import csrf_protect, current_viewer, require_admin, require_vault_pin
from sift.slices.library_roots import quarantine
from sift.slices.library_roots import queue as queues
from sift.slices.library_roots.browse import BrowseRefused, look, machine_roots
from sift.slices.library_roots.jobs import SCAN, queue_scan, scan_shape
from sift.slices.library_roots.models import (
    BringBack,
    BroughtBack,
    BrowseEntry,
    BrowseView,
    FolderChange,
    FolderDetail,
    FolderFacts,
    FolderProperties,
    FoldersFacts,
    FoldersView,
    FolderView,
    GrantsView,
    GrantView,
    NewFolder,
    NewGrant,
    NewRoot,
    QuarantinedView,
    QuarantineView,
    RejectionView,
    RootChange,
    RootMoved,
    RootRejectionsView,
    RootsView,
    RootView,
)
from sift.slices.library_roots.service import REMOVED_FROM_SIFT, SERVICE, LibraryService
from sift.slices.library_roots.watcher import WATCHER

log = get_logger(__name__)

router = APIRouter(prefix="/library", tags=["library"])


def _service(request: Request) -> LibraryService:
    return part_of(request, SERVICE)


async def _rewatch(request: Request) -> None:
    """Tell the watcher, if one runs, that the roots changed, rather than wait for a restart."""
    watcher = part_or_none(request, WATCHER)
    if watcher is not None:
        await watcher.refresh_if_watching()


#: Enough for a busy share.
_REACHABLE_TIMEOUT = 1.5


async def _reachable(path: Path) -> bool:
    """Whether a folder on another machine answers, without a dead mount holding the request."""
    return await _presence_elsewhere(path) == "here"


async def _presence_elsewhere(path: Path) -> Presence:
    """`presence` for a folder on another machine; one that did not answer in time is silent."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(presence, path), _REACHABLE_TIMEOUT)
    except (TimeoutError, OSError):
        return "silent"


#: What a library folder Sift may not write in costs, for the sentence on its row.
_ROW_COST = "Sift can't rename, move or modify the files in it"


async def _why_not_written(path: Path) -> str | None:
    """The reason this folder refuses writing now; None too where the disk did not say in time."""
    try:
        await asyncio.wait_for(check_folder_may_change(path, so=_ROW_COST), _REACHABLE_TIMEOUT)
    except LibraryWriteRefused as refused:
        gone = isinstance(refused.__cause__, FolderMissing | FolderSilent)
        return None if gone else str(refused)
    except (TimeoutError, lanes.StoppedAnswering):
        return None
    return None


async def _refusing(roots: Sequence[Root]) -> dict[str, str | None]:
    """The reason each of these library folders refuses writing, all asked together."""
    said = await asyncio.gather(*(_why_not_written(Path(one.abs_path)) for one in roots))
    return dict(zip((one.id for one in roots), said, strict=True))


def _refused(refusal: LibraryError) -> HTTPException:
    """A folder that can't be used is a 400; one whose storage didn't answer, a 409 to try again."""
    silent = isinstance(refusal, FolderNotAnswering)
    code = status.HTTP_409_CONFLICT if silent else status.HTTP_400_BAD_REQUEST
    return HTTPException(code, str(refusal))


def _root_view(
    root: Root,
    *,
    profile: PurePath | None = None,
    hidden: bool = False,
    mark: GrantMark | None = None,
    reachable: bool | None = None,
    presence: Presence | None = None,
    cannot_write: str | None = None,
    machine: str | None = None,
    scanning: bool = False,
    placed: bool = True,
) -> RootView:
    """A root as a screen sees it: `hidden` is the asker's own, `mark` comes from its top folder.
    Not `placed`, it is named without where it sits on this computer."""
    return RootView(
        id=root.id,
        name=folder_by_name(named_after(Path(root.abs_path))),
        path=blurred(str(root.abs_path), profile) if placed else "",
        kind=root.kind,
        vault=hidden,
        created_at=root.created_at,
        shared=mark.shared if mark else False,
        restricted=mark.restricted if mark else False,
        shared_here=mark.shared_here if mark else False,
        restricted_here=mark.restricted_here if mark else False,
        guests_off=mark.guests_off if mark else False,
        reachable=reachable,
        presence=presence,
        cannot_write=cannot_write,
        machine=machine if placed else None,
        scanning=scanning,
    )


def _folder_view(
    folder: Folder,
    viewer: Viewer,
    mark: GrantMark | None = None,
    refused: tuple[bool, bool] = (False, False),
    writable: bool | None = None,
) -> FolderView:
    return FolderView(
        id=folder.id,
        root_id=folder.root_id,
        parent_id=folder.parent_id,
        name=folder.name,
        # A path names the folders above, which may not be this viewer's to see.
        rel_path=folder.rel_path if viewer.is_admin else "",
        shared=mark.shared if mark else False,
        restricted=mark.restricted if mark else False,
        shared_here=mark.shared_here if mark else False,
        restricted_here=mark.restricted_here if mark else False,
        guests_off=mark.guests_off if mark else False,
        hidden=folder.vault,
        keep_local=refused[0],
        keep_from_swaps=refused[1],
        writable=writable,
    )


async def _writable_roots(
    library: LibraryStore, root_ids: set[str], *, wait: bool
) -> dict[str, bool | None]:
    """Whether Sift may write in each of these libraries, asked of the disk now and never stored;
    None for a share where nobody `wait`s for it."""
    roots = [root for root in await library.roots() if root.id in root_ids]

    async def asked(root: Root) -> bool | None:
        if root.kind == RootKind.NAS and not wait:
            return None
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(is_writable, Path(root.abs_path)), _REACHABLE_TIMEOUT
            )
        except (TimeoutError, OSError):
            return False

    answers = await asyncio.gather(*(asked(root) for root in roots))
    return {root.id: answer for root, answer in zip(roots, answers, strict=True)}


@router.get("/grants")
async def list_grants(
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> GrantsView:
    """The folders Sift has been given, which is the set the picker is allowed to look inside."""
    return GrantsView(
        grants=[
            GrantView(id=grant.id, path=grant.abs_path, granted_at=grant.granted_at)
            for grant in await library.grants()
        ]
    )


@router.post("/grants", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
async def add_grant(
    body: NewGrant,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> GrantView:
    """Record a folder chosen in the operating system's folder dialog; refusals are 400s with their
    sentence."""
    try:
        grant = await library.grant(Path(body.path))
    except LibraryError as refusal:
        raise _refused(refusal) from refusal
    return GrantView(id=grant.id, path=grant.abs_path, granted_at=grant.granted_at)


#: The most file-name patterns one listing takes, and the longest of them.
_MOST_NAMES = 8
_LONGEST_NAME = 64


@router.get("/browse")
async def browse(
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    path: str | None = None,
    scope: Literal["granted", "machine"] = "granted",
    files: Annotated[list[str] | None, Query()] = None,
) -> BrowseView:
    """The folders inside a place Sift has, so one can be picked, and with `files` the files whose
    names match those patterns. Admin-only, read-only, confined to the library folders and grants."""
    names = files or []
    if len(names) > _MOST_NAMES or any(len(name) > _LONGEST_NAME for name in names):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ask for fewer or shorter filenames.")
    if scope == "machine":
        # The whole computer, so a remote Sift can be administered; it grants nothing.
        roots = await machine_roots()
    else:
        roots = await _places(library)
    try:
        listing = await look(roots, Path(path) if path else None, names)
    except BrowseRefused as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal

    return BrowseView(
        path=listing.path,
        entries=[BrowseEntry(name=entry.name, path=entry.path) for entry in listing.entries],
        breadcrumb=[BrowseEntry(name=crumb.name, path=crumb.path) for crumb in listing.breadcrumb],
        file_count=listing.file_count,
        nothing_granted=listing.nothing_granted,
        writable=listing.writable,
        read_only_mount=listing.read_only_mount,
        files=[BrowseEntry(name=entry.name, path=entry.path) for entry in listing.files],
    )


async def _places(library: LibraryStore) -> list[Path]:
    """Every folder Sift has: the library folders and the grants, each once."""
    places = [grant.abs_path for grant in await library.grants()]
    places += [root.abs_path for root in await library.roots()]
    seen: dict[str, Path] = {}
    for place in places:
        seen.setdefault(place, Path(place))
    return list(seen.values())


@router.get("/roots")
async def list_roots(
    request: Request,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    access: Annotated[Repository, Depends(wiring.access)],
    preferences: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    wait: Annotated[bool, Query()] = True,
) -> RootsView:
    """Every library root. Admin-only: the list describes the server's disk, and from outside
    it names each root without its path or this computer. While Hidden is locked, a folder in it
    is not listed, and `hidden_left_out` says that some are not.
    Without `wait`, no share is asked whether it answers: its `reachable` and `presence` are null."""
    hidden = await library.hidden_roots(viewer.id)
    # Whose folders may still arrive: a scan of the root or of a folder in it, waiting or running.
    scanning = {str(payload.get("root_id")) for payload in await queue.live_payloads(SCAN)}
    every = await library.roots()
    # A root not yet scanned has no top folder, so no mark.
    tops = {
        folder.root_id: folder for folder in await access.visible_folders(viewer, top_level=True)
    }
    left_out = set[str]()
    if not viewer.show_hidden:
        # Hidden as a library folder, or as the top folder its row's own menu hides.
        opened = replace(viewer, show_hidden=True)
        there = {one.root_id for one in await access.visible_folders(opened, top_level=True)}
        left_out = hidden | (there - tops.keys())
    roots = [root for root in every if root.id not in left_out]
    marks = await access.visible_marks(
        viewer, ObjectType.FOLDER, [folder.id for folder in tops.values()]
    )
    # Shares are asked together, so several dead ones cost one timeout; local roots are a stat.
    elsewhere = [root for root in roots if root.kind == RootKind.NAS] if wait else []
    answered = await asyncio.gather(
        *(_presence_elsewhere(Path(root.abs_path)) for root in elsewhere)
    )
    where = dict(zip((root.id for root in elsewhere), answered, strict=True))
    for root in roots:
        if root.kind != RootKind.NAS:
            where[root.id] = presence(Path(root.abs_path))
    cannot_write = await _refusing([root for root in roots if where.get(root.id) == "here"])
    # `reachable` is the older one-word reading of `presence`.
    reachable = {root_id: found == "here" for root_id, found in where.items()}
    # One machine runs this server, so one answer for every local root.
    here = machine_name()
    profile = await profile_to_blur(viewer, preferences)
    return RootsView(
        roots=[
            _root_view(
                root,
                profile=profile,
                hidden=root.id in hidden,
                mark=marks.get(tops[root.id].id) if root.id in tops else None,
                reachable=reachable.get(root.id),
                presence=where.get(root.id),
                cannot_write=cannot_write.get(root.id),
                machine=None if root.kind == RootKind.NAS else here,
                scanning=root.id in scanning,
                placed=not answering_outside(),
            )
            for root in roots
        ],
        hidden_left_out=len(roots) < len(every),
    )


@router.post("/roots", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
async def add_root(
    body: NewRoot,
    request: Request,
    service: Annotated[LibraryService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RootView:
    """Point Sift at a folder; refusals are 400s with their sentence. Adding into the vault needs a
    PIN."""
    if body.vault:
        await require_vault_pin(request, viewer)
    try:
        root = await service.add_root(abs_path=Path(body.abs_path))
    except LibraryError as refusal:
        raise _refused(refusal) from refusal
    await _rewatch(request)
    # Read it now, since watching only reports later changes.
    # The folder-added reaction goes first and may hold the scan behind a benchmark.
    react = part_or_none(request, wiring.ON_FOLDER_ADDED)
    taken_over = await react(root.id, viewer.id, body.scan) if react is not None else False
    if body.scan and not taken_over:
        # See `jobs.requested_by`.
        await queue_scan(queue, {"root_id": root.id}, requested_by=viewer.id)
    if body.vault:
        await service.set_root_hidden(viewer, root.id, hidden=True)
    return _root_view(root, hidden=body.vault)


@router.patch("/roots/{root_id}", dependencies=[Depends(csrf_protect)])
async def change_root(
    root_id: str,
    body: RootChange,
    request: Request,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    database: Annotated[Database, Depends(wiring.database)],
) -> RootView:
    """Change whether this user keeps a root in the vault: hiding needs a PIN, showing needs Hidden
    open. Shown again, it answers how many files that left it are still hidden by themselves."""
    if body.vault:
        await require_vault_pin(request, viewer)
    if body.vault is False and not viewer.show_hidden:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Unlock Hidden before you unhide a library folder.",
        )
    root = await library.get_root(root_id)
    if root is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That library folder isn't in your library anymore."
        )
    if body.vault is not None:
        await library.set_root_hidden(viewer.id, root_id, hidden=body.vault)
    view = _root_view(root, hidden=root_id in await library.hidden_roots(viewer.id))
    if body.vault is False:
        await follow_again(database, viewer.id, "root", root_id, "hidden")
        view.still_hidden = await still_hidden_through(database, viewer, root_id)
    return view


@router.delete(
    "/roots/{root_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def remove_root(
    root_id: str,
    request: Request,
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Forget a root and everything indexed under it. Deletes no file."""
    try:
        removed = await service.remove_root(root_id, actor=Actor.user(viewer.id))
    except LibraryError as refusal:
        raise HTTPException(status.HTTP_409_CONFLICT, str(refusal)) from refusal
    if not removed:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That library folder isn't in your library anymore."
        )
    await _rewatch(request)


@router.post(
    "/roots/{root_id}/rescan",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(csrf_protect)],
)
async def rescan_root(
    root_id: str,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    folder_id: Annotated[str | None, Query()] = None,
    scan_only: Annotated[bool, Query()] = False,
) -> dict[str, str]:
    """Walk a root again now, or one folder of it; an unknown root or folder is a 404, not a failed
    job."""
    if await library.get_root(root_id) is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That library folder isn't in your library anymore."
        )
    folder = None
    if folder_id is not None:
        folder = await library.get_folder(folder_id)
        if folder is None or folder.root_id != root_id:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "That folder isn't in that library folder anymore."
            )
    # `scan_shape` gives a press and the watcher the same spelling, so the dedupe sees them.
    payload: dict[str, object] = scan_shape(root_id, folder)
    # Only when asked; left out when false so an ordinary rescan keeps its dedupe identity.
    if scan_only:
        payload["scan_only"] = True
    # Deduped against a double press, and at the waited-on priority so a press waits for one job at
    # most.
    # A scan the machine started stays at the ordinary priority.
    job_id = await queue_scan(queue, payload, priority=WAITED_ON_PRIORITY, requested_by=viewer.id)
    return {"job_id": job_id}


#: The count beside them says how many there are.
REJECTIONS_PAGE = 500


@router.get("/quarantine", response_model=QuarantineView)
async def quarantined(
    library: Annotated[LibraryStore, Depends(wiring.library)],
    database: Annotated[Database, Depends(wiring.database)],
    settings: Annotated[Settings, Depends(wiring.settings)],
    preferences: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> QuarantineView:
    """Everything Sift refused, in its two piles together: moved, and left where it was. While Hidden is
    locked, what it may hold is neither listed nor counted. Admin-only."""
    roots = await library.roots()
    root_ids = [root.id for root in roots]
    if viewer.show_hidden:
        refused, counts = await quarantine.refused_in_roots(
            database, root_ids, limit=REJECTIONS_PAGE
        )
        removed = await service.removed_counts(root_ids)
        left_out = False
    else:
        told = await quarantine.told_in_roots(database, root_ids, viewer, limit=REJECTIONS_PAGE)
        refused, counts, removed = told.rows, told.counts, told.removed
        left_out = told.left_out
    left_alone = [
        RootRejectionsView(
            root_id=root.id,
            root_name=root.name,
            rejections=[
                RejectionView(
                    rel_path=str(row["rel_path"]),
                    reason=str(row["reason"]),
                    detected=row["detected"],
                    size_bytes=int(row["size_bytes"]),
                    first_seen_at=int(row["first_seen_at"]),
                    last_seen_at=int(row["last_seen_at"]),
                )
                for row in refused.get(root.id, [])
            ],
            rejections_total=counts.get(root.id, 0),
            removed_total=removed.get(root.id, 0),
        )
        for root in roots
    ]
    # It may be a network mount.
    moved = await asyncio.to_thread(quarantine.listing, settings)
    return QuarantineView(
        moved=[
            QuarantinedView(
                id=one.id,
                original_name=one.original_name,
                reason=one.reason,
                detected=one.detected,
                origin=one.origin,
                size_bytes=one.size_bytes,
                quarantined_at=one.quarantined_at,
                explained=one.explained,
            )
            for one in moved
        ],
        left_alone=[one for one in left_alone if one.rejections],
        hidden_left_out=left_out,
        keep_days=quarantine.keep_days_from(await preferences.get_app(quarantine.KEEP_DAYS_KEY)),
    )


@router.delete(
    "/quarantine/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def delete_quarantined(
    name: str,
    settings: Annotated[Settings, Depends(wiring.settings)],
    database: Annotated[Database, Depends(wiring.database)],
    recorder: Annotated[Recorder, Depends(wiring.recorder)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Remove one quarantined file for good, and its note; the receipt follows the unlink and has no
    subjects."""
    if not await asyncio.to_thread(quarantine.remove, settings, name):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Sift couldn't find a quarantined file with that name."
        )
    async with database.write() as connection:
        await recorder.record_on(
            connection,
            queue=queues.QUARANTINE_QUEUE,
            user_id=viewer.id,
            title=f"Deleted {name}, which Sift had quarantined",
            detail=(f"{name} was permanently deleted from quarantine and your disk."),
            payload=json.dumps({"name": name}),
        )
        announce(EVERY_ADMIN, About.LIBRARY)


@router.post(
    "/roots/{root_id}/rejections/allow",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def allow_rejection(
    root_id: str,
    rel_path: Annotated[str, Body(embed=True)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    service: Annotated[LibraryService, Depends(_service)],
    database: Annotated[Database, Depends(wiring.database)],
    recorder: Annotated[Recorder, Depends(wiring.recorder)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Forget that this file was refused, so the next scan puts it back in front of the gate."""
    root = await library.get_root(root_id)
    if root is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That library folder isn't in your library anymore."
        )
    reason = await service.bring_back(root_id=root_id, rel_path=rel_path)
    title, detail = _said_of_one(rel_path, root.name, reason)
    subjects = await _folder_of(database, root_id, rel_path)
    async with database.write() as connection:
        await recorder.record_on(
            connection,
            queue=queues.SKIPPED_QUEUE,
            user_id=viewer.id,
            title=title,
            detail=detail,
            payload=json.dumps({"root_id": root_id, "rel_path": rel_path}),
            subjects=subjects,
        )
        announce(EVERY_ADMIN, About.LIBRARY)


async def _folder_of(database: Database, root_id: str, rel_path: str) -> list[Subject]:
    """The folder a skipped file is in, as the thing its receipt names; none where Sift lists no
    such folder."""
    place = (root_id, rel_path.rpartition("/")[0])
    found = (await folder_ids(database, [place])).get(place)
    return [] if found is None else [Subject(kind="folder", id=found, name=place[1] or None)]


def _said_of_one(rel_path: str, root_name: str, reason: str | None) -> tuple[str, str]:
    """The receipt of one skipped file brought back: its title and its detail. The folder is a
    subject and never words, so the act is left out while that folder is in the reader's Hidden."""
    name = PurePosixPath(rel_path.replace("\\", "/")).name or rel_path
    if reason == REMOVED_FROM_SIFT:
        return (
            f"Brought {name} back into Sift",
            f"You removed {name} in {root_name} from Sift and added the file back. The next scan"
            " imports the file again, along with any copies.",
        )
    return (
        f"Asked Sift to look at {name} again",
        f"Sift skipped {name} in {root_name} because the import failed. The next scan tries again.",
    )


#: The most files a receipt for several keeps by their paths.
MOST_BROUGHT_BACK_NAMED = 100


@router.post(
    "/rejections/bring-back",
    response_model=BroughtBack,
    dependencies=[Depends(csrf_protect)],
)
async def bring_back_skipped(
    body: BringBack,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    service: Annotated[LibraryService, Depends(_service)],
    database: Annotated[Database, Depends(wiring.database)],
    recorder: Annotated[Recorder, Depends(wiring.recorder)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> BroughtBack:
    """Bring back a page of skipped files in one write, or every file removed from Sift."""
    reason: str | None = REMOVED_FROM_SIFT
    if body.every_removed:
        brought, files = await service.bring_back_every_removed(name=MOST_BROUGHT_BACK_NAMED)
    else:
        asked = [(one.root_id, one.rel_path) for one in body.files]
        reasons = await service.bring_back_many(asked)
        files = [one for one, why in zip(asked, reasons, strict=True) if why is not None]
        reason = next((why for why in reasons if why is not None), None)
        brought = len(files)
    if brought:
        title, detail, payload = await _brought_back(library, viewer, brought, files, reason)
        one = payload.get("rel_path")
        subjects = await _folder_of(database, str(payload["root_id"]), str(one)) if one else []
        async with database.write() as connection:
            await recorder.record_on(
                connection,
                queue=queues.SKIPPED_QUEUE,
                user_id=viewer.id,
                title=title,
                detail=detail,
                payload=json.dumps({**payload, "every_removed": body.every_removed}),
                subjects=subjects,
            )
            announce(EVERY_ADMIN, About.LIBRARY)
    return BroughtBack(brought_back=brought)


async def _brought_back(
    library: LibraryStore,
    viewer: Viewer,
    brought: int,
    files: Sequence[tuple[str, str]],
    reason: str | None,
) -> tuple[str, str, dict[str, object]]:
    """The receipt of a press on Skipped: one file by its name, or how many with their paths kept
    to list. A library folder in Hidden has none of its files named."""
    names = {root.id: root.name for root in await library.roots()}
    hidden = await library.hidden_roots(viewer.id)
    named = [one for one in files if one[0] in names and one[0] not in hidden]
    if brought == 1 and named:
        root_id, rel_path = named[0]
        title, detail = _said_of_one(rel_path, names[root_id], reason)
        return title, detail, {"brought_back": 1, "root_id": root_id, "rel_path": rel_path}
    title = "Brought skipped files back into Sift"
    detail = (
        f"{brought:,} skipped {'file was' if brought == 1 else 'files were'} brought back. The "
        f"next scan looks at {'the file' if brought == 1 else 'the files'} again. Nothing was moved or "
        "deleted."
    )
    listed = named[:MOST_BROUGHT_BACK_NAMED]
    return (
        title,
        detail,
        {
            "brought_back": brought,
            "files": [rel_path for _root, rel_path in listed],
            # Each file's library folder beside it, so a read can tell which are in Hidden.
            "roots": [root_id for root_id, _path in listed],
            "unlisted": len(files) - len(named),
        },
    )


@router.get("/folders")
async def list_folders(
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    root: str | None = None,
    parent: str | None = None,
    writable: bool = False,
    wait: Annotated[bool, Query()] = True,
) -> FoldersView:
    """The folder tree, flat, and only what this viewer may see; a hidden folder is absent, not a
    403.
    `parent` and `root` narrow one read together. `writable` asks the disk, for a chooser of
    where files land; without `wait` no share is asked, and its folders say null."""
    folders = await access.visible_folders(viewer, root_id=root, parent_id=parent)
    marks = await access.visible_marks(viewer, ObjectType.FOLDER, [folder.id for folder in folders])
    refused = await marked_folders(database) if viewer.is_admin else {}
    may_write = (
        await _writable_roots(library, {folder.root_id for folder in folders}, wait=wait)
        if writable
        else {}
    )
    return FoldersView(
        folders=[
            _folder_view(
                folder,
                viewer,
                marks.get(folder.id),
                refused.get(folder.id, (False, False)),
                may_write.get(folder.root_id, False) if writable else None,
            )
            for folder in folders
        ]
    )


# Before `/folders/{folder_id}`: FastAPI matches in declaration order.
@router.get("/folders/facts")
async def folder_facts(
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    parent: Annotated[str | None, Query()] = None,
    newest: Annotated[bool, Query()] = False,
) -> FoldersFacts:
    """What the folders directly inside one hold, so a screen can order them. Admin-only.
    `newest` asks when each one's newest file was imported, which an order by time alone needs."""
    folders = await access.visible_folders(viewer, parent_id=parent, top_level=parent is None)
    facts = await access.folder_facts(viewer, folders, newest=newest) or []
    return FoldersFacts(
        folders=[
            FolderFacts(
                id=one.folder_id,
                file_count=one.files,
                size_bytes=one.bytes,
                newest_at=one.newest_at,
            )
            for one in facts
        ]
    )


@router.get("/folders/{folder_id}")
async def get_folder(
    folder_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> FolderDetail:
    """One folder, and how many files you may see in it. Also serves the deep link."""
    folder = await access.get_folder(viewer, folder_id)
    if folder is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That folder isn't in your library anymore.")
    return FolderDetail(
        id=folder.id,
        root_id=folder.root_id,
        parent_id=folder.parent_id,
        name=folder.name,
        file_count=await access.folder_file_count(viewer, folder),
    )


@router.get("/folders/{folder_id}/properties")
async def folder_properties(
    folder_id: str,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    copies: Annotated[bool, Query()] = False,
) -> FolderProperties:
    """What a folder is: where it sits, how big it is, what is in it, when it was made. Admin-only.

    `copies` counts the copies on disk too, which reads every one of them."""
    folder = await access.get_folder(viewer, folder_id)
    if folder is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That folder isn't in your library anymore.")

    root = await library.get_root(folder.root_id)
    if root is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That folder isn't in your library anymore.")

    try:
        directory, created_at = await _on_the_disk(Path(root.abs_path), folder.rel_path)
    except (LibraryError, OSError, ValueError, PathEscape):
        # A 500 would confirm the id belongs to something.
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That folder isn't in your library anymore."
        ) from None

    contents = await access.folder_contents(viewer, folder, copies=copies)
    counted = contents or FolderContents(files=0, bytes=0, folders=0)

    return FolderProperties(
        # From outside, where it sits within the library and never on this computer.
        location=str(directory)
        if not answering_outside()
        else folder.rel_path or folder_by_name(folder.name),
        size_bytes=counted.bytes,
        file_count=counted.files,
        folder_count=counted.folders,
        created_at=created_at,
        copies_on_disk=counted.copies_on_disk,
    )


async def _on_the_disk(base: Path, rel_path: str) -> tuple[Path, float | None]:
    """Where a folder is and when it was made, or only where the library has it while its drive does
    not answer."""
    try:
        directory = await lanes.ask(base / "any", partial(_folder_directory, base, rel_path))
        return directory, await lanes.ask(directory, partial(_created_at, directory))
    except lanes.StoppedAnswering:
        return base / rel_path, None


def _folder_directory(base: Path, rel_path: str) -> Path:
    """Where a folder really is, confined to its library as a write is. Blocking: use a thread."""
    return confine(base, base / rel_path) if rel_path else confine(base, base)


def _created_at(directory: Path) -> float | None:
    """When the directory was made, or None: `st_birthtime`, else `st_ctime` (Windows' creation)."""
    try:
        stat = stat_whole(directory)
    except OSError:
        return None
    born = getattr(stat, "st_birthtime", None)
    return float(born) if born is not None else float(stat.st_ctime)


# Creating, renaming and moving a folder all write into a library through the one door.


def _written(folder: FolderRow) -> FolderView:
    """A folder as a write into its library hands it back."""
    return FolderView(
        id=folder.id,
        root_id=folder.root_id,
        parent_id=folder.parent_id,
        name=folder.name,
        rel_path=folder.rel_path,
    )


@router.post("/folders", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
async def make_folder(
    body: NewFolder,
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FolderView:
    """Create a folder inside a library; refusals are 400s with their sentence."""
    try:
        folder = await service.create_folder(parent_id=body.parent_id, name=body.name)
    except LibraryWriteRefused as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal
    return _written(folder)


@router.post("/folders/placed", dependencies=[Depends(csrf_protect)])
async def place_folder(
    body: NewFolder,
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FolderView:
    """The folder with this name inside another, recorded if on the disk and created if not."""
    try:
        folder = await service.place_folder(parent_id=body.parent_id, name=body.name)
    except LibraryWriteRefused as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal
    return _written(folder)


@router.patch("/folders/{folder_id}", dependencies=[Depends(csrf_protect)])
async def change_folder(
    folder_id: str,
    body: FolderChange,
    service: Annotated[LibraryService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FolderView:
    """Rename a folder or move it, on the disk and in the tree together; it keeps its id."""
    try:
        folder = await service.move_folder(
            folder_id=folder_id,
            parent_id=body.parent_id,
            name=body.name,
            actor=Actor.user(viewer.id),
        )
    except LibraryWriteRefused as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal
    return _written(folder)


@router.post("/roots/{root_id}/moved", dependencies=[Depends(csrf_protect)])
async def root_moved(
    root_id: str,
    body: RootMoved,
    request: Request,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    service: Annotated[LibraryService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RootView:
    """Tell Sift where a library folder is now, after it was moved or renamed outside Sift."""
    try:
        # Through the service, which tells every admin's library list.
        root = await service.repoint_root(root_id, Path(body.abs_path))
    except LibraryError as refusal:
        raise _refused(refusal) from refusal
    if root is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That library folder isn't in your library anymore."
        )
    await _rewatch(request)
    # A library that has been away has almost certainly changed.
    await queue_scan(queue, {"root_id": root.id}, requested_by=viewer.id)
    return _root_view(root, hidden=root_id in await library.hidden_roots(viewer.id))
