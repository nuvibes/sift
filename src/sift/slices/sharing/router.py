# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sharing endpoints, every one an admin route, reads included."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status

from sift.kernel import wiring
from sift.kernel.access import Effect, ObjectType, Repository, Viewer, group_things
from sift.kernel.access.granted import MOST_PER_PAGE, granted_things, granted_to
from sift.kernel.access.held_follows import Carried, carried
from sift.kernel.access.visibility_withdrawing import Left, left_to_a_task
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.selections import Actions, SelectionAsked, actions_of
from sift.kernel.wiring import part_of
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.sharing.groups import (
    CannotBeGranted,
    GroupDetail,
    GroupNameTaken,
    NoSuchGroup,
    NotAGuest,
)
from sift.slices.sharing.models import (
    CarriedResponse,
    GrantedKind,
    GrantedReport,
    GrantedThingResponse,
    GrantedThings,
    GrantResponse,
    GrantsNow,
    GrantSourceResponse,
    GrantWrite,
    GroupDetailResponse,
    GroupGone,
    GroupGrantResponse,
    GroupGrantWrite,
    GroupMemberResponse,
    GroupMembersNow,
    GroupMembersWrite,
    GroupName,
    GroupResponse,
    GroupSelectionWrite,
    GroupThingResponse,
    GroupThingsResponse,
    GroupWrite,
    SelectionGrantStarted,
    SelectionGrantWrite,
    ShareableUserResponse,
    SharePanel,
    SharePanelNow,
    ThingsAsked,
    VaultSourceResponse,
)
from sift.slices.sharing.service import (
    SERVICE,
    GrantView,
    InertGrant,
    NoSuchObject,
    NoSuchSubject,
    SharingService,
    SubjectNotAGuest,
)
from sift.slices.sharing.taking_task import A_GROUP, Pressed, a_guest, hand_over
from sift.slices.sharing.whole_selection import SHARE

router = APIRouter(tags=["sharing"])


def _service(request: Request) -> SharingService:
    return part_of(request, SERVICE)


def _grants(views: list[GrantView]) -> list[GrantResponse]:
    return [
        GrantResponse(
            subject_user_id=view.subject_user_id,
            username=view.username,
            effect=view.effect,
            created_at=view.created_at,
            direct=view.direct,
            through=[GroupName(group_id=one, name=name) for one, name in view.through],
        )
        for view in views
    ]


@router.get("/sharing/users")
async def shareable_users(
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> list[ShareableUserResponse]:
    """Everybody a grant could name, for the picker beside the share control."""
    return [
        ShareableUserResponse(
            id=user.id, username=user.username, role=user.role, disabled=user.disabled
        )
        for user in await service.users()
    ]


@router.get("/sharing")
async def grants_on_object(
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    object_type: Annotated[ObjectType, Query()],
    object_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[GrantResponse]:
    """Who this thing is shared with, and who it is restricted from; empty means private."""
    try:
        return _grants(await service.grants_on(object_type, object_id))
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get("/sharing/sources")
async def grant_sources(
    admin: Annotated[Viewer, Depends(require_admin)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    object_type: Annotated[ObjectType, Query()],
    object_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[GrantSourceResponse]:
    """Every grant that reaches this thing, and where each one was made."""
    del admin
    sources = await access.grant_sources(object_type, object_id)
    kept = await _carried(database, object_type, object_id, "restricted")

    # Which of them decided the answer, asked of the resolver rather than a second copy of it.
    standing: dict[str, Effect] = {}
    for subject_user_id in {source.subject_user_id for source in sources}:
        # `load_viewer` has no answer for a guest whose sign-in is off, and what is set still stands.
        subject = await access.grantee(subject_user_id)
        reaching = [one.effect for one in sources if one.subject_user_id == subject_user_id]
        reaches = subject is not None and await _reaches(
            access, subject, object_type, object_id, reaching
        )
        standing[subject_user_id] = Effect.SHARE if reaches else Effect.RESTRICT

    return [
        GrantSourceResponse(
            subject_user_id=source.subject_user_id,
            username=source.username,
            effect=source.effect,
            source_type=source.source_type,
            source_id=source.source_id,
            source_name=source.source_name,
            here=(here := source.source_type is object_type and source.source_id == object_id),
            decides=source.effect is standing[source.subject_user_id],
            carried=kept.get(source.subject_user_id)
            if here and source.effect is Effect.RESTRICT
            else None,
        )
        for source in sources
    ]


async def _carried(
    database: Database, object_type: ObjectType, object_id: str | None, held: str
) -> dict[str, CarriedResponse]:
    """By User: the place a file left, where its own restrict or hide is one Sift kept."""
    if object_type is not ObjectType.ITEM or object_id is None:
        return {}
    return {
        one.user_id: _carried_from(one)
        for one in await carried(database, object_id)
        if one.held == held
    }


def _carried_from(one: Carried) -> CarriedResponse:
    kind: Literal["folder", "root"] | None = (
        "folder" if one.kind == "folder" else "root" if one.kind == "root" else None
    )
    return CarriedResponse(kind=kind, id=one.place_id, name=one.name)


_GRANTED_USER = Query(min_length=1, max_length=64)


@router.get("/sharing/granted")
async def granted(
    admin: Annotated[Viewer, Depends(require_admin)],
    database: Annotated[Database, Depends(wiring.database)],
    user: Annotated[str, _GRANTED_USER],
) -> GrantedReport:
    """Everything one User has been granted, counted by kind, and the files they can see."""
    del admin
    found = await granted_to(database, user)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "there's no such user")
    return GrantedReport(
        user_id=found.user_id,
        username=found.username,
        role=found.role.value,
        files=found.files,
        hidden_files=found.hidden_files,
        kinds=[
            GrantedKind(kind=one.kind, shared=one.shared, restricted=one.restricted)
            for one in found.kinds
        ],
    )


@router.get("/sharing/granted/things")
async def granted_page(
    admin: Annotated[Viewer, Depends(require_admin)],
    database: Annotated[Database, Depends(wiring.database)],
    user: Annotated[str, _GRANTED_USER],
    kind: Annotated[ObjectType, Query()],
    effect: Annotated[Effect, Query()],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MOST_PER_PAGE)] = 50,
) -> GrantedThings:
    """One page of the things of one kind shared with, or restricted for, one User. A thing the
    admin asking has in a locked Hidden is listed with no id, name or place."""
    things = await granted_things(database, admin, user, kind, effect, limit=limit, offset=offset)
    return GrantedThings(
        items=[
            GrantedThingResponse(
                id=one.id,
                name=one.name,
                within=one.within,
                place=one.place,
                created_at=one.created_at,
                files=one.files,
                hidden_files=one.hidden_files,
                hidden=one.hidden,
                restricted=one.restricted,
                direct=one.direct,
                through=list(one.through),
            )
            for one in things
        ]
    )


@router.get("/sharing/hidden-by")
async def vault_sources(
    viewer: Annotated[Viewer, Depends(current_viewer)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    object_type: Annotated[ObjectType, Query()],
    object_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[VaultSourceResponse]:
    """What you have hidden that keeps this off your screen; only while Hidden is open."""
    if not viewer.show_hidden:
        return []
    kept = (await _carried(database, object_type, object_id, "hidden")).get(viewer.id)
    return [
        VaultSourceResponse(
            source_type=source.source_type,
            source_id=source.source_id,
            source_name=source.source_name,
            here=source.here,
            carried=kept if source.here else None,
        )
        for source in await access.vault_sources(viewer, object_type, object_id)
    ]


async def _reaches(
    access: Repository,
    subject: Viewer,
    object_type: ObjectType,
    object_id: str | None,
    reaching: list[Effect],
) -> bool:
    """Whether this user can actually see the thing, asked of the resolver. A thing that is not a
    file or a folder is decided by the grants `reaching` it, a Site's networks' among them."""
    if object_type is ObjectType.ITEM and object_id is not None:
        return await access.can_view(subject, object_id)
    if object_type is ObjectType.FOLDER and object_id is not None:
        return await access.can_view_folder(subject, object_id)
    return bool(reaching) and Effect.RESTRICT not in reaching


@router.put("/sharing", dependencies=[Depends(csrf_protect)])
async def share(
    body: GrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> GrantsNow:
    """Share this thing with somebody, or restrict it from them; answers the whole panel. The files
    a large restrict takes are taken by a task."""
    try:
        with left_to_a_task() as left:
            views = await service.share(
                admin, body.object_type, body.object_id, body.subject_user_id, body.effect
            )
    except (NoSuchSubject, NoSuchObject) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except SubjectNotAGuest as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    thing = await service.task_name_of(body.object_type, body.object_id)
    pressed = Pressed(body.effect, False, a_guest(body.subject_user_id), thing)
    return GrantsNow(grants=_grants(views), job_id=await hand_over(queue, admin, left, pressed))


@router.post("/sharing/revoke", dependencies=[Depends(csrf_protect)])
async def revoke(
    body: GrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> GrantsNow:
    """Take one grant back. The files of a large share are taken from the guest by a task."""
    try:
        with left_to_a_task() as left:
            views = await service.revoke(
                admin, body.object_type, body.object_id, body.subject_user_id, body.effect
            )
    except NoSuchObject as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    thing = await service.task_name_of(body.object_type, body.object_id)
    pressed = Pressed(body.effect, True, a_guest(body.subject_user_id), thing)
    return GrantsNow(grants=_grants(views), job_id=await hand_over(queue, admin, left, pressed))


async def _started(
    actions: Actions,
    admin: Viewer,
    selection: SelectionAsked,
    body: SelectionGrantWrite,
    *,
    back: bool,
) -> SelectionGrantStarted:
    """Every file of a selection Sift keeps, handed to a task."""
    asked = {"subject_user_id": body.subject_user_id, "effect": body.effect.value, "back": back}
    return SelectionGrantStarted(job_id=await actions.start(admin, selection, SHARE, asked))


async def _of_many(
    service: SharingService,
    things: list[tuple[ObjectType, str | None]],
    body: SelectionGrantWrite,
    *,
    back: bool,
) -> Pressed:
    """A press on some things as a task's row says it: one is named, several are not."""
    thing = await service.task_name_of(*things[0]) if len(things) == 1 else None
    return Pressed(body.effect, back, a_guest(body.subject_user_id), thing)


@router.put("/sharing/selection", dependencies=[Depends(csrf_protect)])
async def share_selection(
    body: SelectionGrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    actions: Annotated[Actions, Depends(actions_of)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> SelectionGrantStarted:
    """Share a selection with one guest, or restrict it from them; refused whole where one thing
    of it is not there. A whole selection of files is handed to a task, which leaves out a file
    that is not there anymore."""
    things = [(one.object_type, one.object_id) for one in body.things]
    try:
        if body.selection is not None:
            await service.require_guest(body.subject_user_id)
            return await _started(actions, admin, body.selection, body, back=False)
        with left_to_a_task() as left:
            await service.share_many(admin, things, body.subject_user_id, body.effect)
    except (NoSuchSubject, NoSuchObject) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except SubjectNotAGuest as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    pressed = await _of_many(service, things, body, back=False)
    return SelectionGrantStarted(job_id=await hand_over(queue, admin, left, pressed))


@router.post("/sharing/selection/revoke", dependencies=[Depends(csrf_protect)])
async def revoke_selection(
    body: SelectionGrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    actions: Annotated[Actions, Depends(actions_of)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> SelectionGrantStarted:
    """Take one grant back from each thing of a selection, effective on the subject's very next
    request; a whole selection of files is handed to a task."""
    if body.selection is not None:
        return await _started(actions, admin, body.selection, body, back=True)
    things = [(one.object_type, one.object_id) for one in body.things]
    try:
        with left_to_a_task() as left:
            await service.revoke_many(admin, things, body.subject_user_id, body.effect)
    except NoSuchObject as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    pressed = await _of_many(service, things, body, back=True)
    return SelectionGrantStarted(job_id=await hand_over(queue, admin, left, pressed))


_NAME_TAKEN = "You already have a group with that name."
_NO_GROUP = "There's no such group."
_GroupId = Annotated[str, Path(min_length=1, max_length=64)]


def _detail(found: GroupDetail) -> GroupDetailResponse:
    return GroupDetailResponse(
        id=found.group.id,
        name=found.group.name,
        things=found.group.things,
        members=[
            GroupMemberResponse(user_id=one.user_id, username=one.username) for one in found.members
        ],
        losing_guests=found.lost.guests,
        losing_things=found.lost.things,
    )


def _thing(one: group_things.GroupThing) -> GroupThingResponse:
    return GroupThingResponse(
        kind=one.kind,
        id=one.id,
        name=one.name,
        place=one.place,
        effect=one.effect,
        guest=one.guest,
    )


async def _panel(
    service: SharingService, object_type: ObjectType, object_id: str | None
) -> SharePanel:
    return SharePanel(
        grants=_grants(await service.grants_on(object_type, object_id)),
        groups=[
            GroupGrantResponse(
                group_id=one.group_id, name=one.name, effect=one.effect, members=one.members
            )
            for one in await service.groups.on(object_type, object_id)
        ],
    )


@router.get("/sharing/groups")
async def guest_groups(
    admin: Annotated[Viewer, Depends(require_admin)],
    database: Annotated[Database, Depends(wiring.database)],
    service: Annotated[SharingService, Depends(_service)],
) -> list[GroupResponse]:
    """Every group of guests, by name."""
    found = await service.groups.listed()
    only = await group_things.only_things(
        database, admin, [one.id for one in found if one.things == 1]
    )
    return [
        GroupResponse(
            id=one.id,
            name=one.name,
            members=one.members,
            things=one.things,
            only=_thing(only[one.id]) if one.id in only else None,
        )
        for one in found
    ]


@router.post(
    "/sharing/groups", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)]
)
async def create_group(
    body: GroupWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> GroupResponse:
    """Create an empty group of guests."""
    try:
        made = await service.groups.create(admin, body.name)
    except GroupNameTaken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, _NAME_TAKEN) from exc
    return GroupResponse(id=made.id, name=made.name, members=0, things=0)


@router.get("/sharing/groups/on")
async def groups_on_object(
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    object_type: Annotated[ObjectType, Query()],
    object_id: Annotated[str | None, Query(max_length=64)] = None,
) -> SharePanel:
    """Who this thing is shared with or kept from: guests with why, and groups."""
    del admin
    try:
        return await _panel(service, object_type, object_id)
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.post("/sharing/on", dependencies=[Depends(csrf_protect)])
async def panels_of_things(
    body: ThingsAsked,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> list[SharePanel]:
    """Who each of these things is shared with or kept from, in the order asked: one request for
    a sheet open on many."""
    del admin
    try:
        return [await _panel(service, one.object_type, one.object_id) for one in body.things]
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.put("/sharing/groups/grants", dependencies=[Depends(csrf_protect)])
async def share_with_group(
    body: GroupGrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> SharePanelNow:
    """Share this thing with every guest in a group, or keep it from them."""
    try:
        with left_to_a_task() as left:
            await service.groups.share(
                admin, body.group_id, body.object_type, body.object_id, body.effect
            )
        panel = await _panel(service, body.object_type, body.object_id)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    except NoSuchObject as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (CannotBeGranted, InertGrant) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    thing = await service.task_name_of(body.object_type, body.object_id)
    job_id = await hand_over(queue, admin, left, Pressed(body.effect, False, A_GROUP, thing))
    return SharePanelNow(grants=panel.grants, groups=panel.groups, job_id=job_id)


@router.post("/sharing/groups/grants/revoke", dependencies=[Depends(csrf_protect)])
async def take_back_from_group(
    body: GroupGrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> SharePanelNow:
    """Take a thing back from a group. Many files of the guests' are taken by a task."""
    try:
        with left_to_a_task() as left:
            await service.groups.revoke(
                admin, body.group_id, body.object_type, body.object_id, body.effect
            )
        panel = await _panel(service, body.object_type, body.object_id)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    except (CannotBeGranted, InertGrant) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    thing = await service.task_name_of(body.object_type, body.object_id)
    job_id = await hand_over(queue, admin, left, Pressed(body.effect, True, A_GROUP, thing))
    return SharePanelNow(grants=panel.grants, groups=panel.groups, job_id=job_id)


async def _selection_and_group(
    service: SharingService,
    queue: JobQueue,
    admin: Viewer,
    body: GroupSelectionWrite,
    *,
    back: bool,
) -> SelectionGrantStarted:
    things = [(one.object_type, one.object_id) for one in body.things]
    try:
        with left_to_a_task() as left:
            await service.press_many_on_group(admin, things, body.group_id, body.effect, back=back)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    except NoSuchObject as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    thing = await service.task_name_of(*things[0]) if len(things) == 1 else None
    pressed = Pressed(body.effect, back, A_GROUP, thing)
    return SelectionGrantStarted(job_id=await hand_over(queue, admin, left, pressed))


@router.put("/sharing/groups/grants/selection", dependencies=[Depends(csrf_protect)])
async def share_selection_with_group(
    body: GroupSelectionWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> SelectionGrantStarted:
    """Share several things with every guest in a group, or keep them from the group; refused
    whole where one of them is not there."""
    return await _selection_and_group(service, queue, admin, body, back=False)


@router.post("/sharing/groups/grants/selection/revoke", dependencies=[Depends(csrf_protect)])
async def take_selection_back_from_group(
    body: GroupSelectionWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> SelectionGrantStarted:
    """Take several things back from a group. Many files of the guests' are taken by a task."""
    return await _selection_and_group(service, queue, admin, body, back=True)


@router.get("/sharing/groups/{group_id}")
async def guest_group(
    group_id: _GroupId,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> GroupDetailResponse:
    """One group, its guests, and what removing it would take from them."""
    del admin
    try:
        return _detail(await service.groups.detail(group_id))
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc


async def _real_group(service: SharingService, group_id: str) -> None:
    try:
        await service.groups.detail(group_id)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc


_ThingsLimit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]


@router.get("/sharing/groups/{group_id}/things")
async def things_of_a_group(
    group_id: _GroupId,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    database: Annotated[Database, Depends(wiring.database)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: _ThingsLimit = 50,
) -> GroupThingsResponse:
    """What a group was given, by name, a page at a time."""
    await _real_group(service, group_id)
    page = await group_things.things_of(database, admin, group_id, limit=limit, offset=offset)
    return GroupThingsResponse(total=page.total, items=[_thing(one) for one in page.items])


@router.get("/sharing/groups/{group_id}/losing")
async def losing_with_a_group(
    group_id: _GroupId,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    database: Annotated[Database, Depends(wiring.database)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: _ThingsLimit = 50,
) -> GroupThingsResponse:
    """Which guests would lose which things were this group removed, a page at a time."""
    await _real_group(service, group_id)
    page = await group_things.losing_with(database, admin, group_id, limit=limit, offset=offset)
    return GroupThingsResponse(total=page.total, items=[_thing(one) for one in page.items])


@router.put("/sharing/groups/{group_id}", dependencies=[Depends(csrf_protect)])
async def rename_group(
    group_id: _GroupId,
    body: GroupWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> GroupDetailResponse:
    try:
        return _detail(await service.groups.rename(admin, group_id, body.name))
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    except GroupNameTaken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, _NAME_TAKEN) from exc


@router.delete("/sharing/groups/{group_id}", dependencies=[Depends(csrf_protect)])
async def remove_group(
    group_id: _GroupId,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> GroupGone:
    """Remove a group: each guest in it loses what only the group gave them, many files by a
    task."""
    try:
        with left_to_a_task() as left:
            await service.groups.remove(admin, group_id)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    return GroupGone(
        job_id=await hand_over(queue, admin, left, Pressed(Effect.SHARE, True, A_GROUP))
    )


async def _members_now(
    queue: JobQueue, admin: Viewer, left: Left, found: GroupDetail, pressed: Pressed
) -> GroupMembersNow:
    job_id = await hand_over(queue, admin, left, pressed)
    return GroupMembersNow(**_detail(found).model_dump(), job_id=job_id)


@router.put("/sharing/groups/{group_id}/members", dependencies=[Depends(csrf_protect)])
async def add_to_group(
    group_id: _GroupId,
    body: GroupMembersWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> GroupMembersNow:
    """Put guests in a group: each sees what the group was given, and no longer what is
    restricted from it."""
    try:
        with left_to_a_task() as left:
            found = await service.groups.add(admin, group_id, body.user_ids)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    except NotAGuest as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only guests can be in a group. Admins can already see everything.",
        ) from exc
    whom = a_guest(body.user_ids[0]) if len(set(body.user_ids)) == 1 else A_GROUP
    return await _members_now(queue, admin, left, found, Pressed(Effect.RESTRICT, False, whom))


@router.delete("/sharing/groups/{group_id}/members/{user_id}", dependencies=[Depends(csrf_protect)])
async def take_out_of_group(
    group_id: _GroupId,
    user_id: _GroupId,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
) -> GroupMembersNow:
    """Take a guest out of a group: what only it gave them goes, many files by a task."""
    try:
        with left_to_a_task() as left:
            found = await service.groups.take_out(admin, group_id, user_id)
    except NoSuchGroup as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, _NO_GROUP) from exc
    pressed = Pressed(Effect.SHARE, True, a_guest(user_id))
    return await _members_now(queue, admin, left, found, pressed)
