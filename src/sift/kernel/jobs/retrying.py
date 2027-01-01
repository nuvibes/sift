# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import errno
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
from collections.abc import Awaitable, Callable

from sift.kernel.jobs.queue_rows import Job, JobHeld
from sift.kernel.log import get_logger

log = get_logger(__name__)

FIRST_WAIT = 30.0
LONGEST_WAIT = 600.0

ROOM_WAIT = 600.0

_BACKS_OFF: set[str] = set()

# quirk: Windows says a full disk as error 112, or 39 for a full handle, where other systems say ENOSPC
_FULL_DISK_WINERRORS = frozenset({39, 112})

_FULL_DISK_SAID = ("no space left on device", "not enough space on the disk", "disk is full")


class WaitingForSpace(JobHeld):
    def __init__(self, message: str, *, retry_in: float = ROOM_WAIT) -> None:
        super().__init__(message, retry_in=retry_in)


def backs_off(job_type: str) -> None:
    _BACKS_OFF.add(job_type)


def is_disk_full(error: BaseException) -> bool:
    seen: BaseException | None = error
    for _ in range(8):
        if seen is None:
            return False
        if isinstance(seen, OSError) and (
            seen.errno == errno.ENOSPC or getattr(seen, "winerror", None) in _FULL_DISK_WINERRORS
        ):
            return True
        if any(said in str(seen).lower() for said in _FULL_DISK_SAID):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


def cannot_change(error: BaseException) -> bool:
    from sift.kernel.media_refusals import refused_for_good
    from sift.kernel.subprocess import says_launcher

    return refused_for_good(str(error)) or says_launcher(error)


def written_for_a_person(error: BaseException) -> bool:
    from sift.kernel.subprocess import says_launcher

    return getattr(error, "for_a_person", False) is True or says_launcher(error)


def is_database_busy(error: BaseException) -> bool:
    said = str(error)
    return isinstance(error, sqlite3.OperationalError) and ("locked" in said or "busy" in said)


SETTLE_PATIENCE_SECONDS = 60.0


async def through_a_busy_database[T](
    job: Job, write: Callable[[], Awaitable[T]], *, stopping: Callable[[], bool] = lambda: True
) -> T:
    began, pause = time.monotonic(), 0.25
    while True:
        try:
            return await write()
        except Exception as error:
            if not (is_database_busy(error) or is_disk_full(error)):
                raise
            if time.monotonic() - began >= SETTLE_PATIENCE_SECONDS and stopping():
                raise
        log.info("job.settle_waited", job_id=job.id, seconds=round(time.monotonic() - began, 2))
        await asyncio.sleep(pause)
        pause = min(pause * 2, 8.0)


def _waits(error: BaseException) -> bool:
    from sift.kernel.content.hashing import FileStillChanging
    from sift.kernel.media_card import FFmpegError
    from sift.kernel.subprocess import SubprocessError

    if isinstance(error, (SubprocessError, FFmpegError, FileStillChanging)):
        return True
    if isinstance(error, sqlite3.OperationalError):
        said = str(error)
        return "locked" in said or "busy" in said or "disk" in said
    return isinstance(error, OSError)


def backoff(job_type: str, attempts: int, error: BaseException | None = None) -> float | None:
    if error is not None and is_disk_full(error):
        return LONGEST_WAIT
    if job_type not in _BACKS_OFF and (error is None or not _waits(error)):
        return None
    return min(FIRST_WAIT * 2.0 ** max(0, attempts - 1), LONGEST_WAIT)
