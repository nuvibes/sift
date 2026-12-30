# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rename, move and undo endpoints.

Every route here changes a file somebody else put there, so every route here is admin-only and the
server is what enforces it. None of them use `require_admin`, and that is deliberate: it
answers before anything has looked at the asset, so a guest naming a file they are not allowed to
see would be told "admins only", which confirms the file is there. The service settles visibility
first and turns an invisible asset into a 404, and only then asks whether this user may organize
it. Somebody who cannot see a file gets the same answer whether or not it exists.

The folder move is the exception and takes `require_admin` directly. A folder id is not
scoped to what a person can see in the way an asset is, and the route's own 404 covers the rest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.history_feed import press_of
from sift.kernel.access.into_sight import IntoSight
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.log import get_logger
from sift.kernel.reach import ConcealedByVault, files_left, vault_locked
from sift.kernel.seams import ReindexSeam
from sift.kernel.selections import SELECTIONS, SelectionAsked, Selections
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.wire import UndoPoint
from sift.kernel.wiring import part_of
from sift.kernel.workbench import Recorder
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.organize.batch import PREVIEW_ROWS, WORDS, BatchRenamer
from sift.slices.organize.held import waiting_for_held
from sift.slices.organize.models import (
    FolderLocationRequest,
    FolderLocationStarted,
    IntoSightView,
    KeptFile,
    MoveManyDone,
    MoveManyRequest,
    MoveNowDone,
    MoveRuleRequest,
    MoveRules,
    MoveRuleView,
    OrganizeCopy,
    OrganizeDone,
    OrganizeOptions,
    RenameBatchDone,
    RenameBatchRequest,
    RenamedFile,
    RenamePreview,
    RenameRequest,
    RenameRow,
    RuleFolders,
)
from sift.slices.organize.moving import LEFT_AFTER_UNDO, MOVER, Mover
from sift.slices.organize.rules import Placed, Rule, RuleRefused, Spot, Timing
from sift.slices.organize.service import (
    ORGANIZER,
    NotAllowed,
    NotFound,
    Organizability,
    Organized,
    Organizer,
    OrganizeRefused,
)
from sift.slices.organize.sight import sight_of_a_move, sight_of_a_rule

log = get_logger(__name__)

router = APIRouter(tags=["organize"])


def _organizer(request: Request) -> Organizer:
    return part_of(request, ORGANIZER)


def _selections(request: Request) -> Selections:
    return part_of(request, SELECTIONS)


def _mover(request: Request) -> Mover:
    return part_of(request, MOVER)


def _refusal(error: OrganizeRefused | StoppedAnswering) -> HTTPException:
    """Turn a refusal from the service into the right status, keeping its own sentence.

    Three genuinely different answers, which a client acts on differently: 404 means there is
    nothing there for you, 403 means you may not, and 409 means the request was reasonable but the
    state of the disk says no: a read-only folder, a name already taken.

    THE VAULT IS ASKED FIRST and answers 423, which is the one place the undifferentiated 404 is
    deliberately relaxed. `kernel.reach.vault_locked` carries the whole argument for why telling
    that one user gives nothing away; the short of it is that the vault conceals from onlookers
    and never claimed to keep a secret from the person who locked it, and answering 404 tells them
    their file has been deleted, which is a lie, and the more alarming one.
    """
    if isinstance(error, StoppedAnswering):
        return HTTPException(status.HTTP_409_CONFLICT, NOT_ANSWERING)
    if isinstance(error, ConcealedByVault):
        return vault_locked()
    if isinstance(error, NotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, NotAllowed):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _done(result: Organized) -> OrganizeDone:
    return OrganizeDone(
        asset_id=result.asset_id,
        location_id=result.location_id,
        filename=result.filename,
        folder_id=result.folder_id,
        move_id=result.move_id or None,
        said=LEFT_AFTER_UNDO if result.left_by_rules else None,
    )


@router.get("/assets/{asset_id}/organize")
async def options(
    asset_id: str,
    request: Request,
    organizer: Annotated[Organizer, Depends(_organizer)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> OrganizeOptions:
    """Whether this file can be renamed or moved, what would undo its last move, and its copies.

    Asked by the asset view before it draws its menu, and by the dialogs that ask which copy of a
    file stored in more than one place they act on. On a folder that was not handed over
    read-write the actions are left off the menu entirely rather than shown and refusing.
    """
    try:
        answer = await organizer.organizability(asset_id, actor=viewer)
    except (OrganizeRefused, StoppedAnswering) as refused:
        raise _refusal(refused) from refused
    copies: list[OrganizeCopy] = []
    if located := await organizer.copies(asset_id, actor=viewer):
        said = await wiring.whereabouts(request, viewer)
        copies = [
            OrganizeCopy(
                location_id=one.id,
                path=said.of(one.root_id, one.rel_path, one.archive_rel_path),
                reason=why,
            )
            for one, why in located
        ]
    if len(located) > 1:
        # A file in several places is organized one copy at a time: on offer when any copy is.
        free = any(why is None for _one, why in located)
        answer = Organizability(free, None if free else located[0][1])
    latest = await organizer.undoable(asset_id) if answer.can_organize else None
    return OrganizeOptions(
        can_organize=answer.can_organize,
        reason=answer.reason,
        undo_move_id=None if latest is None else latest[0],
        undo_kind=None if latest is None else latest[1],
        copies=copies,
    )


# The body on these two is optional at this layer, and that is not laxity: it is what keeps the
# order of the answers right. A required body is validated before the handler runs, so a caller who
# may not touch this asset at all would be told their JSON was malformed: a different answer for a
# well-formed request than for a broken one, from a route they are not allowed to use either way.
# Absent, it reaches the service, which settles who is asking and what they can see before it looks
# at what they sent, and an empty name is then refused in the same sentence as any other bad one.


@router.post("/assets/{asset_id}/rename", dependencies=[Depends(csrf_protect)])
async def rename(
    asset_id: str,
    organizer: Annotated[Organizer, Depends(_organizer)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    body: RenameRequest | None = None,
) -> OrganizeDone:
    """Give a file a different name, in the folder it is already in."""
    try:
        with waiting_for_held():
            organized = await organizer.rename(
                asset_id,
                new_name=body.name if body else "",
                actor=viewer,
                location_id=body.location_id if body else None,
            )
        # The name and the path are both indexed. Known by id, so it is rewritten now.
        await reindexer.touched(asset_id)
        return _done(organized)
    except (OrganizeRefused, StoppedAnswering) as refused:
        raise _refusal(refused) from refused


@dataclass
class _Went:
    """What a Move of several files came to, file by file."""

    moved: list[str] = field(default_factory=list)
    #: The files that go to another disk, which a task moves.
    later: list[str] = field(default_factory=list)
    stayed: list[str] = field(default_factory=list)
    #: The last of `moved`, whose line in History is all of theirs.
    last: Organized | None = None
    reason: str | None = None
    #: The same of several files.
    reason_many: str | None = None
    locked: bool = False


async def _move_each(organizer: Organizer, body: MoveManyRequest, *, by: Viewer) -> _Went:
    """Each file moved now, or left for the task, or counted with the first reason it stayed."""
    went = _Went()
    for asset_id in dict.fromkeys(body.asset_ids):
        try:
            if await organizer.across_disks(
                asset_id, folder_id=body.folder_id, actor=by, location_id=body.location_id
            ):
                went.later.append(asset_id)
                continue
            organized = await organizer.move(
                asset_id, folder_id=body.folder_id, actor=by, location_id=body.location_id
            )
            went.moved.append(organized.asset_id)
            went.last = organized
        except OrganizeRefused as refused:
            went.stayed.append(asset_id)
            if isinstance(refused, ConcealedByVault) and not went.locked:
                went.locked = True
                went.reason, went.reason_many = str(refused), refused.counted
            elif went.reason is None:
                went.reason, went.reason_many = str(refused), refused.counted
        except StoppedAnswering:
            went.stayed.append(asset_id)
            went.reason = went.reason or NOT_ANSWERING
    return went


async def _undo_of(went: _Went, database: Database, viewer: Viewer) -> tuple[UndoPoint | None, int]:
    """How what moved now is taken back, and how many files that is: one file's own Undo, or the
    Undo of the line in History, which holds every file moved to that folder within the minute."""
    if went.last is None:
        return None, 0
    if len(went.moved) == 1:
        return UndoPoint(kind="move", id=went.last.move_id), 1
    acts = await press_of(database, viewer, went.last.act_id)
    return (UndoPoint(kind="press", id=went.last.act_id), len(acts)) if acts else (None, 0)


async def _move_whole(
    mover: Mover, selections: Selections, selection: SelectionAsked, folder_id: str, *, by: Viewer
) -> str:
    """A whole selection handed to the task; the task's id."""
    try:
        return await mover.queue_whole(selections, selection, folder_id, by=by)
    except OrganizeRefused as refused:
        raise _refusal(refused) from refused


@router.post("/assets/move", dependencies=[Depends(csrf_protect)])
async def move_many(
    body: MoveManyRequest,
    organizer: Annotated[Organizer, Depends(_organizer)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    mover: Annotated[Mover, Depends(_mover)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    selections: Annotated[Selections, Depends(_selections)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MoveManyDone:
    """Move a selection into one folder, in ONE request.

    Admin at the door, like every route that changes a file somebody else put there. The
    per-file refusals below are counted rather than raised, so without the door a guest would be
    answered 200 with every file skipped: a success that did nothing, and the one answer the
    authorization matrix cannot tell from having been let in.

    Every file is moved through the same service call, one at a time: the disk first and the
    index after, with the folder's write access checked on each. A refusal does not stop the run:
    one file that cannot be moved should not leave the other hundred where they were, and the
    counts say what happened. A file that goes to another disk is copied and checked, which a
    share can take minutes over: those go to one task, and the answer says how many and which
    task, so the dialog does not wait. The service still takes a `location_id` naming which COPY to move,
    for a screen that shows copies; this route does not.

    A whole selection goes to that one task, whichever disk its files are on.
    """
    if body.selection is not None:
        whole = await _move_whole(mover, selections, body.selection, body.folder_id, by=viewer)
        return MoveManyDone(job_id=whole)
    with waiting_for_held():
        went = await _move_each(organizer, body, by=viewer)
    moved, later, stayed = went.moved, went.later, went.stayed
    if moved:
        # The path is indexed as well as the name, so moving a file changes what finds it. Once
        # for the whole selection rather than once per file.
        await reindexer.touched_many(moved)
    job_id = None
    if later:
        job_id = await mover.queue_move(
            later, folder_id=body.folder_id, by=viewer.id, location_id=body.location_id
        )
    undo, undo_files = await _undo_of(went, database, viewer)
    log.info(
        "organize.moved_many",
        moved=len(moved),
        queued=len(later),
        skipped=len(stayed),
        locked=went.locked,
    )
    return MoveManyDone(
        changed=len(moved),
        skipped=len(stayed),
        reason=went.reason,
        reason_many=went.reason_many,
        vault_locked=went.locked,
        queued=len(later),
        job_id=job_id,
        undo=undo,
        undo_files=undo_files,
        left=await files_left(access, database, viewer, stayed),
    )


def _into_sight(answer: IntoSight) -> IntoSightView:
    return IntoSightView(yours=answer.yours, someones=answer.someones, guests=list(answer.guests))


@router.post("/assets/move/into-sight", dependencies=[Depends(csrf_protect)])
async def move_into_sight(
    body: MoveManyRequest,
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    selections: Annotated[Selections, Depends(_selections)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> IntoSightView:
    """Whom this Move would bring files into sight for, asked before it is confirmed. Writes
    nothing; a POST because it takes what the Move takes."""
    answer = await sight_of_a_move(
        database,
        access,
        library,
        selections,
        viewer,
        files=body.asset_ids,
        selection=body.selection,
        folder_id=body.folder_id,
        copy=body.location_id,
    )
    return _into_sight(answer)


def _renamer(
    organizer: Annotated[Organizer, Depends(_organizer)],
    database: Annotated[Database, Depends(wiring.database)],
    recorder: Annotated[Recorder, Depends(wiring.recorder)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> BatchRenamer:
    return BatchRenamer(organizer, database, recorder, touched=reindexer.touched_many, queue=queue)


@router.post("/organize/rename/preview", dependencies=[Depends(csrf_protect)])
async def preview_batch(
    body: RenameBatchRequest,
    renamer: Annotated[BatchRenamer, Depends(_renamer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RenamePreview:
    """Every file's new name under a template, with the clashes marked. Writes nothing.

    Admin at the door, like the bulk move and for the same reason: the per-file refusals are
    answered in the rows, so without the door a guest would be answered 200 about files it may
    not touch. A POST because the batch is a list of up to a thousand ids.
    """
    try:
        planned = await renamer.plan(
            body.asset_ids,
            body.template,
            on_clash=body.on_clash,
            actor=viewer,
            location_id=body.location_id,
        )
    except StoppedAnswering as stopped:
        raise _refusal(stopped) from stopped
    return RenamePreview(
        rows=[
            RenameRow(
                asset_id=row.asset_id,
                before=row.before,
                after=row.after,
                state=row.state,
                reason=row.reason,
            )
            for row in planned.rows[:PREVIEW_ROWS]
        ],
        total=len(planned.rows),
        renaming=planned.moving,
        numbered=planned.count("numbered"),
        same=planned.count("same"),
        clashes=planned.count("numbered", "taken", "twice"),
        refused=planned.count("refused"),
        as_task=planned.as_task,
        words=WORDS,
    )


@router.post("/organize/rename", dependencies=[Depends(csrf_protect)])
async def rename_batch(
    body: RenameBatchRequest,
    renamer: Annotated[BatchRenamer, Depends(_renamer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RenameBatchDone:
    """Rename every file of the batch, planned again from the disk as it is now.

    One receipt for the whole batch, whose Undo puts every file back. A large batch, or one on a
    folder served from another machine, is handed to a task and the answer names it instead.
    """
    try:
        applied = await renamer.apply(
            body.asset_ids,
            body.template,
            on_clash=body.on_clash,
            actor=viewer,
            location_id=body.location_id,
        )
    except StoppedAnswering as stopped:
        raise _refusal(stopped) from stopped
    return RenameBatchDone(
        renamed=applied.renamed,
        skipped=applied.skipped,
        receipt_id=applied.receipt_id,
        job_id=applied.job_id,
        reason=applied.reason,
        first=RenamedFile(asset_id=applied.first[0], name=applied.first[1])
        if applied.first
        else None,
        kept=[
            KeptFile(asset_id=one.asset_id, name=one.name, reason=one.reason)
            for one in applied.kept
        ],
        kept_because=applied.kept_because,
    )


@router.post("/moves/{move_id}/undo", dependencies=[Depends(csrf_protect)])
async def undo(
    move_id: str,
    organizer: Annotated[Organizer, Depends(_organizer)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> OrganizeDone:
    """Put a file back at the name and folder it had before its last rename or move."""
    try:
        with waiting_for_held():
            organized = await organizer.undo(move_id, actor=viewer)
        # Undo puts the file back at its old name, which is another change to indexed text.
        await reindexer.touched(organized.asset_id)
        return _done(organized)
    except (OrganizeRefused, StoppedAnswering) as refused:
        raise _refusal(refused) from refused


# --- where a folder's files go once Sift has finished with them --------------------------------
#
# Admin at the door: a rule names two folders on the server's disks, and a guest learns no path.


async def _view(
    request: Request, viewer: Viewer, mover: Mover, rule: Rule, every: list[Placed]
) -> MoveRuleView:
    source = await mover.rules.spot(rule.folder_id)
    target = await mover.rules.spot(rule.target_folder_id)
    sight = IntoSight()
    if source is not None and target is not None:
        sight = await sight_of_a_rule(
            wiring.database(request),
            wiring.library(request),
            viewer,
            source=source,
            target=target,
            rules=every,
        )
    places = [(one.root_id, one.rel_path) for one in (source, target) if one is not None]
    said = await wiring.whereabouts(request, viewer, places=places)

    def shown(spot: Spot | None) -> str:
        return "" if spot is None else said.of(spot.root_id, spot.rel_path, None)

    return MoveRuleView(
        id=rule.id,
        folder_id=rule.folder_id,
        path=shown(source),
        target_folder_id=rule.target_folder_id,
        target_path=shown(target),
        timing=rule.timing.value,
        said=rule.said,
        waiting=rule.wait_until > 0,
        checked=rule.checked,
        into_sight=_into_sight(sight),
    )


@router.get("/organize/rules")
async def rules(
    request: Request,
    mover: Annotated[Mover, Depends(_mover)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MoveRules:
    """Every folder's rule for where its finished files go."""
    every = await mover.rules.every_placed()
    return MoveRules(
        rules=[await _view(request, viewer, mover, rule, every) for rule in await mover.rules.all()]
    )


@router.post("/organize/rules/into-sight", dependencies=[Depends(csrf_protect)])
async def rule_into_sight(
    body: RuleFolders,
    mover: Annotated[Mover, Depends(_mover)],
    database: Annotated[Database, Depends(wiring.database)],
    library: Annotated[LibraryStore, Depends(wiring.library)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> IntoSightView:
    """Whom a rule between these two folders would bring files into sight for, asked before it is
    saved. Writes nothing; a POST because it names folders on the disk."""
    try:
        source = await mover.rules.spot_at(body.folder_path)
        target = await mover.rules.spot_at(body.target_path)
    except RuleRefused as refused:
        raise HTTPException(status.HTTP_409_CONFLICT, str(refused)) from refused
    if source is None:
        return IntoSightView()  # nothing outside the library is held
    answer = await sight_of_a_rule(
        database,
        library,
        viewer,
        source=source,
        target=target,
        rules=await mover.rules.every_placed(),
    )
    return _into_sight(answer)


@router.put("/organize/rules", dependencies=[Depends(csrf_protect)])
async def put_rule(
    body: MoveRuleRequest,
    request: Request,
    mover: Annotated[Mover, Depends(_mover)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MoveRuleView:
    """Give a folder its rule, or change the one it has."""
    try:
        source = await mover.rules.folder_at(body.folder_path)
    except RuleRefused as refused:
        raise HTTPException(status.HTTP_409_CONFLICT, str(refused)) from refused
    try:
        target = await mover.rules.folder_at(body.target_path)
    except RuleRefused as refused:
        # Named, so the sheet can offer to add the folder to the library and save again.
        raise HTTPException(
            status.HTTP_409_CONFLICT, str(refused), headers={"Sift-Field": "target_path"}
        ) from refused
    try:
        rule = await mover.rules.put(
            source, target, Timing(body.timing), now=mover.now(), checked=body.checked
        )
    except RuleRefused as refused:
        raise HTTPException(status.HTTP_409_CONFLICT, str(refused)) from refused
    log.info("organize.rule_set", rule_id=rule.id, timing=rule.timing.value)
    return await _view(request, viewer, mover, rule, await mover.rules.every_placed())


@router.delete(
    "/organize/rules/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def remove_rule(
    rule_id: str,
    mover: Annotated[Mover, Depends(_mover)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Take a folder's rule away; files already moved stay where they are."""
    if not await mover.rules.remove(rule_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That rule no longer exists.")
    log.info("organize.rule_removed", rule_id=rule_id, by=viewer.id)


@router.post("/organize/rules/move", dependencies=[Depends(csrf_protect)])
async def move_now(
    mover: Annotated[Mover, Depends(_mover)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    rule_id: str | None = None,
) -> MoveNowDone:
    """Move finished files now: one rule's, or every rule's without `rule_id`."""
    queued = await mover.press(rule_id, by=viewer.id)
    if rule_id is not None and not queued:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That rule no longer exists.")
    return MoveNowDone(queued=len(queued))


@router.post("/organize/folders/{folder_id}/change-location", dependencies=[Depends(csrf_protect)])
async def change_folder_location(
    folder_id: str,
    body: FolderLocationRequest,
    mover: Annotated[Mover, Depends(_mover)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FolderLocationStarted:
    """Make a folder inside a library folder a library folder of its own at another place, its
    files moved there by a task; refused in one sentence where it can't go."""
    if mover.changer is None:  # pragma: no cover - built with the mover at boot
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift can't find that folder.")
    try:
        job_id = await mover.changer.start(folder_id, body.target, by=viewer.id)
    except (OrganizeRefused, StoppedAnswering) as refused:
        raise _refusal(refused) from refused
    log.info("organize.folder_change_queued", folder_id=folder_id, job_id=job_id)
    return FolderLocationStarted(job_id=job_id)
