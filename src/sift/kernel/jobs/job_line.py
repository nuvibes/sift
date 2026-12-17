# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a job's one line says of it: its failure as written down, and how long it waited."""

from __future__ import annotations

from sift.kernel.jobs.queue_rows import Job, JobFailedPermanently


def stored(error: BaseException) -> str:
    """How a failure is written down: a handler's own sentence as written, anything else under its
    kind's name, so a screen can tell the two apart (`failure_words.in_plain_words`)."""
    if isinstance(error, JobFailedPermanently):
        return str(error)
    return f"{type(error).__name__}: {error}"


def queued_s(job: Job) -> int | None:
    """Seconds from when the job could first be claimed to its claim."""
    if job.started_at is None:
        return None
    ready = max(job.created_at, job.run_after or 0)
    return max(0, job.started_at - ready)
