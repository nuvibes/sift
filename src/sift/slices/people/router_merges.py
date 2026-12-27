# SPDX-License-Identifier: AGPL-3.0-or-later
"""Merging several people or several Sites into one, and weighing a merge before it is made."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    status,
)

from sift.kernel import wiring
from sift.kernel.access import (
    Repository,
    Viewer,
    merging,
)
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.ledger import Actor
from sift.kernel.seams import RecognitionSeam, ReindexSeam
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.people import merge_paged, merge_task
from sift.slices.people.merge import merge_many, weigh_many
from sift.slices.people.merge_hides import hidden_by, name_held
from sift.slices.people.merge_paged import PERSON, SITE
from sift.slices.people.models import (
    MergeSeveral,
    MergeSeveralSites,
    MergeWeighed,
)
from sift.slices.people.router_base import (
    _missing,
    _recognition,
    _require_person,
    _service,
    _visible_site_or_404,
)
from sift.slices.people.service import (
    PeopleService,
)
from sift.slices.people.site_merge import BothHaveALogin
from sift.slices.people.site_merge import merge_many as merge_sites
from sift.slices.people.site_merge import weigh_many as weigh_sites

router = APIRouter(tags=["people"])

#: The most files a merge of Sites moves while its press waits: a Site's file costs about three
#: times a person's, since its network is counted with it.
MOST_SITE_FILES_WHILE_WAITING = 40


async def _free_to_merge(database: Database, queue: JobQueue, kind: str, ids: list[str]) -> None:
    """Refuse a merge that names either side of one under way, and see that one has its task."""
    if await merging.touching(database, kind, ids):
        await merge_task.resume(queue, database)
        raise HTTPException(status.HTTP_409_CONFLICT, merging.STILL_MERGING)


# --- two people who turn out to be one --------------------------------------------------------


@router.post("/people/merge", dependencies=[Depends(csrf_protect)])
async def merge_several(
    body: MergeSeveral,
    request: Request,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
    recognition: Annotated[RecognitionSeam, Depends(_recognition)],
) -> MergeWeighed:
    """Fold several people into one: a small merge in a single transaction, a large one begun
    here and carried out by a task, whose id comes back.

    **This cannot be taken back, and that is exactly why it is one call.**
    """
    await _require_person(service, viewer, body.into)
    going = [one for one in dict.fromkeys(body.people) if one != body.into]
    if not going:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You can't merge a person into the same person. Choose a different person to keep.",
        )
    for one in going:
        await _require_person(service, viewer, one)
    database = wiring.part_of(request, wiring.DATABASE)
    await _free_to_merge(database, queue, PERSON, [body.into, *going])
    actor = Actor.user(viewer.id)
    rows = sum([await merge_paged.rows_of(database, PERSON, one) for one in going])
    if rows > merge_paged.MOST_WHILE_WAITING:
        begun = await merge_paged.begin_people(
            database, losing=going, keeping=body.into, actor=actor, viewer=viewer
        )
        if begun is None:  # pragma: no cover (every id was resolved a line ago)
            raise _missing()
        job_id = await merge_task.start(queue, PERSON, body.into, actor_id=viewer.id)
        return MergeWeighed(**asdict(begun), job_id=job_id)
    weighed = await merge_many(
        database, access, losing=going, keeping=body.into, actor=actor, viewer=viewer
    )
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    # A file's indexed names come from its `asset_people` rows only. The merge moves every row of
    # the people going onto the survivor or drops it where the survivor is already on that file, so
    # afterwards the survivor's files are exactly the files whose names changed.
    await reindexer.queue_many(await service.assets_of_person(body.into))
    await recognition.merged(body.into)
    return MergeWeighed(**asdict(weighed))


@router.post("/people/weigh-merge", dependencies=[Depends(csrf_protect)])
async def weigh_several(
    body: MergeSeveral,
    request: Request,
    service: Annotated[PeopleService, Depends(_service)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MergeWeighed:
    """What folding several people into one would move, added up. Nothing is written."""
    await _require_person(service, viewer, body.into)
    going = [one for one in dict.fromkeys(body.people) if one != body.into]
    if not going:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You can't merge a person into the same person. Choose a different person to keep.",
        )
    for one in going:
        await _require_person(service, viewer, one)
    database = wiring.part_of(request, wiring.DATABASE)
    weighed = await weigh_many(database, losing=going, keeping=body.into, viewer=viewer)
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    hides = await hidden_by(database, viewer, PERSON, going=going, keeping=body.into)
    held = await name_held(database, viewer, PERSON, going=going)
    return MergeWeighed(**asdict(weighed), hidden_by=hides, name_held=held)


# --- two sites that turn out to be one ----------------------------------------------------------


async def _require_site(access: Repository, viewer: Viewer, site_id: str) -> None:
    """The site, if this viewer may act on it at all. 404 otherwise, either way."""
    await _visible_site_or_404(access, viewer, site_id)


def _sites_going(body: MergeSeveralSites) -> list[str]:
    """The set, with the survivor dropped rather than refused."""
    going = [one for one in dict.fromkeys(body.sites) if one != body.into]
    if not going:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You can't merge a Site into itself. Choose a different Site to keep.",
        )
    return going


@router.post("/sites/weigh-merge", dependencies=[Depends(csrf_protect)])
async def weigh_several_sites(
    body: MergeSeveralSites,
    request: Request,
    access: Annotated[Repository, Depends(wiring.access)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MergeWeighed:
    """What folding several sites into one would move, added up. Nothing is written."""
    await _require_site(access, viewer, body.into)
    going = _sites_going(body)
    for one in going:
        await _require_site(access, viewer, one)
    database = wiring.part_of(request, wiring.DATABASE)
    weighed = await weigh_sites(database, losing=going, keeping=body.into, viewer=viewer)
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    hides = await hidden_by(database, viewer, SITE, going=going, keeping=body.into)
    held = await name_held(database, viewer, SITE, going=going)
    return MergeWeighed(**asdict(weighed), hidden_by=hides, name_held=held)


@router.post("/sites/merge", dependencies=[Depends(csrf_protect)])
async def merge_several_sites(
    body: MergeSeveralSites,
    request: Request,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MergeWeighed:
    """Fold several sites into one: a small merge in a single transaction, a large one begun here
    and carried out by a task, whose id comes back.

    **This cannot be taken back, and that is exactly why it is one call.**
    """
    await _require_site(access, viewer, body.into)
    going = _sites_going(body)
    for one in going:
        await _require_site(access, viewer, one)
    database = wiring.part_of(request, wiring.DATABASE)
    await _free_to_merge(database, queue, SITE, [body.into, *going])
    actor = Actor.user(viewer.id)
    before = await weigh_sites(database, losing=going, keeping=body.into)
    rows = sum([await merge_paged.rows_of(database, SITE, one) for one in going])
    large = rows > merge_paged.MOST_WHILE_WAITING or (
        before is not None and before.files > MOST_SITE_FILES_WHILE_WAITING
    )
    try:
        if large:
            begun = await merge_paged.begin_sites(
                database, losing=going, keeping=body.into, actor=actor, viewer=viewer
            )
            if begun is None:  # pragma: no cover (every id was resolved a line ago)
                raise _missing()
            job_id = await merge_task.start(queue, SITE, body.into, actor_id=viewer.id)
            return MergeWeighed(**asdict(begun), job_id=job_id)
        weighed = await merge_sites(
            database, access, losing=going, keeping=body.into, actor=actor, viewer=viewer
        )
    except BothHaveALogin as both:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Both of these Sites have cookies saved, and only one can be kept. Delete the "
            "cookies of one Site first, then merge the two.",
        ) from both
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    # A file's indexed Site names come through its usernames. Every username of the sites going is
    # moved onto the survivor or folded into its twin there, and the survivor gains their names as
    # aliases, so afterwards the survivor's files are exactly the files whose text changed.
    await reindexer.queue_many(await service.assets_of_site(body.into))
    return MergeWeighed(**asdict(weighed))
