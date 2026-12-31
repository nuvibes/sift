# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scan, as a background job: once an import's fingerprints are written, and on demand. A near
duplicate is imported and then flagged, since a fingerprint does not exist at arrival."""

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

#: The passes that write what a scan compares: while any has work left, the import is in flight.
WRITERS = (Family.SCAN, Family.GENERATE, Family.FINGERPRINT)

NONE_FOUND = "Sift didn't find any new duplicates."
WAITING_FOR_FILES = "Waiting for Sift to finish importing files."

#: The longest a scan is put off for passes still running.
POSTPONED_LONGEST_SECONDS = 60 * 60


@dataclass
class _Held:
    compared: int | None = None
    postponed_since: float | None = None


_HELD: WeakKeyDictionary[DedupService, _Held] = WeakKeyDictionary()


async def dedup_scan(
    context: JobContext, *, service: DedupService, clock: Callable[[], float] = time.monotonic
) -> Ended | None:
    """File the pairs worth asking about. A settle waits for the passes still writing
    fingerprints, compares nothing over none changed since the last scan, and otherwise compares
    the files that changed; a press always compares the whole library."""
    held = _HELD.setdefault(service, _Held())
    pressed = context.job.requested_by is not None
    if not pressed and await _postponed(context, held, clock):
        raise JobHeld(WAITING_FOR_FILES, retry_in=BATCH_SETTLE_SECONDS, one_waits=True)
    held.postponed_since = None
    # Before the skip: where a trigger is gone it is put back and the count moved, so a count
    # nobody keeps never stands for "nothing changed".
    changes = await service.fingerprint_changes()
    if not pressed and changes == held.compared:
        log.info("dedup.unchanged", changes=changes)
        return Ended(Ending.NOTHING_TO_DO, NONE_FOUND)
    filed = await service.scan(whole=pressed)
    held.compared = changes
    # The run's own sentence: the Tasks row and Organize's Duplicates bar say it as the last run.
    await context.set_note(NONE_FOUND if filed == 0 else f"Found {filed:,} new pairs to review.")
    await context.set_progress(1.0)
    log.info("dedup.scan.finished", filed=filed)
    return None


async def _postponed(context: JobContext, held: _Held, clock: Callable[[], float]) -> bool:
    """Whether this settle waits for the passes still writing."""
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
        # One at a time: a second copy beside it repeats the same whole-library work.
        alone=True,
        # And one urgency, which `alone` needs: asked by a settle and by the button, two urgencies
        # would be two rows (a collapse joins only equal requests) and the library compared twice.
        # Background, so the press collapses onto the settle's row.
        urgency=BACKGROUND_PRIORITY,
    )
