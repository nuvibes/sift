# SPDX-License-Identifier: AGPL-3.0-or-later
"""The work already coming for some files, and a press taking over the part still waiting.

Waiting work is pulled forward onto the press; running work is left alone; nothing is queued twice.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.jobs import JobQueue

#: The payload key of a file's task handed out as it landed: it names no products, and makes what
#: the import switches want for the file when it runs.
ARRIVED = "arrived"

#: Whether the import switches will make this product of this file when its landing task runs.
Wants = Callable[[str, str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class Coming:
    """Of the files asked about, which already have this work coming, and which were taken over."""

    files: frozenset[str]
    pulled: frozenset[str]


async def _about(payload: Mapping[str, object], key: str, wants: Wants | None) -> bool:
    """Whether a queued payload is this pass's work: one naming its products names this one.

    A landing task names none and asks the switches when it runs, so it is this work only where
    they want it made: a task run only when pressed would otherwise take the file and make nothing.
    """
    products = payload.get("products")
    if isinstance(products, list):
        return key in products
    if payload.get(ARRIVED):
        return wants is not None and await wants(str(payload.get("asset_id")), key)
    return True


async def take_over(
    queue: JobQueue,
    job_types: Sequence[str],
    asset_ids: Collection[str],
    key: str,
    *,
    priority: int,
    requested_by: str | None,
    at: str | None = None,
    wants: Wants | None = None,
) -> Coming:
    """The work of `key` already coming for these files, its waiting part pulled forward."""
    wanted = set(asset_ids)
    files: set[str] = set()
    pulled: set[str] = set()
    for job_type in job_types:
        for payload in await queue.live_payloads(job_type):
            asset_id = str(payload.get("asset_id"))
            if asset_id in wanted and await _about(payload, key, wants):
                files.add(asset_id)
        waiting = [
            payload
            for payload in await queue.queued_payloads(job_type)
            if str(payload.get("asset_id")) in wanted and await _about(payload, key, wants)
        ]
        await queue.enqueue_many(
            job_type,
            waiting,
            priority=priority,
            dedupe=True,
            requested_by=requested_by,
            at=at,
        )
        pulled.update(str(payload.get("asset_id")) for payload in waiting)
    return Coming(files=frozenset(files), pulled=frozenset(pulled))
