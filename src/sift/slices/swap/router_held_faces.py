# SPDX-License-Identifier: AGPL-3.0-or-later
"""The face descriptions a swap brought for somebody already here, which wait on that person's
page until they are added: read, added, and the devices they came from. Admin-only, like every
swap route; every write is CSRF-checked."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.seams import RecognitionSeam
from sift.kernel.wiring import RECOGNITION, part_of
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.swap.models import HeldFaces, HeldFrom
from sift.slices.swap.session import SESSIONS, SwapSessions

router = APIRouter()


def _sessions(request: Request) -> SwapSessions:
    return part_of(request, SESSIONS)


def _recognition(request: Request) -> RecognitionSeam:
    return part_of(request, RECOGNITION)


async def _person_named(access: Repository, viewer: Viewer, person_id: str) -> str:
    """Their name, or a 404 where this viewer may not see them."""
    person = await access.visible_person(viewer, person_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift couldn't find that person.")
    return person.name


@router.get("/swap/people/{person_id}/held-faces")
async def held_faces(
    person_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    recognition: Annotated[RecognitionSeam, Depends(_recognition)],
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> HeldFaces:
    """How many face descriptions swaps brought for this person that are waiting to be added.

    Read-only: the page offers them, and nothing is added until the offer is taken. Zero with
    recognition off, which is also the ordinary answer."""
    name = await _person_named(access, viewer, person_id)
    waiting = await recognition.held_for(person_id, name)
    return HeldFaces(
        waiting=waiting,
        devices=await _held_from(sessions, recognition, person_id, name) if waiting else [],
    )


@router.post("/swap/people/{person_id}/held-faces", dependencies=[Depends(csrf_protect)])
async def add_held_faces(
    person_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    recognition: Annotated[RecognitionSeam, Depends(_recognition)],
    sessions: Annotated[SwapSessions, Depends(_sessions)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> HeldFaces:
    """Add them: what was held becomes this person's references, and the library's faces are
    matched against them. Pressing it again adds nothing, because a claimed description is spent."""
    name = await _person_named(access, viewer, person_id)
    added = await recognition.claim_for(person_id, name)
    waiting = await recognition.held_for(person_id, name)
    return HeldFaces(
        waiting=waiting,
        added=added,
        devices=await _held_from(sessions, recognition, person_id, name) if waiting else [],
    )


async def _held_from(
    sessions: SwapSessions, recognition: RecognitionSeam, person_id: str, name: str
) -> list[HeldFrom]:
    """The devices held faces came from: each swap holds them under a pack named for its session
    (`ingest._hold_faces`), and the session names the device. A swap History no longer has
    names none."""
    swaps = [
        parts[1]
        for pack in await recognition.held_packs(person_id, name)
        if len(parts := pack.split(" ")) == 3 and parts[0] == "swap"
    ]
    peers = await sessions.store.peers_of(swaps)
    devices = sorted(set(peers.values()))
    names = await sessions.store.partner_names(devices)
    return [HeldFrom(device=one, name=names.get(one)) for one in devices]
