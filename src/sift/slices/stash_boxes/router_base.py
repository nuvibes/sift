# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from fastapi import HTTPException, Request, status

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.catalog import KEPT_LOCAL_KINDS, refused_here, refused_over, set_refused_on
from sift.kernel.changes import About, announce_now, who_may_see_this_thing
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, record_event
from sift.kernel.reach import (
    OUT_OF_REACH,
)
from sift.kernel.records import (
    FoundRecord,
    Subject,
)
from sift.kernel.site_icons import is_a_sites_own, is_index_host
from sift.kernel.site_icons import path_of as site_icon_path
from sift.kernel.site_icons import slug_for as site_icon_slug
from sift.kernel.site_icons import slug_for_name as site_icon_slug_for_name
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.kernel.wiring import part_of
from sift.slices.stash_boxes.models import (
    BoxAnswer,
    EnrichmentState,
    RecordFound,
)
from sift.slices.stash_boxes.service import (
    KEPT_LOCAL,
    SERVICE,
    Answer,
    StashBoxService,
)

MATCH_PAGE = 100

LEDGER_PAGE = 50


def _service(request: Request) -> StashBoxService:
    return part_of(request, SERVICE)


def _missing() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "That stash-box was removed.")


def _no_such_file() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, OUT_OF_REACH)


def _kept_local() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, KEPT_LOCAL)


def _kept_local_kind(subject: str) -> Subject:
    try:
        found = Subject(subject)
    except ValueError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That item isn't in your library anymore."
        ) from None
    if found.value not in KEPT_LOCAL_KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That item isn't in your library anymore.")
    return found


def _needs_a_key(key: bytes | None) -> bytes:
    if key is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Your saved keys are locked. Enter your password at the top of this page, then"
            " try again.",
        )
    return key


async def _exists(service: StashBoxService, box_id: str) -> bool:
    return any(one.id == box_id for one in await service.boxes())


def _answer(answer: Answer) -> BoxAnswer:
    return BoxAnswer(
        box_id=answer.source_id,
        box_name=answer.source_name,
        records=[_record(one, answer.source_name) for one in answer.records],
        fetched_at=answer.fetched_at,
        fresh=answer.fresh,
        problem=answer.problem,
    )


def _pack_slug(found: FoundRecord) -> str | None:
    if found.subject is not Subject.SITE:
        return None
    links = found.fields.get("links")
    for link in links if isinstance(links, list) else []:
        if not isinstance(link, str) or is_index_host(link) or not is_a_sites_own(link):
            continue
        slug = site_icon_slug(link)
        if slug is not None:
            return _shipped(slug)
    named = site_icon_slug_for_name(found.name) if found.name else None
    return _shipped(named)


def _shipped(slug: str | None) -> str | None:
    return slug if slug is not None and site_icon_path(slug) is not None else None


def _record(found: FoundRecord, box_name: str) -> RecordFound:
    through_sift = (
        f"/api/stash-boxes/{found.source_id}/picture?url={quote(found.image_url, safe='')}"
        if found.image_url
        else None
    )
    return RecordFound(
        source_id=found.source_id,
        source_name=box_name,
        remote_id=found.remote_id,
        subject=str(found.subject),
        name=found.name,
        disambiguation=found.disambiguation,
        image_url=through_sift,
        icon_slug=_pack_slug(found),
        file_count=found.file_count,
        every_word=found.every_word,
        fields=dict(found.fields),
        extra=dict(found.extra),
        confidence=found.confidence,
    )


_SUBJECTS = {
    "person": Subject.PERSON,
    "site": Subject.SITE,
    "tag": Subject.TAG,
}


def _subject(subject: str) -> Subject:
    known = _SUBJECTS.get(subject)
    if known is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "You can't link that type of item to a stash-box."
        )
    return known


async def _may_see(access: Repository, viewer: Viewer, subject: Subject, local_id: str) -> bool:
    if subject is Subject.ASSET:
        return await access.open_asset(viewer, local_id) is not None
    if subject is Subject.PERSON:
        return await access.visible_person(viewer, local_id) is not None
    if subject is Subject.SITE:
        return await access.visible_site(viewer, local_id) is not None
    return await access.visible_tag(viewer, local_id) is not None


FOLDER: Literal["folder"] = "folder"

KEPT_LOCAL_BY_A_FOLDER_ABOVE = "Lookups are off for a folder that contains this one"


async def folder_name(access: Repository, viewer: Viewer, folder_id: str) -> str | None:
    folder = await access.get_folder(viewer, folder_id)
    return None if folder is None else folder.name


async def folder_enrichment_state(
    database: Database, folder_id: str, kept: bool | None = None
) -> EnrichmentState:
    own = await refused_here(database, "enrich", FOLDER, folder_id) if kept is None else kept
    refused = own or await refused_over(database, "enrich", FOLDER, folder_id)
    return EnrichmentState(
        subject=FOLDER,
        id=folder_id,
        kept_local=own,
        refused=refused,
        why="" if not refused else "Kept local" if own else KEPT_LOCAL_BY_A_FOLDER_ABOVE,
        runs=[],
    )


async def set_folder_kept_local(
    database: Database, viewer: Viewer, folder_id: str, kept: bool, *, name: str
) -> bool:
    moved = await refused_here(database, "enrich", FOLDER, folder_id) != kept
    async with database.write() as connection:
        if not await set_refused_on(connection, "enrich", FOLDER, folder_id, kept):
            return False
        told = await who_may_see_this_thing(connection, FOLDER, folder_id)
        if moved:
            await record_event(
                connection,
                actor=Actor.user(viewer.id),
                verb="kept_local" if kept else "allowed",
                subject=DecisionSubject(kind=FOLDER, id=folder_id, name=name),
            )
    if moved:
        announce_now(told, About.LIBRARY)
    return True
