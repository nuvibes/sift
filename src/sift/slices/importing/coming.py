# SPDX-License-Identifier: AGPL-3.0-or-later
"""The work already coming for some files, and a press taking over the part still waiting.

Waiting work is pulled forward onto the press; running work is left alone; nothing is queued twice.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.jobs import JobQueue, registered_urgency
from sift.kernel.jobs.quiet_hours import AT_NOW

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
    #: Of those pulled, the ones another run or a landing file had queued, now steps of the run
    #: that pulled them (`into`): its work, met again by a later walk as its own.
    adopted: frozenset[str] = frozenset()
    #: Per product, how many of the rows taken over make it: the weight the run takes on, each
    #: row once however many of its products the page asks about.
    weighs: Mapping[str, int] = field(default_factory=dict)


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


def files_with(rows: Sequence[Mapping[str, Any]], key: str) -> set[str]:
    """The files these rows are `key`'s work for. A landing task counts as every product's: it is
    asked about only where the switches want the product, as the task will ask."""
    found = set()
    for row in rows:
        products = row["payload"].get("products")
        if not isinstance(products, list) or key in products:
            found.add(str(row["payload"].get("asset_id")))
    return found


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
    live: Sequence[Mapping[str, Any]] | None = None,
    into: str | None = None,
) -> Coming:
    """The work of `key` already coming for these files, its waiting part pulled forward.

    `live` is `JobQueue.live_for` already read for these files and kinds, so a page asking for
    several products reads the queue once. A waiting row the pull would leave as it is (as
    urgent, as named, as timed) is counted as pulled and not written again, unless `into` (the
    job of a run) takes another family's row over as its own step (`JobQueue.enqueue_many`)."""
    wanted = set(asset_ids)
    rows = live if live is not None else await queue.live_for(job_types, list(wanted))
    files: set[str] = set()
    pulled: set[str] = set()
    adopted: set[str] = set()
    weighs: dict[str, int] = {}
    for job_type in job_types:
        waiting: list[Mapping[str, object]] = []
        for row in rows:
            payload = row["payload"]
            asset_id = str(payload.get("asset_id"))
            if row["type"] != job_type or asset_id not in wanted:
                continue
            if not await _about(payload, key, wants):
                continue
            files.add(asset_id)
            if row["state"] != "queued":
                continue
            pulled.add(asset_id)
            changed = _changed_by_pull(row, job_type, priority, requested_by, at)
            if changed or (into is not None and not row.get("own")):
                waiting.append(payload)
        taken: list[str] = []
        placed = await queue.enqueue_many(
            job_type,
            waiting,
            priority=priority,
            dedupe=True,
            requested_by=requested_by,
            at=at,
            adopt_into=into,
            adopted=taken,
        )
        for job_id, payload in zip(placed, waiting, strict=True):
            if job_id not in taken:
                continue
            adopted.add(str(payload.get("asset_id")))
            made = payload.get("products")
            for product in made if isinstance(made, list) else [key]:
                weighs[str(product)] = weighs.get(str(product), 0) + 1
    return Coming(
        files=frozenset(files), pulled=frozenset(pulled), adopted=frozenset(adopted), weighs=weighs
    )


def _changed_by_pull(
    row: Mapping[str, Any], job_type: str, priority: int, requested_by: str | None, at: str | None
) -> bool:
    """Whether enqueueing this waiting row's payload again with `dedupe` would change it: the
    collapse's own three rules (`JobQueue._collapse_or_insert`), at the urgency the kind is held to."""
    ceiling = registered_urgency(job_type)
    urgency = max(priority, ceiling) if ceiling is not None else priority
    timing = at if at is not None else (AT_NOW if requested_by is not None else None)
    return (
        int(row["priority"]) > urgency
        or (requested_by is not None and row["requested_by"] is None)
        or (timing == AT_NOW and (row["timing"] != AT_NOW or row["run_after"] is not None))
    )
