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
)
from sift.kernel.ledger import Actor
from sift.kernel.seams import ReindexSeam
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.people.merge import merge_many, weigh_many
from sift.slices.people.models import (
    MergeSeveral,
    MergeSeveralSites,
    MergeWeighed,
)
from sift.slices.people.router_base import _missing, _require_person, _service, _visible_site_or_404
from sift.slices.people.service import (
    PeopleService,
)
from sift.slices.people.site_merge import BothHaveALogin
from sift.slices.people.site_merge import merge_many as merge_sites
from sift.slices.people.site_merge import weigh_many as weigh_sites

router = APIRouter(tags=["people"])

# --- two people who turn out to be one --------------------------------------------------------


@router.post("/people/merge", dependencies=[Depends(csrf_protect)])
async def merge_several(
    body: MergeSeveral,
    request: Request,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MergeWeighed:
    """Fold several people into one, in a single transaction.

    **This cannot be taken back, and that is exactly why it is one call.**
    """
    await _require_person(service, viewer, body.into)
    going = [one for one in dict.fromkeys(body.people) if one != body.into]
    if not going:
        raise HTTPException(status.HTTP_409_CONFLICT, "that is the same person")
    for one in going:
        await _require_person(service, viewer, one)
    weighed = await merge_many(
        wiring.part_of(request, wiring.DATABASE),
        access,
        losing=going,
        keeping=body.into,
        actor=Actor.user(viewer.id),
    )
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    # A file's indexed names come from its `asset_people` rows only. The merge moves every row of
    # the people going onto the survivor or drops it where the survivor is already on that file, so
    # afterwards the survivor's files are exactly the files whose names changed.
    await reindexer.queue_many(await service.assets_of_person(body.into))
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
        raise HTTPException(status.HTTP_409_CONFLICT, "that is the same person")
    for one in going:
        await _require_person(service, viewer, one)
    weighed = await weigh_many(
        wiring.part_of(request, wiring.DATABASE), losing=going, keeping=body.into
    )
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    return MergeWeighed(**asdict(weighed))


# --- two sites that turn out to be one ----------------------------------------------------------


async def _require_site(access: Repository, viewer: Viewer, site_id: str) -> None:
    """The site, if this viewer may act on it at all. 404 otherwise, either way."""
    await _visible_site_or_404(access, viewer, site_id)


def _sites_going(body: MergeSeveralSites) -> list[str]:
    """The set, with the survivor dropped rather than refused."""
    going = [one for one in dict.fromkeys(body.sites) if one != body.into]
    if not going:
        raise HTTPException(status.HTTP_409_CONFLICT, "that is the same site")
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
    weighed = await weigh_sites(
        wiring.part_of(request, wiring.DATABASE), losing=going, keeping=body.into
    )
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    return MergeWeighed(**asdict(weighed))


@router.post("/sites/merge", dependencies=[Depends(csrf_protect)])
async def merge_several_sites(
    body: MergeSeveralSites,
    request: Request,
    service: Annotated[PeopleService, Depends(_service)],
    access: Annotated[Repository, Depends(wiring.access)],
    reindexer: Annotated[ReindexSeam, Depends(wiring.reindexer)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> MergeWeighed:
    """Fold several sites into one, in a single transaction.

    **This cannot be taken back, and that is exactly why it is one call.**
    """
    await _require_site(access, viewer, body.into)
    going = _sites_going(body)
    for one in going:
        await _require_site(access, viewer, one)
    try:
        weighed = await merge_sites(
            wiring.part_of(request, wiring.DATABASE),
            access,
            losing=going,
            keeping=body.into,
            actor=Actor.user(viewer.id),
        )
    except BothHaveALogin as both:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Both of these sites have cookies saved, and only one can be kept. "
            "Remove one of the two logins first, then merge them.",
        ) from both
    if weighed is None:  # pragma: no cover (every id was resolved a line ago)
        raise _missing()
    # A file's indexed Site names come through its usernames. Every username of the sites going is
    # moved onto the survivor or folded into its twin there, and the survivor gains their names as
    # aliases, so afterwards the survivor's files are exactly the files whose text changed.
    await reindexer.queue_many(await service.assets_of_site(body.into))
    return MergeWeighed(**asdict(weighed))
