# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from sift.kernel.content import VerdictProduct
from sift.kernel.jobs import JobContext

PROBE = "probe"
NEW_FILE = "new"


Unfinished = Callable[[Sequence[str]], Awaitable[set[str]]]

ASKED_TOGETHER = 500


async def finish_what_came_back(
    context: JobContext, read: Sequence[str], unfinished: Unfinished
) -> None:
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
    location = await context.content.location_at(root_id, rel_path)
    if location is None:
        return
    if any(one.transient for one in await context.content.verdicts_of(location.asset_id)):
        await context.content.forget_transient_verdicts(location.asset_id)
    asset = await context.content.get(location.asset_id)
    if asset is None or asset.probed_at is not None:
        return
    await _probe_unless_already_coming(context, asset.id)


def _probe_payload(context: JobContext, asset_id: str, *, new: bool = False) -> dict[str, object]:
    payload: dict[str, object] = {"asset_id": asset_id}
    if context.payload.get("scan_only"):
        payload["scan_only"] = True
    if new:
        payload[NEW_FILE] = True
    return payload


async def _probe_unless_already_coming(context: JobContext, asset_id: str) -> None:
    given_up = await context.content.verdict_of(asset_id, VerdictProduct.PROBE)
    if given_up is not None and not given_up.transient:
        return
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
