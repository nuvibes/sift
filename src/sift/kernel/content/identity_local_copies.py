# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import MappingProxyType
from typing import BinaryIO

from sift.kernel import lanes
from sift.kernel.archives import PART_SUFFIX
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import listed, open_whole, scratch_folder, system_path
from sift.kernel.threads import in_turn

log = get_logger(__name__)

_WORK_OWED = """
SELECT DISTINCT json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs
 WHERE state IN ('queued', 'running', 'blocked', 'paused')
   AND json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))
"""

HANDED_OUT_SECONDS = 900.0

OWED_ANSWER_SECONDS = 30.0

OWED_CEILING_TIMES = 8
OWED_CEILING_FREE_SHARE = 4

KEEP_WALK_EVERY_SECONDS = 60.0

LOW_WATER_PERCENT = 90

SPOOL_SHARE_OF_BUDGET = 16

FULL_OF_OWED_SECONDS = 60.0

_HANDED_OUT: dict[Path, float] = {}


class LocalCopies(StoreCore):
    ARCHIVE_CACHE = "archives"

    ARCHIVE_CACHE_BUDGET = 2 * 1024**3

    LOCAL_COPIES = Path("incoming") / "copies"

    LOCAL_COPIES_BUDGET = 2 * 1024**3

    async def tidy_incoming(self) -> int:
        removed = await asyncio.to_thread(_tidy_scratch, self._settings.cache_dir / "incoming")
        if removed:
            log.info("content.scratch_tidied", folders=removed)
        return removed

    async def local_copy(self, asset_id: str) -> Path | None:
        cache = self._settings.cache_dir
        folders = (cache / self.LOCAL_COPIES / asset_id, cache / self.ARCHIVE_CACHE / asset_id)
        found = await asyncio.to_thread(_the_first_copy_in, folders)
        return None if found is None else _handed_out(found)

    async def with_a_local_copy(self, asset_ids: Sequence[str]) -> set[str]:
        cache = self._settings.cache_dir

        def held() -> set[str]:
            return {
                one
                for one in asset_ids
                if _the_first_copy_in(
                    (cache / self.LOCAL_COPIES / one, cache / self.ARCHIVE_CACHE / one)
                )
                is not None
            }

        return await asyncio.to_thread(held)

    async def keep_local_copy(
        self, asset_id: str, scratch: Path, *, from_archive: bool = False
    ) -> Path | None:
        folder, budget = (
            (self.ARCHIVE_CACHE, self.ARCHIVE_CACHE_BUDGET)
            if from_archive
            else (self.LOCAL_COPIES, self.LOCAL_COPIES_BUDGET)
        )
        if self._at_its_ceiling(str(folder)):
            await asyncio.to_thread(_let_go, scratch)
            self._not_kept = {**self._not_kept, str(folder): self._not_kept.get(str(folder), 0) + 1}
            return None
        destination = self._settings.cache_dir / folder / asset_id / scratch.name
        await asyncio.to_thread(_place_copy, scratch, destination)
        _handed_out(destination)
        await self._keep(folder, budget, destination)
        return destination

    async def spool_room(self) -> int:
        budget = self.LOCAL_COPIES_BUDGET
        cache = self._settings.cache_dir
        try:
            total, free = await asyncio.to_thread(_disk_of, cache)
        except OSError:
            return 0
        return min(budget // SPOOL_SHARE_OF_BUDGET, free - max(budget, total // 10))

    async def spooled(self, asset_id: str, path: Path) -> Path | None:
        incoming = self._settings.cache_dir / "incoming"
        await asyncio.to_thread(os.makedirs, system_path(incoming), exist_ok=True)
        folder = await asyncio.to_thread(scratch_folder, incoming, "spool-")
        scratch = folder / path.name
        try:
            written = await lanes.read_moving(path, lambda moved: _copy_bytes(path, scratch, moved))
            lanes.note_read(path, written)
            return await self.keep_local_copy(asset_id, scratch)
        finally:
            await asyncio.to_thread(
                shutil.rmtree,  # nosemgrep: sift-no-file-removal-outside-delete-trash
                system_path(folder),
                True,
            )

    _owed_answer: tuple[float, frozenset[str], frozenset[str]] = (
        float("-inf"),
        frozenset(),
        frozenset(),
    )

    async def _work_owed(self, asset_ids: Iterable[str]) -> frozenset[str]:
        wanted = frozenset(asset_ids)
        at, asked, owed = self._owed_answer
        if time.monotonic() - at < OWED_ANSWER_SECONDS:
            return owed | (wanted - asked)
        rows = await self._db.fetch_all(_WORK_OWED, (json.dumps(sorted(wanted)),))
        owed = frozenset(str(row["asset_id"]) for row in rows)
        self._owed_answer = (time.monotonic(), wanted, owed)
        return owed

    _cache_walks: Mapping[str, tuple[float, int, int, bool]] = MappingProxyType({})

    _full_of_owed: Mapping[str, float] = MappingProxyType({})
    _not_kept: Mapping[str, int] = MappingProxyType({})

    def _at_its_ceiling(self, name: str) -> bool:
        return time.monotonic() - self._full_of_owed.get(name, float("-inf")) < FULL_OF_OWED_SECONDS

    async def _keep(self, folder: Path | str, budget: int, keep: Path) -> None:
        name = str(folder)
        walked_at, counted, left_then, stuck = self._cache_walks.get(
            name, (float("-inf"), None, 0, False)
        )
        if counted is not None:
            counted += await asyncio.to_thread(_size_of, keep)
            allowed = budget
            if stuck and time.monotonic() - walked_at < KEEP_WALK_EVERY_SECONDS:
                allowed = left_then + budget
            if counted <= allowed:
                self._cache_walks = {
                    **self._cache_walks,
                    name: (walked_at, counted, left_then, stuck),
                }
                return
        directory = self._settings.cache_dir / folder
        with timing_hook("content.cache_keep", folder=str(folder)):
            held = await asyncio.to_thread(_cached, directory)
            total = sum(size for _, size, _ in held)
            if total <= budget:
                self._cache_walks = {
                    **self._cache_walks,
                    name: (time.monotonic(), total, total, False),
                }
                return
            owed = await self._work_owed(await in_turn(_assets_of, directory, held))
            ceiling = await asyncio.to_thread(_owed_ceiling, directory, budget)
            dropped, owed_dropped, freed, nothing_free = await asyncio.to_thread(
                _drop, directory, held, budget, keep, owed=owed, ceiling=ceiling
            )
            left = total - freed
            stuck = nothing_free and (left > budget or owed_dropped > 0)
            self._cache_walks = {**self._cache_walks, name: (time.monotonic(), left, left, stuck)}
        full = {**self._full_of_owed}
        full.pop(name, None)
        if owed_dropped:
            full[name] = time.monotonic()
            log.warning(
                "content.cache_dropped_owed",
                cache=str(folder),
                dropped=dropped,
                owed=owed_dropped,
                ceiling_bytes=ceiling,
                not_kept=self._not_kept.get(name, 0),
            )
            self._not_kept = {key: n for key, n in self._not_kept.items() if key != name}
        self._full_of_owed = full


_SCRATCH_PREFIXES = ("copy-", "archive-", "spool-")


def _tidy_scratch(incoming: Path) -> int:
    try:
        found = [one for one, _entry in listed(incoming) if one.name.startswith(_SCRATCH_PREFIXES)]
    except OSError:
        return 0
    for folder in found:
        shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
            system_path(folder), ignore_errors=True
        )
    return len(found)


_HANDED_OUT_NOTES = 10_000


_HANDED_OUT_LOCK = threading.RLock()


def _handed_out(path: Path) -> Path:
    lanes.own_copy(path)
    with _HANDED_OUT_LOCK:
        _HANDED_OUT[path] = time.monotonic()
        if len(_HANDED_OUT) > _HANDED_OUT_NOTES:
            _lately_handed_out()
        return path


def _lately_handed_out() -> frozenset[Path]:
    with _HANDED_OUT_LOCK:
        now = time.monotonic()
        for path in [one for one, at in _HANDED_OUT.items() if now - at >= HANDED_OUT_SECONDS]:
            del _HANDED_OUT[path]
        return frozenset(_HANDED_OUT)


def _the_copy_in(folder: Path) -> Path | None:
    try:
        for path, entry in listed(folder):
            if entry.is_file() and not entry.name.endswith(PART_SUFFIX):
                return path
    except OSError:
        return None
    return None


def _the_first_copy_in(folders: Sequence[Path]) -> Path | None:
    return next((found for one in folders if (found := _the_copy_in(one)) is not None), None)


def _disk_of(folder: Path) -> tuple[int, int]:
    while not os.path.exists(system_path(folder)) and folder.parent != folder:
        folder = folder.parent
    usage = shutil.disk_usage(system_path(folder))
    return usage.total, usage.free


def _copy_bytes(source: Path, scratch: Path, moved: Callable[[], object]) -> int:
    with open_whole(source, "rb") as reading, open_whole(scratch, "wb") as writing:
        shutil.copyfileobj(_Telling(reading, moved), writing, 1 << 20)
        return writing.tell()


class _Telling:
    def __init__(self, reading: BinaryIO, moved: Callable[[], object]) -> None:
        self._reading = reading
        self._moved = moved

    def read(self, size: int = -1) -> bytes:
        self._moved()
        return self._reading.read(size)


def _let_go(scratch: Path) -> None:
    with suppress(FileNotFoundError):
        os.unlink(system_path(scratch))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def _place_copy(scratch: Path, destination: Path) -> None:
    try:
        os.makedirs(system_path(destination.parent), exist_ok=True)
        if os.path.isfile(system_path(destination)):
            _let_go(scratch)
            return
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.replace(system_path(scratch), system_path(destination))
    except OSError:
        _let_go(scratch)
        raise


def _asset_of(directory: Path, path: Path) -> str:
    return path.parts[len(directory.parts)]


def _assets_of(directory: Path, held: list[tuple[float, int, Path]]) -> frozenset[str]:
    return frozenset(_asset_of(directory, path) for _, _, path in held)


def _owed_ceiling(directory: Path, budget: int) -> int:
    try:
        free = shutil.disk_usage(system_path(directory)).free
    except OSError:  # pragma: no cover
        return budget
    return max(budget, min(budget * OWED_CEILING_TIMES, free // OWED_CEILING_FREE_SHARE))


def _cached(directory: Path) -> list[tuple[float, int, Path]]:
    held: list[tuple[float, int, Path]] = []
    pending = [directory]
    while pending:
        folder = pending.pop()
        try:
            for path, entry in listed(folder):
                try:
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(path)
                    elif entry.is_file(follow_symlinks=False) and not entry.name.endswith(
                        PART_SUFFIX
                    ):
                        stat = entry.stat(follow_symlinks=False)
                        held.append((stat.st_atime, stat.st_size, path))
                except OSError:  # pragma: no cover
                    continue
        except OSError:  # pragma: no cover
            continue
    return held


def _drop(
    directory: Path,
    held: list[tuple[float, int, Path]],
    budget: int,
    keep: Path,
    *,
    owed: frozenset[str] = frozenset(),
    ceiling: int | None = None,
) -> tuple[int, int, int, bool]:
    total = sum(size for _, size, _ in held)
    lately = _lately_handed_out()
    others = [one for one in sorted(held) if one[2] != keep]
    spared = {one[2] for one in others if one[2] in lately or _asset_of(directory, one[2]) in owed}
    free = [one for one in others if one[2] not in spared]
    still = [one for one in others if one[2] in spared]
    dropped = owed_dropped = freed = 0
    nothing_free = False
    low = budget * LOW_WATER_PERCENT // 100
    for limit, pool in ((low, free), (budget if ceiling is None else ceiling, still)):
        nothing_free = nothing_free or (pool is still and total > budget)
        for _, size, path in pool:
            if total <= limit:
                break
            try:
                os.unlink(system_path(path))  # nosemgrep: sift-no-file-removal-outside-delete-trash
            except OSError:  # pragma: no cover
                continue
            total -= size
            freed += size
            dropped += 1
            owed_dropped += pool is still
            with suppress(OSError):
                # nosemgrep: sift-no-file-removal-outside-delete-trash
                os.rmdir(system_path(path.parent))
    return dropped, owed_dropped, freed, nothing_free


def _size_of(path: Path) -> int:
    try:
        return os.stat(system_path(path)).st_size
    except OSError:  # pragma: no cover
        return 0


def _keep_under_budget(directory: Path, budget: int, keep: Path) -> None:
    _drop(directory, _cached(directory), budget, keep)
