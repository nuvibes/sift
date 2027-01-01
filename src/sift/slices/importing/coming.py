# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.jobs import JobQueue, registered_urgency
from sift.kernel.jobs.quiet_hours import AT_NOW

ARRIVED = "arrived"

Wants = Callable[[str, str], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class Coming:
    files: frozenset[str]
    pulled: frozenset[str]
    adopted: frozenset[str] = frozenset()
    weighs: Mapping[str, int] = field(default_factory=dict)


async def _about(payload: Mapping[str, object], key: str, wants: Wants | None) -> bool:
    products = payload.get("products")
    if isinstance(products, list):
        return key in products
    if payload.get(ARRIVED):
        return wants is not None and await wants(str(payload.get("asset_id")), key)
    return True


def files_with(rows: Sequence[Mapping[str, Any]], key: str) -> set[str]:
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
    ceiling = registered_urgency(job_type)
    urgency = max(priority, ceiling) if ceiling is not None else priority
    timing = at if at is not None else (AT_NOW if requested_by is not None else None)
    return (
        int(row["priority"]) > urgency
        or (requested_by is not None and row["requested_by"] is None)
        or (timing == AT_NOW and (row["timing"] != AT_NOW or row["run_after"] is not None))
    )
