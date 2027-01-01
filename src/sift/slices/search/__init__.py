# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access.media_filters import Field
from sift.kernel.jobs import ScheduledTask, register_schedule
from sift.kernel.jobs.quiet_hours import WHEN_QUIET
from sift.kernel.settings_registry import register_setting
from sift.slices.search import jobs, router, schema
from sift.slices.search.filters import (
    ENTITY_FIELDS,
    Caret,
    FilterCompiler,
    Query,
    Term,
    parse,
    token_prefix,
)
from sift.slices.search.jobs import (
    FTS_REINDEX,
    SEARCH_EVENTS_PRUNE,
    catch_up_if_behind,
    ensure_scheduled,
    register_handlers,
)
from sift.slices.search.reindex import Reindexer
from sift.slices.search.service import SERVICE, SearchService, Suggestion

register_setting(
    key=jobs.KEEP_DAYS_KEY,
    scope="app",
    default=jobs.DEFAULT_KEEP_DAYS,
    minimum=0,
    maximum=3650,
    unit="days",
    section="Privacy and Security",
    label="Keep search history for",
    automatic_label="Forever",
    disclosure=(
        "Insights uses your searches to show how you use Sift. Only you can see your searches, and they're never in Sift's log."
    ),
    help=(
        "Automatically delete your searches after this many days. Leave this empty to keep them."
    ),
)

register_schedule(
    ScheduledTask(
        id="search-records-prune",
        title="Delete old search history",
        explain="Deletes searches older than the limit in Settings > Privacy and Security.",
        setting_keys=(jobs.KEEP_DAYS_KEY,),
        job_type=SEARCH_EVENTS_PRUNE,
        when_default=WHEN_QUIET,
        every=lambda values: (
            jobs.PRUNE_EVERY_SECONDS
            if jobs.keep_days_from(values.get(jobs.KEEP_DAYS_KEY)) > 0
            else None
        ),
        set_in="privacy",
        records_runs=True,
        shown=False,
    )
)

__all__ = [
    "ENTITY_FIELDS",
    "FTS_REINDEX",
    "SEARCH_EVENTS_PRUNE",
    "SERVICE",
    "Caret",
    "Field",
    "FilterCompiler",
    "Query",
    "Reindexer",
    "SearchService",
    "Suggestion",
    "Term",
    "catch_up_if_behind",
    "ensure_scheduled",
    "jobs",
    "parse",
    "register_handlers",
    "router",
    "schema",
    "token_prefix",
]
