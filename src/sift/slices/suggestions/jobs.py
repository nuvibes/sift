# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.log import get_logger
from sift.slices.suggestions.service import SuggestionService

log = get_logger(__name__)

SUGGESTION_SCAN = "suggestion_scan"


async def suggestion_scan(context: JobContext, *, service: SuggestionService) -> None:
    changed = await service.rebuild()
    await context.set_progress(1.0)
    log.info("suggestions.scan.finished", changed=changed)


def register_handlers(*, service: SuggestionService) -> None:
    register_handler(
        SUGGESTION_SCAN,
        lambda context: suggestion_scan(context, service=service),
        name="Suggest People from your folders",
        alone=True,
    )
