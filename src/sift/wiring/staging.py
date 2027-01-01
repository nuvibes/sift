# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import wiring
from sift.kernel.config import Settings
from sift.kernel.jobs import JobQueue
from sift.kernel.wiring import provide
from sift.slices import capture, download
from sift.wiring.built import Storage


def build_capture(app: FastAPI, settings: Settings, store: Storage, queue: JobQueue) -> None:

    async def download_folder() -> str | None:
        options = wiring.part_of_app_or_none(app, download.SITE_OPTIONS)
        if options is None:
            return None
        return (await options.resolve(None)).dest_folder_id

    provide(
        app,
        capture.SERVICE,
        capture.CaptureService(
            store.library,
            queue,
            capture.CaptureService.staging_root(settings.data_dir),
            default_destination=download_folder,
        ),
    )
