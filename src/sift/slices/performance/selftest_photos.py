# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from pathlib import Path

from sift.kernel.log import get_logger
from sift.slices.performance.budget import Deadline
from sift.slices.performance.selftest_figures import StorageCurve, StorageLevel
from sift.slices.performance.selftest_reads import InArchive, StorageToMeasure, Walked

log = get_logger("sift.slices.performance.selftest")

ReadLevel = Callable[..., Awaitable[StorageLevel]]


async def photos_measured(
    curve: StorageCurve,
    walked: Walked,
    width: int,
    run_level: ReadLevel,
    one: StorageToMeasure,
    deadline: Deadline,
) -> StorageCurve:
    photos = walked.small
    archived = [photo for photo in photos if isinstance(photo, InArchive)]
    check = archived[: len(archived) // 2] if width > 1 and len(archived) >= 4 else []
    rest = [photo for photo in photos if photo not in check]
    curve = replace(
        curve,
        small=await small_read(rest, width, run_level, one, deadline),
        archived_share=walked.archived_share,
    )
    return replace(curve, archives_at=await archives_hold(check, width, run_level, deadline))


async def small_read(
    files: Sequence[Path | InArchive],
    at_once: int,
    run_level: Callable[..., Awaitable[StorageLevel]],
    one: StorageToMeasure,
    deadline: Deadline,
) -> StorageLevel | None:
    if not files:
        return None
    level = await deadline.within(run_level(list(files), at_once=at_once, salt=0, whole=True))
    if level is not None:
        log.info("performance.selftest.storage_small", storage=one.storage, **level.as_dict())
    return level


async def archives_hold(
    photos: Sequence[InArchive],
    width: int,
    run_level: Callable[..., Awaitable[StorageLevel]],
    deadline: Deadline,
) -> tuple[int, float, int, float] | None:
    if not photos:
        return None
    half = max(1, width // 2)
    middle = len(photos) // 2
    wide = await deadline.within(
        run_level(list(photos[:middle]), at_once=width, salt=0, whole=True)
    )
    narrow = await deadline.within(
        run_level(list(photos[middle:]), at_once=half, salt=0, whole=True)
    )
    if wide is None or narrow is None:
        return None
    return (width, wide.files_per_second, half, narrow.files_per_second)
