# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs.quiet_hours import WHEN_WORK
from sift.kernel.jobs.schedules import PER_FILE, ScheduledTask, register_schedule
from sift.slices.importing import schema, tuning
from sift.slices.importing.jobs import (
    GENERATE,
    GENERATE_FILE,
    IDENTIFY,
    IDENTIFY_FILE,
    RUNS,
    register_handlers,
)
from sift.slices.importing.older import OLDER_FILES, OlderFiles, register_older_files
from sift.slices.importing.older import ask as ask_for_older_files
from sift.slices.importing.products import (
    PRODUCTS,
    FinishedFiles,
    Machine,
    OnePass,
    Product,
    ProductRegistry,
    Reading,
    files_lacking,
    lacking_by_kind,
    unfinished_among,
)
from sift.slices.importing.router import JOBS_AT_ONCE, files_router, router, start_runs
from sift.slices.importing.service import SERVICE, ImportPolicy
from sift.slices.importing.store import ROOT_PREFS, CalledOff, RootPreferences, copy_answers

SECTION = "Importing"

SCAN_KEY = "importing.scan"


GENERATE_KEY = "importing.generate"


IDENTIFY_KEY = "importing.identify"


register_schedule(
    ScheduledTask(
        id="generate",
        title="Generate",
        explain=(
            "Generates thumbnails, hover previews and scrubber strips for new files "
            "and files that don't have any yet."
        ),
        job_type=GENERATE,
        needs_starter=True,
        when_default=WHEN_WORK,
        set_in="importing",
        press="Generate now",
        unit=PER_FILE,
    )
)

IDENTIFY_READS: tuple[str, ...] = ("faces", "smart-search", "watermarks")
register_schedule(
    ScheduledTask(
        id="identify",
        title="Identify",
        explain="Runs facial recognition, Smart Search and watermark recognition on your files.",
        job_type=IDENTIFY,
        needs_starter=True,
        reads=IDENTIFY_READS,
        set_in="importing",
        press="Identify now",
        unit=PER_FILE,
    )
)

__all__ = [
    "GENERATE",
    "GENERATE_FILE",
    "GENERATE_KEY",
    "IDENTIFY",
    "IDENTIFY_FILE",
    "IDENTIFY_KEY",
    "IDENTIFY_READS",
    "JOBS_AT_ONCE",
    "OLDER_FILES",
    "PRODUCTS",
    "ROOT_PREFS",
    "RUNS",
    "SCAN_KEY",
    "SECTION",
    "SERVICE",
    "CalledOff",
    "FinishedFiles",
    "ImportPolicy",
    "Machine",
    "OlderFiles",
    "OnePass",
    "Product",
    "ProductRegistry",
    "Reading",
    "RootPreferences",
    "ask_for_older_files",
    "copy_answers",
    "files_lacking",
    "files_router",
    "lacking_by_kind",
    "register_handlers",
    "register_older_files",
    "router",
    "schema",
    "start_runs",
    "tuning",
    "unfinished_among",
]
