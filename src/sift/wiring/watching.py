# SPDX-License-Identifier: AGPL-3.0-or-later
"""Watched folders."""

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
    """Watched folders.

    Not a job, and that is the point: a watcher runs for as long as Sift does, and the workers are a
    small fixed number. One that never returns would keep a worker forever, so watching four
    folders on a four-worker box would mean nothing else ever ran. It sits beside the queue and puts
    scans into it instead.

    It watches nothing while Scan runs only when pressed: every scan it would queue is work nobody
    pressed. `watch_as_scan_starts` is asked again when that When is saved.
    """

    watcher = library_roots.LibraryWatcher(store.library, queue)
    provide(app, library_roots.WATCHER, watcher)
    await watch_as_scan_starts(watcher, hub)
    return watcher


async def watch_as_scan_starts(
    watcher: library_roots.LibraryWatcher, hub: settings_hub.SettingsService
) -> None:
    """Watch the library folders exactly while Scan starts on its own."""
    await watcher.follow(wanted=await starts_on_its_own(hub, SCAN_TASK))
