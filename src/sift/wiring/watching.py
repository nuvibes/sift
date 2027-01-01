# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel.jobs import JobQueue
from sift.kernel.wiring import provide
from sift.slices import library_roots, settings_hub
from sift.wiring.built import Storage
from sift.wiring.catch_up import SCAN_TASK
from sift.wiring.tasks import starts_on_its_own


async def start_watching(
    app: FastAPI, store: Storage, queue: JobQueue, hub: settings_hub.SettingsService
) -> library_roots.LibraryWatcher:

    watcher = library_roots.LibraryWatcher(store.library, queue)
    provide(app, library_roots.WATCHER, watcher)
    await watch_as_scan_starts(watcher, hub)
    return watcher


async def watch_as_scan_starts(
    watcher: library_roots.LibraryWatcher, hub: settings_hub.SettingsService
) -> None:
    await watcher.follow(wanted=await starts_on_its_own(hub, SCAN_TASK))
