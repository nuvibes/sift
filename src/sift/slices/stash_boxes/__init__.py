# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import WHEN_PRESS
from sift.kernel.jobs.schedules import PER_FILE, ScheduledTask, register_schedule
from sift.slices.stash_boxes.adapter import (
    DEFAULT_REQUESTS_PER_MINUTE,
    REFUSAL_BACKOFF_SECONDS,
    Box,
    SessionFactory,
    StashBoxAdapter,
    StashBoxRefused,
    StashBoxUnreachable,
)
from sift.slices.stash_boxes.enrich import AssetWriter, file_writer, filing_as
from sift.slices.stash_boxes.entities import (
    ENTITIES,
    EntityEnricher,
    StarterPictures,
)
from sift.slices.stash_boxes.jobs import (
    STASH_SCAN,
    STASH_SWEEP,
    ScanDeps,
    register_handlers,
    register_picture_handler,
    strategies_for,
)
from sift.slices.stash_boxes.known import KnownScene, link_known_scene
from sift.slices.stash_boxes.queue import LinkedQueue, StudioQueue, TaggerQueue, UndecidedQueue
from sift.slices.stash_boxes.reconcile import RECONCILER, Reconciler, ReconcileReceipts
from sift.slices.stash_boxes.router import router
from sift.slices.stash_boxes.schema import STASH_BOX_COMPONENT, STASH_BOX_VERSION
from sift.slices.stash_boxes.service import CACHE_DAYS, SERVICE, Answer, BoxView, StashBoxService
from sift.slices.stash_boxes.settings import (
    ASK_NEW_FILES_KEY,
    AUTO_APPLY_KEY,
    DURATION_KEY,
    ENRICHED,
    ENRICHING_OFF,
    SCAN_KEY,
    box_for,
)
from sift.slices.stash_boxes.studios import CreatorStudios

register_schedule(
    ScheduledTask(
        id="enrichment",
        title="Look up new files on stash-boxes",
        explain="Looks up new files on your stash-boxes after Sift creates their fingerprints.",
        job_type=STASH_SWEEP,
        needs_starter=True,
        when_default=WHEN_PRESS,
        set_in="stash-boxes",
        unit=PER_FILE,
        switch=SCAN_KEY,
    )
)

__all__ = [
    "ASK_NEW_FILES_KEY",
    "AUTO_APPLY_KEY",
    "CACHE_DAYS",
    "DEFAULT_REQUESTS_PER_MINUTE",
    "DURATION_KEY",
    "ENRICHED",
    "ENRICHING_OFF",
    "ENTITIES",
    "RECONCILER",
    "REFUSAL_BACKOFF_SECONDS",
    "SCAN_KEY",
    "SERVICE",
    "STASH_BOX_COMPONENT",
    "STASH_BOX_VERSION",
    "STASH_SCAN",
    "STASH_SWEEP",
    "Answer",
    "AssetWriter",
    "Box",
    "BoxView",
    "CreatorStudios",
    "EntityEnricher",
    "KnownScene",
    "LinkedQueue",
    "ReconcileReceipts",
    "Reconciler",
    "ScanDeps",
    "SessionFactory",
    "StarterPictures",
    "StashBoxAdapter",
    "StashBoxRefused",
    "StashBoxService",
    "StashBoxUnreachable",
    "StudioQueue",
    "TaggerQueue",
    "UndecidedQueue",
    "box_for",
    "file_writer",
    "filing_as",
    "link_known_scene",
    "register_handlers",
    "register_picture_handler",
    "router",
    "strategies_for",
]
