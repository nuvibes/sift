# SPDX-License-Identifier: AGPL-3.0-or-later
"""The swap's "Do not swap" routes: on a file, a person, a Site or a tag, read and set
(`refusal.py`). Admin-only, like every swap route; every write is CSRF-checked."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.catalog import refused_here
from sift.kernel.db import Database
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.swap import refusal
from sift.slices.swap.models import KeepFromSwaps, RefusedBy, SwapRefusal

router = APIRouter()


def _refusal_kind(subject: str) -> refusal.Kind:
    """One of the four kinds that can be kept out of swaps, or a 404."""
    for kind in refusal.KINDS:
        if kind == subject:
            return kind
    raise HTTPException(status.HTTP_404_NOT_FOUND, "no such subject")


async def _refusal_view(
    access: Repository, database: Database, viewer: Viewer, kind: refusal.Kind, local_id: str
) -> SwapRefusal:
    here, out, why = await refusal.state_of(database, kind, local_id)
    by = await refusal.refused_by(access, database, viewer, kind, local_id) if out else []
    return SwapRefusal(
        subject=kind,
        id=local_id,
        kept_out_here=here,
        kept_out=out,
        why=why,
        kept_local_here=await refused_here(database, "enrich", kind, local_id),
        by=[
            RefusedBy(kind=above, id=one, name=name, mark="local" if local else "swap")
            for above, one, name, local in by
        ],
    )


@router.get("/swap/keep-out/{subject}/{local_id}")
async def kept_from_swaps(
    subject: str,
    local_id: str,
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapRefusal:
    """Where this stands with swaps, without changing it: what a menu row reads to say "Don't swap"
    or "Allow swapping" before it is pressed. The same answer the PUT gives back, and the same 404
    for a kind nothing is refused for or a thing that is not there."""
    kind = _refusal_kind(subject)
    if await refusal.name_for(access, viewer, kind, local_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such subject")
    return await _refusal_view(access, database, viewer, kind, local_id)


@router.put("/swap/keep-out/{subject}/{local_id}", dependencies=[Depends(csrf_protect)])
async def keep_from_swaps(
    subject: str,
    local_id: str,
    body: KeepFromSwaps,
    access: Annotated[Repository, Depends(wiring.access)],
    database: Annotated[Database, Depends(wiring.database)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> SwapRefusal:
    """Keep this out of every swap, or let it back in. An admin's, like every swap route: the mark
    decides what may leave this device, for every user of it. A PUT: the same statement however
    many times it is made."""
    kind = _refusal_kind(subject)
    name = await refusal.name_for(access, viewer, kind, local_id)
    if name is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such subject")
    if not await refusal.set_kept_from_swaps(
        database, viewer, kind, local_id, body.kept_out, name=name or None
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such subject")
    return await _refusal_view(access, database, viewer, kind, local_id)
