# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.tidy import Resources, survey_costly

TIDY_SURVEY = "tidy_survey"


async def survey(_context: JobContext, *, resources: Resources) -> None:
    await survey_costly(resources)


def register_handlers(*, database: Database, settings: Settings) -> None:
    resources = Resources(database=database, settings=settings)
    register_handler(
        TIDY_SURVEY,
        lambda context: survey(context, resources=resources),
        name="Counting leftover files",
        family=Family.OTHER,
    )
