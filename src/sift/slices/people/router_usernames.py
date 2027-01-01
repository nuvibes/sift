# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)

from sift.kernel import wiring
from sift.kernel.access import (
    ENTITY_SORT_KEYS,
    ENTITY_SORT_SEEN,
    NUMBER_TYPED,
    Repository,
    UsernameNumber,
    UsernameSuggestion,
    Viewer,
    set_username_number,
    username_number,
)
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.paging import MAX_PAGE_SIZE, resume_at
from sift.kernel.partial_write import UNCHANGED
from sift.kernel.seams import RecognitionSeam, ReindexSeam
from sift.kernel.site_icons import icon_token as site_icon_token
from sift.kernel.workbench import Recorder
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.people.models import (
    UsernameMerge,
    UsernamePageView,
    UsernameView,
    UsernameWrite,
)
from sift.slices.people.queue import join_receipt
from sift.slices.people.router_base import _missing, _recognition, _service
from sift.slices.people.service import (
    PeopleService,
    UsernameFacts,
)

router = APIRouter(tags=["people"])


async def _visible_username_or_404(
    access: Repository, viewer: Viewer, username_id: str
) -> UsernameSuggestion:
    found = await access.visible_username(viewer, username_id)
    if found is None:
        raise _missing()
    return found


def _username_view(found: UsernameSuggestion) -> UsernameView:
    return UsernameView(
        id=found.id,
        username=found.name,
        asset_count=found.asset_count,
        size_bytes=found.size_bytes,
        display_name=found.display_name,
        url=found.url,
        site_id=found.site_id,
        site_name=found.site_name,
        person_id=found.person_id,
        person_name=found.person_name,
        name_candidates=found.name_candidates,
    )


@router.get("/usernames")
async def list_usernames(
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[PeopleService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
    q: str = "",
    site_id: str | None = None,
    person_id: str | None = None,
    unattached: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort: str = ENTITY_SORT_SEEN,
    start: Annotated[str | None, Query(alias="from", max_length=200)] = None,
    near: Annotated[int | None, Query(ge=0)] = None,
) -> UsernamePageView:
    """Usernames this viewer may know about."""
    if sort not in ENTITY_SORT_KEYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown sort {sort!r}")
    if start is not None:
        at = await access.position_of_username(
            viewer,
            start,
            q,
            anywhere=True,
            sort=sort,
            site_id=site_id,
            person_id=person_id,
            unattached=unattached,
        )
        offset = resume_at(at, near)
    page = await access.list_usernames(
        viewer,
        q,
        limit=limit,
        offset=offset,
        anywhere=True,
        sort=sort,
        site_id=site_id,
        person_id=person_id,
        unattached=unattached,
        name_candidates=unattached is True,
    )
    views = [_username_view(one) for one in page.items]
    if person_id is not None or site_id is not None or unattached is True:
        facts = await service.username_facts([one.id for one in views])
        views = [_with_facts(one, facts.get(one.id)) for one in views]
    return UsernamePageView(items=views, total=page.total, offset=offset)


def _with_facts(view: UsernameView, facts: UsernameFacts | None) -> UsernameView:
    if facts is None:
        return view
    return view.model_copy(
        update={
            "number": facts.number.number,
            "number_via": facts.number.via,
            "number_said": _number_said(facts.number),
            "site_icon": site_icon_token(facts.site_url, facts.site_name),
        }
    )


def _number_said(number: UsernameNumber) -> str | None:
    if number.number is None or number.via is None:
        return None
    if number.via == NUMBER_TYPED:
        return "You typed this ID."
    if number.agreed is None:  # pragma: no cover
        return None
    return (
        f"Sift read this ID from the Artist and ImageDescription fields of "
        f"{number.agreed} of this username's pictures."
    )


def _number_taken(other: str | None, site: str | None) -> str:
    where = f"this {site} ID" if site else "this ID"
    who = other.strip() if other else ""
    holder = who if who else "Another username"
    return f"{holder} already has {where}. These may be the same Person, renamed."


async def _type_number(
    database: Database,
    viewer: Viewer,
    username_id: str,
    number: str,
    replace: bool,
    site_name: str | None,
) -> None:
    typed = await set_username_number(
        database,
        username_id=username_id,
        number=number,
        replace=replace,
        actor=Actor.user(viewer.id),
    )
    if typed.outcome == "held":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This username already has a different ID.",
        )
    if typed.outcome == "clash":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_number_taken(typed.other_name, site_name),
        )
    if typed.outcome == "missing":  # pragma: no cover
        raise _missing()


@router.put("/usernames/{username_id}", dependencies=[Depends(csrf_protect)])
async def update_username(
    username_id: str,
    body: UsernameWrite,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> UsernameView:
    """Write the editable half of a username: what it is shown as, its page, its ID, who holds it."""
    found = await _visible_username_or_404(access, viewer, username_id)
    sent = body.model_fields_set
    touched: list[str] = []
    if "number" in sent and body.number:
        await _type_number(
            database, viewer, username_id, body.number, body.replace_number, found.site_name
        )
    await service.set_username_details(
        username_id,
        display_name=body.display_name if "display_name" in sent else UNCHANGED,
        url=body.url if "url" in sent else UNCHANGED,
    )
    if "person_id" in sent:
        if body.person_id is None:
            await service.detach_username(username_id, actor=Actor.user(viewer.id))
        else:
            if not await access.visible_person(viewer, body.person_id):
                raise _missing()
            landed = await service.attach_username(
                username_id, person_id=body.person_id, actor=Actor.user(viewer.id)
            )
            if landed is None:  # pragma: no cover
                raise _missing()
            touched = await service.assets_of_person(landed)
    if sent & {"person_id", "display_name"}:
        touched += await service.assets_of_username(username_id)
        await reindexer.touched_many(list(dict.fromkeys(touched)))
    saved = _username_view(await _visible_username_or_404(access, viewer, username_id))
    number = await username_number(database, username_id)
    return saved.model_copy(
        update={
            "number": number.number,
            "number_via": number.via,
            "number_said": _number_said(number),
        }
    )


@router.post("/usernames/{username_id}/person", dependencies=[Depends(csrf_protect)])
async def merge_username_into_person(
    username_id: str,
    body: UsernameMerge,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    recorder: Annotated[Recorder, Depends(wiring.recorder)],
    recognition: Annotated[RecognitionSeam, Depends(_recognition)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> UsernameView:
    """Say who a username belongs to: somebody who already exists, or somebody new."""
    await _visible_username_or_404(access, viewer, username_id)
    if body.person_id is not None and not await access.visible_person(viewer, body.person_id):
        raise _missing()
    try:
        landed = await service.attach_username(
            username_id,
            person_id=body.person_id,
            new_person_name=body.new_person_name,
            as_alias=body.as_alias,
            by_user=viewer.id,
            actor=Actor.user(viewer.id),
            receipt=join_receipt(recorder, viewer.id, made=body.person_id is None),
        )
    except ValueError as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from refusal
    if landed is None:  # pragma: no cover
        raise _missing()
    if body.new_person_name is not None:
        await recognition.claim_for(landed, body.new_person_name)
    await reindexer.touched_many(
        list(
            dict.fromkeys(
                [
                    *await service.assets_of_username(username_id),
                    *await service.assets_of_person(landed),
                ]
            )
        )
    )
    return _username_view(await _visible_username_or_404(access, viewer, username_id))


@router.delete("/usernames/{username_id}/person", dependencies=[Depends(csrf_protect)])
async def detach_username_from_person(
    username_id: str,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> None:
    """Take the pointer off a username. The person stays, and so does any alias that was written."""
    await _visible_username_or_404(access, viewer, username_id)
    detached = await service.detach_username(username_id, actor=Actor.user(viewer.id))
    if not detached:  # pragma: no cover
        raise _missing()
    await reindexer.touched_many(await service.assets_of_username(username_id))
