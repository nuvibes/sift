# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import WHEN_QUIET
from sift.kernel.jobs.schedules import ScheduledTask, register_schedule
from sift.kernel.settings_registry import register_setting
from sift.slices.library_roots import quarantine, schema
from sift.slices.library_roots.jobs import (
    LIBRARY_SCAN,
    PRUNE_EVERY_SECONDS,
    QUARANTINE_PRUNE,
    RECONCILE,
    SCAN,
    SCAN_COUNT,
    ArchiveSettled,
    queue_scan,
    register_handlers,
)
from sift.slices.library_roots.queue import QuarantineQueue, SkippedQueue
from sift.slices.library_roots.relocation_routes import location_router
from sift.slices.library_roots.router import router
from sift.slices.library_roots.service import SERVICE, LibraryService
from sift.slices.library_roots.watcher import WATCHER, LibraryWatcher

register_setting(
    key=quarantine.KEEP_DAYS_KEY,
    scope="app",
    default=quarantine.DEFAULT_KEEP_DAYS,
    minimum=0,
    maximum=3650,
    unit="days",
    section="Maintenance",
    label="Delete quarantined files after",
    automatic_label="Never",
    disclosure=(
        "Sift moves files it can't import, such as incomplete downloads, to a separate"
        " folder so you can review them. It keeps them until you set a number of days."
    ),
    help=(
        "Automatically delete quarantined files after this many days. Leave this empty to"
        " keep them."
    ),
)


register_schedule(
    ScheduledTask(
        id="scan",
        title="Scan",
        explain="Finds new, changed and deleted files in your library folders.",
        job_type=LIBRARY_SCAN,
        payload={"scan_only": True},
        set_in="importing",
        press="Scan now",
    )
)


register_schedule(
    ScheduledTask(
        id="quarantine-prune",
        title="Delete quarantined files",
        explain="Deletes quarantined files that are older than the number of days you set.",
        setting_keys=(quarantine.KEEP_DAYS_KEY,),
        job_type=QUARANTINE_PRUNE,
        when_default=WHEN_QUIET,
        every=lambda values: (
            PRUNE_EVERY_SECONDS
            if quarantine.keep_days_from(values.get(quarantine.KEEP_DAYS_KEY)) > 0
            else None
        ),
        set_in="maintenance",
        records_runs=True,
        shown=False,
    )
)


router.include_router(location_router)

__all__ = [
    "LIBRARY_SCAN",
    "QUARANTINE_PRUNE",
    "RECONCILE",
    "SCAN",
    "SCAN_COUNT",
    "SERVICE",
    "WATCHER",
    "ArchiveSettled",
    "LibraryService",
    "LibraryWatcher",
    "QuarantineQueue",
    "SkippedQueue",
    "quarantine",
    "queue_scan",
    "register_handlers",
    "router",
    "schema",
]
