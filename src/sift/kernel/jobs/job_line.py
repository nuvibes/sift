# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

from sift.kernel.jobs.queue_rows import Job
from sift.kernel.jobs.retrying import written_for_a_person
from sift.kernel.jobs.rollup import Pace, where_raised
from sift.kernel.log import JobCost


def stored(error: BaseException) -> str:
    if written_for_a_person(error):
        return str(error)
    return f"{type(error).__name__}: {error}"


def queued_s(job: Job) -> int | None:
    if job.started_at is None:
        return None
    ready = max(job.created_at, job.run_after or 0)
    return max(0, job.started_at - ready)


def summary(
    job: Job,
    cost: JobCost,
    outcome: str,
    worker_id: str,
    error: BaseException | None = None,
    *,
    pace: Pace,
) -> dict[str, Any]:
    asset_id = job.payload.get("asset_id")
    raised = {} if error is None else {"error": type(error).__name__, "where": where_raised(error)}
    return {
        "job_id": job.id,
        "job_type": job.type,
        "asset_id": asset_id if isinstance(asset_id, str) else None,
        "worker_id": worker_id,
        "attempt": job.attempts,
        "outcome": outcome,
        "claimed_at": job.started_at,
        "queued_s": queued_s(job),
        "workers": pace.workers,
        "cap": pace.cap,
        **raised,
        **cost.summary(),
    }
