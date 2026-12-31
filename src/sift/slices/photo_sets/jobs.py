# SPDX-License-Identifier: AGPL-3.0-or-later
"""The passes that revisit photo sets: dissolving those Sift made under a lower floor, and
finishing a delete a stop cut short (`deleting`)."""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access.job_lines import MOST_KEPT, Kept, Run, kept, plain
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.photo_sets import MIN_PICTURES
from sift.kernel.vocabulary import VIA_PHOTO_SET_FLOOR
from sift.slices.photo_sets.deleting import register as register_deleting
from sift.slices.photo_sets.service import PhotoSetService
from sift.slices.photo_sets.service_deleting import delete_pacer

log = get_logger(__name__)

DISSOLVE_UNDER_FLOOR = "photo_sets_floor"


async def dissolve_under_floor(context: JobContext, *, service: PhotoSetService) -> None:
    """Dissolve every set Sift made below `MIN_PICTURES`, through `service.delete` only."""
    wanted = await service.under_floor(MIN_PICTURES)
    pacer = delete_pacer()
    for done, photo_set_id in enumerate(wanted, start=1):
        await service.delete(
            photo_set_id,
            actor=Actor.sift(VIA_PHOTO_SET_FLOOR),
            under_floor=MIN_PICTURES,
            pacer=pacer,
        )
        if done % 25 == 0:
            await context.set_progress(done / len(wanted))
            await context.raise_if_canceled()
    await context.set_progress(1.0)
    note = _dissolved(wanted)
    # Gone from the library, each goes by the name its History line kept.
    which = ("photo_set", wanted[:MOST_KEPT] if len(wanted) > 1 else ())
    await context.keep(kept(note=note, which=which, total=len(wanted)))
    await context.set_note(plain(note))
    log.info("photo_sets.floor", dissolved=len(wanted), floor=MIN_PICTURES)


def _dissolved(deleted: Sequence[str]) -> list[Run]:
    if not deleted:
        return [f"No Photo Set Sift created has fewer than {MIN_PICTURES} photos."]
    one = len(deleted) == 1
    sets: Run = (
        Kept("photo_set", deleted[0], "1 Photo Set") if one else f"{len(deleted):,} Photo Sets"
    )
    return [
        "Deleted ",
        sets,
        f" with fewer than {MIN_PICTURES} photos. This didn't delete the photos.",
    ]


def register_handlers(*, service: PhotoSetService) -> None:
    """Claim the slice's job types. Called once, at boot, by whoever built the service."""
    register_deleting(service)
    register_handler(
        DISSOLVE_UNDER_FLOOR,
        lambda context: dissolve_under_floor(context, service=service),
        # Built from the constant, so the number on Activity cannot drift from the rule.
        name=f"Deleting Photo Sets with fewer than {MIN_PICTURES} photos",
        family=Family.OTHER,
        # One at a time: a second delete of the same set is a fault, not a no-op.
        alone=True,
    )
