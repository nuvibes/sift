# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sharing endpoints, every one an admin route, reads included."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from sift.kernel import wiring
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.granted import MOST_PER_PAGE, granted_things, granted_to
from sift.kernel.db import Database
from sift.kernel.wiring import part_of
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.sharing.models import (
    GrantedKind,
    GrantedReport,
    GrantedThingResponse,
    GrantedThings,
    GrantResponse,
    GrantSourceResponse,
    GrantWrite,
    ShareableUserResponse,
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
        ShareableUserResponse(id=user.id, username=user.username, role=user.role)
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
    object_type: Annotated[ObjectType, Query()],
    object_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[GrantSourceResponse]:
    """Every grant that reaches this thing, and where each one was made."""
    del admin
    sources = await access.grant_sources(object_type, object_id)

    # Which of them decided the answer, asked of the resolver rather than a second copy of it.
    standing: dict[str, Effect] = {}
    for subject_user_id in {source.subject_user_id for source in sources}:
        # Read from the row: a hand-made viewer would set its own role.
        subject = await access.load_viewer(subject_user_id)
        reaches = subject is not None and await _reaches(access, subject, object_type, object_id)
        standing[subject_user_id] = Effect.SHARE if reaches else Effect.RESTRICT

    return [
        GrantSourceResponse(
            subject_user_id=source.subject_user_id,
            username=source.username,
            effect=source.effect,
            source_type=source.source_type,
            source_id=source.source_id,
            source_name=source.source_name,
            here=source.source_type is object_type and source.source_id == object_id,
            decides=source.effect is standing[source.subject_user_id],
        )
        for source in sources
    ]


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
    """One page of the things of one kind shared with, or restricted for, one User."""
    del admin
    things = await granted_things(database, user, kind, effect, limit=limit, offset=offset)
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
            )
            for one in things
        ]
    )


@router.get("/sharing/hidden-by")
async def vault_sources(
    viewer: Annotated[Viewer, Depends(current_viewer)],
    access: Annotated[Repository, Depends(wiring.access)],
    object_type: Annotated[ObjectType, Query()],
    object_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[VaultSourceResponse]:
    """What you have hidden that keeps this off your screen; only while Hidden is open."""
    if not viewer.show_hidden:
        return []
    return [
        VaultSourceResponse(
            source_type=source.source_type,
            source_id=source.source_id,
            source_name=source.source_name,
            here=source.here,
        )
        for source in await access.vault_sources(viewer, object_type, object_id)
    ]


async def _reaches(
    access: Repository, subject: Viewer, object_type: ObjectType, object_id: str | None
) -> bool:
    """Whether this user can actually see the thing, asked of the resolver."""
    if object_type is ObjectType.ITEM and object_id is not None:
        return await access.can_view(subject, object_id)
    if object_type is ObjectType.FOLDER and object_id is not None:
        return await access.can_view_folder(subject, object_id)
    grants = await access.grants_of(subject.id)
    reaching = [
        grant
        for grant in grants
        if (grant.object_type is object_type and grant.object_id == object_id)
        or grant.object_type is ObjectType.GLOBAL
    ]
    return bool(reaching) and all(grant.effect is not Effect.RESTRICT for grant in reaching)


@router.put("/sharing", dependencies=[Depends(csrf_protect)])
async def share(
    body: GrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> list[GrantResponse]:
    """Share this thing with somebody, or restrict it from them; answers the whole panel."""
    try:
        return _grants(
            await service.share(
                admin, body.object_type, body.object_id, body.subject_user_id, body.effect
            )
        )
    except (NoSuchSubject, NoSuchObject) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except SubjectNotAGuest as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.post("/sharing/revoke", dependencies=[Depends(csrf_protect)])
async def revoke(
    body: GrantWrite,
    admin: Annotated[Viewer, Depends(require_admin)],
    service: Annotated[SharingService, Depends(_service)],
) -> list[GrantResponse]:
    """Take one grant back, effective on the subject's very next request."""
    try:
        return _grants(
            await service.revoke(
                admin, body.object_type, body.object_id, body.subject_user_id, body.effect
            )
        )
    except NoSuchObject as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InertGrant as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
