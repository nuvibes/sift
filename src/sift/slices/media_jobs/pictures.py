# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Lack,
    VerdictProduct,
    lacks_derivative,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.jobs.families import AGAIN
from sift.kernel.log import get_logger
from sift.kernel.media import (
    Accelerator,
)
from sift.slices.media_jobs.job_types import (
    LOOP_THUMBNAIL,
    PREVIEW,
    SPRITE,
    THUMBNAIL,
    ChosenShape,
    ShouldGenerate,
    WantedAnywhere,
)
from sift.slices.media_jobs.previews import preview
from sift.slices.media_jobs.shared import _asset_id, recording_verdicts
from sift.slices.media_jobs.sprites import sprite
from sift.slices.media_jobs.thumbnails import thumbnail

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Picture:
    key: str
    label: str
    help: str
    job_type: str
    kind: DerivativeKind
    verdict: VerdictProduct


PICTURES: tuple[Picture, ...] = (
    Picture(
        "thumbnails",
        "Thumbnails",
        "The picture that shows for each file.",
        THUMBNAIL,
        DerivativeKind.THUMB,
        VerdictProduct.THUMBNAILS,
    ),
    Picture(
        "previews",
        "Hover previews",
        "The preview that plays when you point at a video.",
        PREVIEW,
        DerivativeKind.PREVIEW,
        VerdictProduct.PREVIEWS,
    ),
    Picture(
        "sprites",
        "Scrubber strips",
        "The preview frames above the player's progress bar.",
        SPRITE,
        DerivativeKind.SPRITE,
        VerdictProduct.SPRITES,
    ),
)


async def picture_lacking_among(
    content: ContentStore, asset_ids: Sequence[str], *, picture: Picture, anywhere: WantedAnywhere
) -> set[str]:
    if not await anywhere(picture.job_type):
        return set()
    return await content.lacking_derivative(picture.kind, asset_ids)


async def picture_lack(*, picture: Picture, anywhere: WantedAnywhere) -> Lack | None:
    if not await anywhere(picture.job_type):
        return None
    return lacks_derivative([picture.kind])


async def picture_switched_on(*, picture: Picture, allowed: ShouldGenerate) -> bool:
    return await allowed(picture.job_type, None)


async def _loop_stills_again(context: JobContext, asset_id: str) -> None:
    for at_ms in await context.content.stills_owed_again(asset_id):
        await context.queue.enqueue(
            LOOP_THUMBNAIL, {"asset_id": asset_id, "at_ms": at_ms}, dedupe=True
        )


async def build_picture(
    context: JobContext,
    *,
    picture: Picture,
    settings: Settings,
    hardware: HardwareReport,
    allowed: ShouldGenerate,
    chosen_shape: ChosenShape | None = None,
    accelerator: Accelerator | None = None,
) -> None:
    asset_id = _asset_id(context)
    again = context.payload.get(AGAIN) is True

    async def one(context: JobContext) -> None:
        if not await allowed(picture.job_type, asset_id):
            return
        await context.content.take_shown_size(asset_id)
        if picture.job_type == THUMBNAIL:
            await _loop_stills_again(context, asset_id)
        if not again and not await context.content.lacking_derivative(picture.kind, [asset_id]):
            return
        if picture.job_type == THUMBNAIL:
            await thumbnail(context, settings=settings, hardware=hardware, should_generate=allowed)
        elif picture.job_type == PREVIEW:
            await preview(
                context,
                settings=settings,
                hardware=hardware,
                chosen_shape=chosen_shape,
                accelerator=accelerator,
            )
        else:
            await sprite(context, settings=settings, hardware=hardware)

    await recording_verdicts(one, picture.verdict)(context)
