# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asking for a file's probe: what one is queued with, and which files are owed one."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from sift.kernel.content import VerdictProduct
from sift.kernel.jobs import JobContext

#: What `probe` is enqueued as: a slice does not import another slice; the fan-out test holds it.
PROBE = "probe"
#: A probe's payload field for a file this scan brought into the library.
NEW_FILE = "new"


#: Which of these files still lack something the library makes for a file as it is imported.
Unfinished = Callable[[Sequence[str]], Awaitable[set[str]]]

ASKED_TOGETHER = 500


async def finish_what_came_back(
    context: JobContext, read: Sequence[str], unfinished: Unfinished
) -> None:
    """Of these files Sift knew, those with no location but this scan's own came back with their
    folder: what is still to be made for one is made as for a new file."""
    began = context.job.started_at or context.job.created_at
    for start in range(0, len(read), ASKED_TOGETHER):
        placed = await context.content.locations_of(read[start : start + ASKED_TOGETHER])
        back = [
            asset_id
            for asset_id, here in placed.items()
            if here and all(one.first_seen_at >= began for one in here)
        ]
        for asset_id in sorted(await unfinished(back)) if back else ():
            await _probe_unless_already_coming(context, asset_id)


async def _probe_if_it_never_was(context: JobContext, *, root_id: str, rel_path: str) -> None:
    """An unchanged file is skipped on its location alone, so one whose probe was lost is asked for
    here, or every later pass would skip it."""
    location = await context.content.location_at(root_id, rel_path)
    if location is None:
        return
    # Seen present and unchanged: whatever a moment kept a feature from doing is not true now.
    # Read first: almost no file has one, and the delete is a turn of the writer.
    if any(one.transient for one in await context.content.verdicts_of(location.asset_id)):
        await context.content.forget_transient_verdicts(location.asset_id)
    asset = await context.content.get(location.asset_id)
    if asset is None or asset.probed_at is not None:
        return
    await _probe_unless_already_coming(context, asset.id)


def _probe_payload(context: JobContext, asset_id: str, *, new: bool = False) -> dict[str, object]:
    """What a probe is queued with. `scan_only`, from a pressed Scan, asks for the reading and
    nothing made from it. `new`: the file came in with this scan, and is counted where it is read."""
    payload: dict[str, object] = {"asset_id": asset_id}
    if context.payload.get("scan_only"):
        payload["scan_only"] = True
    if new:
        payload[NEW_FILE] = True
    return payload


async def _probe_unless_already_coming(context: JobContext, asset_id: str) -> None:
    """Queue a probe for an asset that has none recorded, unless one is waiting or running, or its
    probe gave up on it for good. `dedupe` too: two scans can race past the check."""
    given_up = await context.content.verdict_of(asset_id, VerdictProduct.PROBE)
    if given_up is not None and not given_up.transient:
        return
    # Every shape one is queued in, because `is_live` matches the payload exactly.
    for shape in (
        {"asset_id": asset_id, **scan_only, **new}
        for scan_only in ({}, {"scan_only": True})
        for new in ({}, {NEW_FILE: True})
    ):
        if await context.queue.is_live(PROBE, shape):
            return
    await context.enqueue_child(
        PROBE, _probe_payload(context, asset_id), dedupe=True, priority=context.hands_out_at
    )
