# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Response,
    status,
)

from sift.kernel import wiring
from sift.kernel.access import (
    Actionable,
    Repository,
    SiteSuggestion,
    Viewer,
)
from sift.kernel.access.made_person import PutOn, let_go_of_made, press_putting_on
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.kernel.reach import (
    BulkWriteDone,
    naming_the_one,
    require_reachable,
)
from sift.kernel.seams import RecognitionSeam, ReindexSeam
from sift.kernel.selections import Actions, actions_of
from sift.kernel.serving import face_version
from sift.kernel.site_icons import icon_token as site_icon_token
from sift.kernel.vocabulary import PEOPLE_ON_FILES_QUEUE
from sift.slices.auth import csrf_protect, current_viewer, require_admin
from sift.slices.people.models import (
    FiledUnder,
    PeopleAssigned,
    PeopleAssignment,
    PersonPut,
    PersonView,
    SiteAssigned,
    SiteAssignment,
)
from sift.slices.people.off_files import OFF_FILES, OffFiles
from sift.slices.people.off_sites import OFF_SITES, OffSites
from sift.slices.people.router_base import (
    _missing,
    _person_card,
    _recognition,
    _require_person,
    _service,
)
from sift.slices.people.service import (
    Attribution,
    Filing,
    PeopleService,
)
from sift.slices.people.service_base import Person
from sift.slices.people.whole_selection import PEOPLE, SITES

router = APIRouter(tags=["people"])


STASH_BOX = "stash_box"


BY_FOLDER = "its folder"


def _off_files(request: Request) -> OffFiles:
    return wiring.part_of(request, OFF_FILES)


def _off_sites(request: Request) -> OffSites:
    return wiring.part_of(request, OFF_SITES)


async def _box_that_recognised(access: Repository, asset_id: str) -> str | None:
    return next(
        (one.name for one in await access.enriched_by(asset_id) if one.via == "stash" and one.name),
        None,
    )


def _named_by(held: Attribution, box: str | None) -> str | None:
    if held.source == STASH_BOX:
        return box
    if held.source == "username":
        return held.username
    if held.source == "folder":
        return BY_FOLDER
    return None


@router.get("/assets/{asset_id}/people")
async def people_of_asset(
    asset_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[PeopleService, Depends(_service)],
    off_files: Annotated[OffFiles, Depends(_off_files)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> list[PersonView]:
    resolved = await require_reachable(access, viewer, asset_id, _missing)
    faces = await off_files.named_faces(resolved) if viewer.is_admin else {}
    automatic = await service.automatic_on(resolved)
    box = await _box_that_recognised(access, resolved)
    cards: list[PersonView] = []
    for person in await service.people_of(viewer, resolved):
        cover = person.cover_asset_id
        face = person.cover_track_id
        moment = person.cover_at_ms
        if cover is not None and not await access.can_view(viewer, cover):
            cover, face, moment = None, None, None
        card = _person_card(
            person,
            cover_asset_id=cover,
            cover_track_id=face,
            cover_upload_id=person.cover_upload_id,
            cover_at_ms=moment,
            cover_frame=person.cover_frame if (person.cover_upload_id or cover) else None,
            art=face_version(viewer.cache_stamp),
        )
        held = automatic.get(person.id)
        card.source = None if held is None else held.source
        card.source_name = None if held is None else _named_by(held, box)
        card.automatic = card.source is not None
        card.named_faces = faces.get(person.id, 0)
        cards.append(card)
    return cards


@router.post("/assets/people", dependencies=[Depends(csrf_protect)])
async def assign_people(
    body: PeopleAssignment,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[PeopleService, Depends(_service)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    database: Annotated[Database, Depends(wiring.database)],
    off_files: Annotated[OffFiles, Depends(_off_files)],
    recognition: Annotated[RecognitionSeam, Depends(_recognition)],
    actions: Annotated[Actions, Depends(actions_of)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> PeopleAssigned:
    """Attach or detach people, for one asset or a selection of them.

    **No file is moved.** Taking somebody off clears their name from the faces that carry it there.
    A whole selection is handed to a task; either way its line in History has an Undo. `new_name`
    puts whoever has that name on the files, or somebody new where a file is in reach.
    """
    for person_id in body.person_ids:
        await _require_person(service, viewer, person_id)
    if body.selection is not None:
        asked = {"person_ids": body.person_ids, "add": body.add}
        return PeopleAssigned(job_id=await actions.start(viewer, body.selection, PEOPLE, asked))
    actionable = await access.actionable_of(viewer, body.asset_ids)

    named = {
        person_id: person.name
        for person_id in body.person_ids
        if (person := await service.get_person(viewer, person_id)) is not None
    }
    if not body.add:
        return await _taken_off(off_files, database, viewer, actionable, named)
    who, made = None, False
    if body.new_name is not None:
        who, made = await service.person_for_a_press(
            viewer, body.new_name, make=bool(actionable.allowed)
        )
        if who is not None:
            named[who.id] = who.name
    press = await press_putting_on(
        database,
        PEOPLE_ON_FILES_QUEUE,
        viewer.id,
        made=[who.id] if who is not None and made else [],
        begun=body.decision_ids,
    )
    landed: list[str] = []
    changed = (
        await service.assign(
            list(actionable.allowed),
            list(named),
            actor=Actor.user(viewer.id),
            names=named,
            landed=landed,
            press=press,
        )
        if actionable.allowed
        else 0
    )
    if who is not None and made and not await _made_stands(recognition, database, who, press):
        who = None
    if actionable.allowed:
        await reindexer.touched_many(actionable.allowed)
    done = BulkWriteDone.after(actionable, changed)
    said = await naming_the_one(database, done, landed)
    return PeopleAssigned(
        **said.model_dump(),
        decision_ids=list(press.receipts.values()),
        person=None if who is None else PersonPut(id=who.id, name=who.name, made=made),
    )


async def _made_stands(
    recognition: RecognitionSeam, database: Database, who: Person, press: PutOn
) -> bool:
    if who.id in press.receipts:
        await recognition.claim_for(who.id, who.name)
        return True
    await let_go_of_made(database, who.id, who.name)
    return False


async def _taken_off(
    off_files: OffFiles,
    database: Database,
    viewer: Viewer,
    actionable: Actionable,
    named: Mapping[str, str],
) -> PeopleAssigned:
    done = [
        await off_files.take_off(
            viewer, person_id, name, actionable.allowed, unnamed=actionable.hidden
        )
        for person_id, name in named.items()
    ]
    files = [one for each in done for one in each.files]
    said = await naming_the_one(database, BulkWriteDone.after(actionable, len(files)), files)
    return PeopleAssigned(
        **said.model_dump(),
        decision_ids=[each.decision_id for each in done if each.decision_id],
        faces=sum(len(each.faces) for each in done),
    )


@router.post("/assets/sites", dependencies=[Depends(csrf_protect)])
async def file_under_sites(
    body: SiteAssignment,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[PeopleService, Depends(_service)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    database: Annotated[Database, Depends(wiring.database)],
    off_sites: Annotated[OffSites, Depends(_off_sites)],
    actions: Annotated[Actions, Depends(actions_of)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SiteAssigned:
    """Say that a selection of files came from these sites, or that they did not.

    **No file is moved.** A whole selection is handed to a task. Files taken off a Site go back on
    it from the line in History.
    """
    named: dict[str, str] = {}
    for site_id in body.site_ids:
        found = await access.visible_site(viewer, site_id)
        if found is None:
            raise _missing()
        named[site_id] = found.name
    if body.selection is not None:
        asked = {"site_ids": body.site_ids, "add": body.add}
        return SiteAssigned(job_id=await actions.start(viewer, body.selection, SITES, asked))
    actionable = await access.actionable_of(viewer, body.asset_ids)

    changed: list[str] = []
    receipts: list[str] = []
    if actionable.allowed and body.add:
        changed = await service.file_under_sites(
            list(actionable.allowed), list(named.values()), actor=Actor.user(viewer.id)
        )
    elif actionable.allowed:
        done_on = [
            await off_sites.take_off(
                viewer, site_id, name, actionable.allowed, unnamed=actionable.hidden
            )
            for site_id, name in named.items()
        ]
        changed = list(dict.fromkeys(one for each in done_on for one in each.files))
        receipts = [each.decision_id for each in done_on if each.decision_id]
    if actionable.allowed:
        await reindexer.touched_many(actionable.allowed)
    done = BulkWriteDone.after(actionable, len(changed))
    said = await naming_the_one(database, done, changed)
    return SiteAssigned(**said.model_dump(), decision_ids=receipts)


@router.get("/assets/{asset_id}/filings")
async def filings_of_asset(
    asset_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[PeopleService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(current_viewer)],
) -> list[FiledUnder]:
    """Which sites this one file is filed under, and under whose username."""
    resolved = await require_reachable(access, viewer, asset_id, _missing)
    box = await _box_that_recognised(access, resolved)
    filings = await service.filings_of(resolved)
    sites = await access.visible_sites(
        viewer, list(dict.fromkeys(one.site_id for one in filings if one.site_id is not None))
    )
    art = face_version(viewer.cache_stamp)
    return [
        _filed_under(filing, sites.get(filing.site_id or ""), box=box, art=art)
        for filing in filings
    ]


def _filed_under(
    filing: Filing, site: SiteSuggestion | None, *, box: str | None, art: str
) -> FiledUnder:
    return FiledUnder(
        username_id=filing.username_id,
        site_id=filing.site_id,
        site=filing.site_name,
        username=filing.username or None,
        person_id=filing.person_id,
        source=filing.source,
        source_name=box if filing.source == STASH_BOX else None,
        art=art if site is not None else None,
        cover_asset_id=site.cover_asset_id if site is not None else None,
        cover_upload_id=site.cover_upload_id if site is not None else None,
        cover_at_ms=site.cover_at_ms if site is not None else None,
        cover_frame=site.cover_frame if site is not None else None,
        icon=site_icon_token(site.site_url, site.name) if site is not None else None,
    )


@router.delete(
    "/assets/{asset_id}/filings/{username_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(csrf_protect)],
)
async def remove_filing(
    asset_id: str,
    username_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[PeopleService, Depends(_service)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Response:
    """Take this file off one site. **No file is moved**, and the site itself is untouched."""
    resolved = await require_reachable(access, viewer, asset_id, _missing)
    if await service.unfile_from_username(resolved, username_id, actor=Actor.user(viewer.id)):
        await reindexer.touched_many([resolved])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
