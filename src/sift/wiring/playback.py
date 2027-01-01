# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobQueue
from sift.kernel.wiring import provide
from sift.slices import media_jobs, player, remote


def build_playback(
    app: FastAPI,
    settings: Settings,
    hardware: HardwareReport,
    queue: JobQueue,
    accelerator: media.Accelerator,
) -> player.SegmentCache:
    segment_cache = player.SegmentCache(
        settings.transcode_cache_dir, max_bytes=settings.transcode_cache_max_bytes
    )
    service = player.PlayerService(
        segment_cache,
        queue,
        settings=settings,
        accelerator=accelerator,
        device=media_jobs.ffmpeg.render_node(),
        cpu_count=hardware.cpu_count,
    )
    provide(app, player.SEGMENT_CACHE, segment_cache)
    provide(app, player.SERVICE, service)
    provide(app, remote.SCREENS, remote.Screens())
    player.register_handlers(service=service)
    return segment_cache
