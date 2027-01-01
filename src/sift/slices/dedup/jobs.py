# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    Ended,
    Ending,
    Family,
    JobContext,
    JobHeld,
    register_handler,
    registered_families,
)
from sift.kernel.jobs.tuning import BATCH_SETTLE_SECONDS
from sift.kernel.log import get_logger
from sift.slices.dedup.service import DedupService

log = get_logger(__name__)

DEDUP_SCAN = "dedup_scan"

WRITERS = (Family.SCAN, Family.GENERATE, Family.FINGERPRINT)

NONE_FOUND = "Sift didn't find any new duplicates."
WAITING_FOR_FILES = "Waiting for Sift to finish importing files."

POSTPONED_LONGEST_SECONDS = 60 * 60


@dataclass
class _Held:
    compared: int | None = None
    postponed_since: float | None = None


_HELD: WeakKeyDictionary[DedupService, _Held] = WeakKeyDictionary()


async def dedup_scan(
    context: JobContext, *, service: DedupService, clock: Callable[[], float] = time.monotonic
) -> Ended | None:
    held = _HELD.setdefault(service, _Held())
    pressed = context.job.requested_by is not None
    if not pressed and await _postponed(context, held, clock):
        raise JobHeld(WAITING_FOR_FILES, retry_in=BATCH_SETTLE_SECONDS, one_waits=True)
    held.postponed_since = None
    changes = await service.fingerprint_changes()
    if not pressed and changes == held.compared:
        log.info("dedup.unchanged", changes=changes)
        return Ended(Ending.NOTHING_TO_DO, NONE_FOUND)
    filed = await service.scan(whole=pressed)
    held.compared = changes
    await context.set_note(NONE_FOUND if filed == 0 else f"Found {filed:,} new pairs to review.")
    await context.set_progress(1.0)
    log.info("dedup.scan.finished", filed=filed)
    return None


async def _postponed(context: JobContext, held: _Held, clock: Callable[[], float]) -> bool:
    writers = [kind for kind, family in registered_families().items() if family in WRITERS]
    if not await context.queue.outstanding(*writers):
        return False
    now = clock()
    if held.postponed_since is None:
        held.postponed_since = now
    elif now - held.postponed_since >= POSTPONED_LONGEST_SECONDS:
        return False
    log.info("dedup.postponed", waited_s=round(now - held.postponed_since))
    return True


def register_handlers(*, service: DedupService) -> None:
    register_handler(
        DEDUP_SCAN,
        lambda context: dedup_scan(context, service=service),
        name="Find duplicate files",
        alone=True,
        urgency=BACKGROUND_PRIORITY,
    )
