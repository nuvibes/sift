# SPDX-License-Identifier: AGPL-3.0-or-later
"""The delete endpoints; visibility is settled first, so a refusal never confirms a file exists."""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import Field

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.job_lines import lines_for
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import TERMINAL_STATES as ENDED
from sift.kernel.jobs import JobQueue, WorkerPool
from sift.kernel.log import get_logger
from sift.kernel.reach import (
    MOST_LEFT_NAMED,
    BulkWriteDone,
    ConcealedByVault,
    FileLeft,
    files_left,
    vault_locked,
)
from sift.kernel.seams import ForgetGoneSeam
from sift.kernel.selections import SELECTIONS, FilesAsked, Selections
from sift.kernel.wire import Wire
from sift.kernel.wiring import part_of, part_or_none
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.delete.folder_task import start as start_folder_task
from sift.slices.delete.refusals import (
    INSIDE_AN_ARCHIVE,
    INSIDE_AN_ARCHIVE_MANY,
    DeleteRefused,
    Moved,
    NotAllowed,
    NotFound,
    why_kept,
)
from sift.slices.delete.service import DELETER, Deleter, Mode, Removal, WhyKept
from sift.slices.delete.task import DELETE_FILES, MOST_WHILE_WAITING, held_of, record
from sift.slices.delete.task import start as start_task
from sift.slices.delete.unlinking import held_by_sift, held_open
from sift.slices.delete.whole_selection import reach_of_all
from sift.slices.delete.whole_selection import start as start_whole

log = get_logger(__name__)

router = APIRouter(tags=["delete"])

#: Each bulk slice keeps its own copy of the number.
MAX_BULK_ASSETS = 500


def _deleter(request: Request) -> Deleter:
    return part_of(request, DELETER)


def _selections(request: Request) -> Selections:
    return part_of(request, SELECTIONS)


def _refusal(error: DeleteRefused) -> HTTPException:
    """Turn a refusal into its status: 423 for the vault, 404, 403 or 409, with its own sentence."""
    if isinstance(error, ConcealedByVault):
        return vault_locked()
    if isinstance(error, NotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, NotAllowed):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(
    asset_id: str,
    deleter: Annotated[Deleter, Depends(_deleter)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    _csrf: Annotated[None, Depends(csrf_protect)],
    mode: Mode = "sift",
    location_id: str | None = None,
) -> None:
    """Forget a file, or, on a folder Sift may write to, delete it from disk. Admin-only."""
    started_at = queue.now()
    # Asked before it goes: nothing says afterwards whether it was in Hidden.
    named = (asset_id,) if await deleter.named_on_a_row(asset_id, actor=viewer) else ()
    whole = mode == "disk" and location_id is None
    extra_of = await deleter.extra_copies_of([asset_id]) if whole else {}

    async def write_down(done: Removal) -> None:
        held = await held_of(deleter, done)
        await record(
            queue, done, mode=mode, actor=viewer, total=1, started_at=started_at, held=held
        )

    try:
        await deleter.remove(asset_id, mode=mode, actor=viewer, location_id=location_id)
    except DeleteRefused as refused:
        # A file this admin can see and could not remove is a run that failed; an unseen one or
        # a refused person is nothing on Activity.
        if viewer.is_admin and not isinstance(refused, (NotFound, NotAllowed)):
            moved = isinstance(refused, Moved)
            kept = Removal(0, 1, str(refused), str(refused), False, moved=int(moved), stayed=named)
            kept.kept[asset_id] = "moved" if moved else "other"
            await write_down(kept)
        raise _refusal(refused) from refused
    except OSError as error:
        # The disk refused: a file another program holds, or one Sift could not remove. The run
        # failed, and the person is told in words rather than answered with a fault.
        held = held_open(error)
        said, _ = why_kept([error])
        kept = Removal(0, 1, said, said, False, in_use=int(held), stayed=named)
        kept = replace(kept, in_use_by_sift=held_by_sift([error]))
        kept.kept[asset_id] = "in_use" if held else "other"
        await write_down(kept)
        raise HTTPException(status.HTTP_409_CONFLICT, said) from error
    extra = sum(extra_of.values())
    went = Removal(1, 0, None, None, False, went=named, ended=(asset_id,))
    await write_down(replace(went, extra=extra, extra_of=extra_of))


#: The most files one press deletes, as one delete: a whole selection, within the size of a request.
MOST_IN_ONE_PRESS = 20_000


class DeleteMany(FilesAsked):
    """Several files, in one request, with one mode for all of them."""

    asset_ids: list[str] = Field(default=[], max_length=MOST_IN_ONE_PRESS)
    mode: Mode = "sift"


class FileKept(FileLeft):
    """One file a delete kept, and which of the counts beside it the file is in."""

    why: WhyKept


class DeleteDone(BulkWriteDone):
    """What a delete over a selection did, or the task it was handed to."""

    #: Of `skipped`, the files not where Sift last saw them: moved or gone, kept for the next scan.
    moved: int = 0
    #: Of `skipped`, the files a program had open.
    in_use: int = 0
    #: Whether that program is Sift itself, or a tool it started, as far as is known.
    in_use_by_sift: bool = False
    #: Why the rest of `skipped` stayed: the first such reason, for one file and for more than one.
    other_reason: str | None = None
    other_reason_many: str | None = None
    #: Copies deleted from the disk beyond the first of each file of `changed`.
    extra_copies: int = 0
    #: The files of `skipped` this admin may be shown, by name.
    left: list[FileKept] = Field(default_factory=list)
    #: The task carrying out a large selection, with nothing done yet; None when done here.
    job_id: str | None = None


@router.post("/assets/delete", dependencies=[Depends(csrf_protect)])
async def delete_several(
    body: DeleteMany,
    deleter: Annotated[Deleter, Depends(_deleter)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    selections: Annotated[Selections, Depends(_selections)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> DeleteDone:
    """Delete a selection; refusals are counted, not fatal. A large one, and one Sift keeps, is
    handed to a task and followed with `/assets/delete/progress`. Admin-only."""
    if body.selection is not None:
        job_id = await start_whole(queue, selections, body.selection, mode=body.mode, actor=viewer)
        return DeleteDone(job_id=job_id)
    wanted = list(dict.fromkeys(body.asset_ids))
    if len(wanted) > MOST_WHILE_WAITING:
        held = await deleter.held_among(wanted)
        job_id = await start_task(queue, wanted, mode=body.mode, actor=viewer, held=held)
        log.info("delete.handed_to_task", files=len(wanted), mode=body.mode)
        return DeleteDone(job_id=job_id)
    # Checked at the door: a guest's `NotAllowed` would otherwise be counted into a 200.
    started_at = queue.now()
    done = await deleter.remove_many(wanted, mode=body.mode, actor=viewer)
    await record(
        queue,
        done,
        mode=body.mode,
        actor=viewer,
        total=len(wanted),
        started_at=started_at,
        held=await held_of(deleter, done),
    )
    removed, skipped, reason, locked = done.removed, done.skipped, done.reason, done.vault_locked
    log.info("delete.many", removed=removed, skipped=skipped, locked=locked, mode=body.mode)
    left = await files_left(access, database, viewer, [one for one in wanted if one in done.why])
    other, other_many = done.other or (None, None)
    return DeleteDone(
        changed=removed,
        skipped=skipped,
        reason=reason,
        reason_many=done.reason_many,
        vault_locked=locked,
        moved=done.moved,
        in_use=done.in_use,
        in_use_by_sift=done.in_use_by_sift,
        other_reason=other,
        other_reason_many=other_many,
        extra_copies=done.extra,
        left=[
            FileKept(asset_id=one.asset_id, name=one.name, why=done.why[one.asset_id])
            for one in left
        ],
    )


class DeleteFollowed(Wire):
    """A delete handed to a task, and the files of it the screen still shows."""

    job_id: str
    asset_ids: list[str] = Field(default_factory=list, max_length=MOST_IN_ONE_PRESS)


def _pool(request: Request) -> WorkerPool | None:
    return part_or_none(request, wiring.POOL)


class DeleteProgress(Wire):
    """How far a delete handed to a task has got, and which of the files asked about are gone."""

    #: The task's state, "paused" while a pause holds it; "done" for one the queue no longer lists.
    state: str
    progress: float
    #: What it did, once it has ended: what went, and why anything stayed.
    note: str | None = None
    #: Of the files asked about, those no longer in Sift.
    gone: list[str]
    #: Once it has ended: the rest of them, by name, where this admin may be shown the file.
    left: list[FileLeft] = Field(default_factory=list)


@router.post("/assets/delete/progress", dependencies=[Depends(csrf_protect)])
async def delete_progress(
    body: DeleteFollowed,
    deleter: Annotated[Deleter, Depends(_deleter)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    pool: Annotated[WorkerPool | None, Depends(_pool)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> DeleteProgress:
    """Follow a delete this admin handed to a task. Writes nothing. Admin-only."""
    job = await queue.get(body.job_id)
    if job is not None and (job.type != DELETE_FILES or job.requested_by != viewer.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That isn't a delete you started.")
    gone = await deleter.gone_of(body.asset_ids)
    left: list[FileLeft] = []
    if job is None or job.state in ENDED:
        went = set(gone)
        stayed = [one for one in body.asset_ids if one not in went][:MOST_LEFT_NAMED]
        left = await files_left(access, database, viewer, stayed)
    if job is None:
        return DeleteProgress(state="done", progress=1.0, gone=gone, left=left)
    lines = (await lines_for(database, access, viewer, {job.id: job.payload})).get(job.id)
    note = text_of(lines.note) if lines is not None and lines.note else job.note
    return DeleteProgress(
        state=str(job.state if pool is None else await pool.holding.state_of(job)),
        progress=job.progress,
        note=note or None if job.state in ENDED else None,
        gone=gone,
        left=left,
    )


class DeleteCheck(FilesAsked):
    asset_ids: list[str] = Field(default=[], max_length=MOST_IN_ONE_PRESS)


class DeleteReach(Wire):
    #: Delete from disk refuses a picture inside an archive; only visible files are counted.
    inside_archives: int
    #: The refusal in the server's words, or None.
    why: str | None = None
    #: How many are in a folder Sift may not write in, and what the delete would say of it.
    unwritable: int = 0
    unwritable_why: str | None = None
    #: Copies on the disk beyond the first of each file a delete takes: every one goes with its file.
    extra_copies: int = 0


@router.post("/assets/delete/check", dependencies=[Depends(csrf_protect)])
async def check_delete(
    body: DeleteCheck,
    deleter: Annotated[Deleter, Depends(_deleter)],
    selections: Annotated[Selections, Depends(_selections)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> DeleteReach:
    """Whether the sheet may offer the disk tier for these files. Admin-only; writes nothing."""
    if body.selection is None:
        found = await deleter.reach(body.asset_ids, actor=viewer)
    else:
        found = await reach_of_all(deleter, selections, body.selection, actor=viewer)
    inside = found.inside_archives
    why = None if inside == 0 else INSIDE_AN_ARCHIVE if inside == 1 else INSIDE_AN_ARCHIVE_MANY
    return DeleteReach(
        inside_archives=inside,
        why=why,
        unwritable=found.unwritable,
        unwritable_why=found.refusal or None,
        extra_copies=found.extra_copies,
    )


class FolderDeleted(Wire):
    """What deleting a folder did, or the task it was handed to; `left_behind` when files Sift never
    indexed keep it on disk."""

    #: The files whose copies in the folder went, one also in another folder among them, and how many
    #: copies that was.
    files: int
    copies: int
    directories: int
    left_behind: bool
    #: The task deleting a large folder, with nothing done yet and `files` still to go; None when
    #: done here.
    job_id: str | None = None


@router.delete("/folders/{folder_id}", dependencies=[Depends(csrf_protect)])
async def delete_folder(
    folder_id: str,
    deleter: Annotated[Deleter, Depends(_deleter)],
    forgets: Annotated[ForgetGoneSeam, Depends(wiring.forget_gone)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> FolderDeleted:
    """Delete a folder from the disk: every file Sift indexed under it, then the directories. A
    large one is handed to a task."""
    under = await _subfolders(library, folder_id)
    try:
        files = await deleter.files_in_folder(folder_id, actor=viewer)
        if len(files) > MOST_WHILE_WAITING:
            job_id = await start_folder_task(
                queue, folder_id, files=files, inside=under, deleter=deleter, actor=viewer
            )
            log.info("delete.folder_handed_to_task", files=len(files))
            return FolderDeleted(
                files=len(files),
                copies=sum(len(copies) for copies in files.values()),
                directories=0,
                left_behind=False,
                job_id=job_id,
            )
        cleared = await deleter.remove_folder(folder_id, actor=viewer)
    except DeleteRefused as refused:
        raise _refusal(refused) from refused
    await forgets.forget_gone("folder", folder_id, name=None, by=viewer, also=under)
    return FolderDeleted(
        files=cleared.assets,
        copies=cleared.files,
        directories=cleared.directories,
        left_behind=cleared.left_behind,
    )


async def _subfolders(library: LibraryStore, folder_id: str) -> list[str]:
    folder = await library.get_folder(folder_id)
    rows = (
        [] if folder is None else await library.folders_in_subtree(folder.root_id, folder.rel_path)
    )
    return [row.id for row in rows if row.id != folder_id]
