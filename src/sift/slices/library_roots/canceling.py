# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from sift.kernel.jobs import MAX_PAGE_SIZE, STOP_TO_CANCEL, JobQueue, JobState
from sift.kernel.jobs.queue_plans import PLAN_WRITE_BATCH
from sift.kernel.log import get_logger
from sift.slices.library_roots.taking_in import PROBE, Verdict

if TYPE_CHECKING:
    from sift.kernel.content import ContentStore
    from sift.kernel.jobs import JobContext
    from sift.kernel.seams import ReindexSeam
    from sift.slices.library_roots.scan_pass import _ScanPass

log = get_logger(__name__)

_ASKING: set[asyncio.Task[None]] = set()


async def ask_again_after_cancel(one: _ScanPass, error: BaseException) -> None:
    context = one.context
    if context.stopping() != STOP_TO_CANCEL:
        if isinstance(error, Exception):
            await one.hand_out()
            await one.index_arrivals()
        return
    owed = set(one.to_probe) | set(one.to_check)
    for seq in one.started:
        if not one.done[seq] and one.decided[seq][2] is Verdict.READ:
            location = await context.content.location_at(one.root_id, one.decided[seq][1])
            if location is not None:
                owed.add(location.asset_id)
                one.taken_in.append(location.asset_id)
    await one.index_arrivals()
    asked = await _probes_asked_again(context.queue, context.content, sorted(owed))
    log.info("library.scan_canceled", root_id=one.root_id, probes_asked=asked)


async def owed_after_a_cancel(
    queue: JobQueue, content: ContentStore, reindexer: ReindexSeam, job_id: str
) -> None:
    task = asyncio.ensure_future(_owed_from_the_rows(queue, content, reindexer, job_id))
    _ASKING.add(task)
    task.add_done_callback(_ASKING.discard)


async def asked() -> None:
    await asyncio.gather(*_ASKING)


async def _owed_from_the_rows(
    queue: JobQueue, content: ContentStore, reindexer: ReindexSeam, job_id: str
) -> None:
    job = await queue.get(job_id)
    if job is None or job.state is not JobState.CANCELED:
        return
    root_id = str(job.payload.get("root_id"))
    past_the_mark = await _taken_past_the_mark(queue, content, job_id, root_id)
    await reindexer.index_now(past_the_mark)
    owed = set(past_the_mark)
    offset = 0
    while True:
        page = await queue.list(
            parent_id=job_id, job_type=PROBE, limit=MAX_PAGE_SIZE, offset=offset
        )
        owed.update(str(one.payload["asset_id"]) for one in page.jobs)
        if len(page.jobs) < MAX_PAGE_SIZE:
            break
        offset += MAX_PAGE_SIZE
    asked = 0
    if not queue.called_off(PROBE):
        asked = await _probes_asked_again(queue, content, sorted(owed))
    steps, _ = await queue.plan_of(job_id)
    await queue.forget_plan(job_id, steps[-1].seq + 1 if steps else 0)
    log.info("library.scan_cancel_settled", root_id=root_id, probes_asked=asked)


async def owed_by_an_earlier_claim(
    context: JobContext, root_id: str, reindexer: ReindexSeam
) -> None:
    owed = await _taken_past_the_mark(context.queue, context.content, context.job.id, root_id)
    await reindexer.index_now(owed)
    asked = await _probes_asked_again(context.queue, context.content, sorted(set(owed)))
    log.info("library.scan_owed_handed_out", root_id=root_id, probes_asked=asked)


async def _taken_past_the_mark(
    queue: JobQueue, content: ContentStore, job_id: str, root_id: str
) -> list[str]:
    from sift.slices.library_roots.scan_pass import RECHECKED

    steps, settled = await queue.plan_of(job_id)
    taken: list[str] = []
    for step in steps:
        if settled <= step.seq < settled + RECHECKED and step.verdict == Verdict.READ:
            location = await content.location_at(root_id, step.rel_path)
            if location is not None:
                taken.append(location.asset_id)
    return taken


async def _probes_asked_again(queue: JobQueue, content: ContentStore, owed: list[str]) -> int:
    payloads: list[dict[str, object]] = []
    for at in range(0, len(owed), PLAN_WRITE_BATCH):
        page_of = owed[at : at + PLAN_WRITE_BATCH]
        unread = await content.unread_among(page_of)
        payloads += [{"asset_id": one, "scan_only": True} for one in page_of if one in unread]
    for at in range(0, len(payloads), PLAN_WRITE_BATCH):
        page = payloads[at : at + PLAN_WRITE_BATCH]
        await queue.enqueue_many(PROBE, page, dedupe=True, requested_by=None)
    return len(payloads)
