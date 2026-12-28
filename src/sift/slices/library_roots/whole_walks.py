# SPDX-License-Identifier: AGPL-3.0-or-later
"""One walk of a whole library folder at a time: a second waits until the first has ended."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine, Mapping
from functools import wraps
from typing import Any, Concatenate

from sift.kernel.jobs import JobContext
from sift.kernel.log import get_logger
from sift.slices.library_roots import walking

log = get_logger(__name__)

#: The scan walking each whole library folder now, by its root. In memory: a restart ends them all.
_WALKING: dict[str, str] = {}

#: The scans put back behind each of those, by the root: told as soon as it ends.
_BEHIND: dict[str, set[str]] = {}


def walked_by(root_id: str) -> str | None:
    """The scan that has begun walking this whole library folder and not ended, or None. Not the
    row's state: a scan claimed and put back for another one has listed nothing."""
    return _WALKING.get(root_id)


def _whole_root(payload: Mapping[str, object]) -> str | None:
    """The root a scan walks whole; None for one of a folder inside it or of named files."""
    root_id = payload.get("root_id")
    if not isinstance(root_id, str) or "folder_id" in payload or "paths" in payload:
        return None
    return root_id


def one_at_a_time[**P](
    scan: Callable[Concatenate[JobContext, P], Awaitable[None]],
) -> Callable[Concatenate[JobContext, P], Coroutine[Any, Any, None]]:
    """Put a scan of a whole library folder back in the line while another walks that folder."""

    @wraps(scan)
    async def alone(context: JobContext, /, *args: P.args, **kwargs: P.kwargs) -> None:
        root_id = _whole_root(context.payload)
        if root_id is None:
            await scan(context, *args, **kwargs)
            return
        # No await between the look and the claim, so two that start together cannot both walk.
        if root_id in _WALKING:
            log.info("library.scan_waits", root_id=root_id, behind=_WALKING[root_id])
            _BEHIND.setdefault(root_id, set()).add(context.job.id)
            raise walking.AnotherScanRunning(retry_in=walking.ANOTHER_SCAN_WAIT)
        _WALKING[root_id] = context.job.id
        try:
            await scan(context, *args, **kwargs)
        finally:
            del _WALKING[root_id]
            for waiting in _BEHIND.pop(root_id, ()):
                await context.queue.end_wait(waiting)

    return alone
