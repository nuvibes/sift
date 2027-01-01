# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine, Mapping
from functools import wraps
from typing import Any, Concatenate

from sift.kernel.jobs import JobContext
from sift.kernel.log import get_logger
from sift.slices.library_roots import walking

log = get_logger(__name__)

_WALKING: dict[str, str] = {}

_BEHIND: dict[str, set[str]] = {}


def walked_by(root_id: str) -> str | None:
    return _WALKING.get(root_id)


def _whole_root(payload: Mapping[str, object]) -> str | None:
    root_id = payload.get("root_id")
    if not isinstance(root_id, str) or "folder_id" in payload or "paths" in payload:
        return None
    return root_id


def one_at_a_time[**P](
    scan: Callable[Concatenate[JobContext, P], Awaitable[None]],
) -> Callable[Concatenate[JobContext, P], Coroutine[Any, Any, None]]:

    @wraps(scan)
    async def alone(context: JobContext, /, *args: P.args, **kwargs: P.kwargs) -> None:
        root_id = _whole_root(context.payload)
        if root_id is None:
            await scan(context, *args, **kwargs)
            return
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
