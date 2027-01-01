# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from sift.kernel.jobs.queue_rows import Job
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.content import ContentStore

log = get_logger(__name__)


class JobSubject(NamedTuple):
    media_type: str | None = None
    size_bytes: int | None = None
    duration_ms: int | None = None


async def subject_of(content: ContentStore | None, job: Job) -> JobSubject:
    asset_id = job.payload.get("asset_id")
    if not isinstance(asset_id, str) or content is None:
        return JobSubject()
    try:
        asset = await content.get(asset_id)
    except Exception:
        log.exception("ledger.subject_unread", job_id=job.id)
        return JobSubject()
    if asset is None:
        return JobSubject()
    kind = str(asset.media_type)
    return JobSubject(kind, asset.size_bytes, asset.duration_ms if kind == "video" else None)
