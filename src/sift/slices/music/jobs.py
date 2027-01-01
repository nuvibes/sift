# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.config import Settings
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.slices.music.service import MusicService

log = get_logger(__name__)

AUDIO_FINGERPRINT = "audio_fingerprint"


async def fingerprint_one(
    context: JobContext, *, service: MusicService, settings: Settings
) -> None:
    await service.fingerprint(context, settings=settings)
    await context.set_progress(1.0)


def register_handlers(*, service: MusicService, settings: Settings) -> None:
    register_handler(
        AUDIO_FINGERPRINT,
        lambda context: fingerprint_one(context, service=service, settings=settings),
        name="Fingerprinting music",
        family=Family.FINGERPRINT,
        counts="files with a music fingerprint",
        by_itself=True,
    )
