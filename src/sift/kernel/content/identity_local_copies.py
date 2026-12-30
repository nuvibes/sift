# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copies of files kept under the cache: filed at a take-in, spooled from a share, held to a budget."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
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
from sift.kernel.long_paths import listed, open_whole, plain_path, system_path
from sift.kernel.threads import in_turn

log = get_logger(__name__)

#: Which of these assets still have work queued or running: their local copies are kept for it.
_WORK_OWED = """
SELECT DISTINCT json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs
 WHERE state IN ('queued', 'running', 'blocked', 'paused')
   AND json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))
"""

#: How long a copy handed to a reader is never dropped, in seconds: longer than any job's read.
HANDED_OUT_SECONDS = 900.0

#: How long one answer to "which copies have work owed" stands, in seconds: it reads the queue.
OWED_ANSWER_SECONDS = 30.0

#: How far over its budget a cache may grow to keep copies whose work is still owed, as a multiple
#: of the budget, and never past a quarter of the disk's free space.
OWED_CEILING_TIMES = 8
OWED_CEILING_FREE_SHARE = 4

#: A cache folder a walk left with nothing it may drop is walked at most this often: at one
#: library's ceiling every new picture walked 10,000 copies again, 7.8 s a walk.
KEEP_WALK_EVERY_SECONDS = 60.0

#: Where a walk over budget leaves a cache folder, in percent of its budget: room before the next.
LOW_WATER_PERCENT = 90

#: The most of the copies' budget one spooled file may take, so the running tasks' files fit.
SPOOL_SHARE_OF_BUDGET = 16

#: How long a cache whose last walk dropped copies owed work files no new take-in copy, in
#: seconds: with the passes far behind, the copy would go before they reach it.
FULL_OF_OWED_SECONDS = 60.0

#: Each local copy handed out, and when (`time.monotonic`), for the whole process.
_HANDED_OUT: dict[Path, float] = {}


class LocalCopies(StoreCore):
    """The cache's local copies: where they are filed, and which are dropped to keep its budget."""

    #: Where a picture pulled out of an archive is put, under the cache.
    ARCHIVE_CACHE = "archives"

    #: The cap that keeps archives "indexed in place": without it the probe would leave a second
    #: copy of every picture.
    ARCHIVE_CACHE_BUDGET = 2 * 1024**3

    #: Where a file read from a share at its take-in is kept for the passes after it, under the
    #: cache: in flight, so a duplicate of the library leaves it out.
    LOCAL_COPIES = Path("incoming") / "copies"

    #: The local copies' cap for copies no work is owed, as the archives' is.
    LOCAL_COPIES_BUDGET = 2 * 1024**3

    async def tidy_incoming(self) -> int:
        """Remove the take-in's scratch folders a stopped process left under the cache, at start
        before any job runs; the kept copies beside them stay. How many were removed."""
        removed = await asyncio.to_thread(_tidy_scratch, self._settings.cache_dir / "incoming")
        if removed:
            log.info("content.scratch_tidied", folders=removed)
        return removed

    async def local_copy(self, asset_id: str) -> Path | None:
        """The copy of this asset kept in the cache, where one is: read from a share at its take-in,
        or a picture already pulled out of its archive."""
        cache = self._settings.cache_dir
        folders = (cache / self.LOCAL_COPIES / asset_id, cache / self.ARCHIVE_CACHE / asset_id)
        found = await asyncio.to_thread(_the_first_copy_in, folders)
        return None if found is None else _handed_out(found)

    async def with_a_local_copy(self, asset_ids: Sequence[str]) -> set[str]:
        """Those of these assets a job reads from the cache (`local_copy`), handing none out."""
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
        """File a copy just read from a share under its asset, for the passes after the take-in to
        read instead of the share; the scratch file is gone either way. A picture out of an archive
        goes where `_materialised` looks for it, so it is not pulled out again. None where the cache
        is full of copies owed work (`FULL_OF_OWED_SECONDS`): the passes read the share."""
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
        """The largest file the spool may copy now, in bytes: a sixteenth of the copies' budget,
        and never so much that the cache's disk keeps less free than the budget or a tenth of
        itself. 0 or less: no spool."""
        budget = self.LOCAL_COPIES_BUDGET
        cache = self._settings.cache_dir
        try:
            total, free = await asyncio.to_thread(_disk_of, cache)
        except OSError:
            return 0
        return min(budget // SPOOL_SHARE_OF_BUDGET, free - max(budget, total // 10))

    async def spooled(self, asset_id: str, path: Path) -> Path | None:
        """A file on a share copied into the cache in one sequential read, its storage's place held
        for that read only, and kept for every reader after it as a take-in's copy is (pinned while
        handed out). None where it could not be kept: the readers read the share. A failed read
        leaves nothing behind."""
        incoming = self._settings.cache_dir / "incoming"
        await asyncio.to_thread(os.makedirs, system_path(incoming), exist_ok=True)
        made = await asyncio.to_thread(tempfile.mkdtemp, prefix="spool-", dir=system_path(incoming))
        folder = Path(plain_path(made))
        scratch = folder / path.name
        try:
            written = await lanes.read_moving(path, lambda moved: _copy_bytes(path, scratch, moved))
            lanes.note_read(path, written)
            return await self.keep_local_copy(asset_id, scratch)
        finally:
            # Sift's own scratch folder under its cache, never a library file.
            await asyncio.to_thread(
                shutil.rmtree,  # nosemgrep: sift-no-file-removal-outside-delete-trash
                system_path(folder),
                True,
            )

    #: The last answer to which assets have work owed: when, what was asked, and what was owed.
    _owed_answer: tuple[float, frozenset[str], frozenset[str]] = (
        float("-inf"),
        frozenset(),
        frozenset(),
    )

    async def _work_owed(self, asset_ids: Iterable[str]) -> frozenset[str]:
        """Which of these assets still have work queued or running, asked of the queue at most once
        per `OWED_ANSWER_SECONDS`; an asset the last answer was not asked about counts as owed."""
        wanted = frozenset(asset_ids)
        at, asked, owed = self._owed_answer
        if time.monotonic() - at < OWED_ANSWER_SECONDS:
            return owed | (wanted - asked)
        rows = await self._db.fetch_all(_WORK_OWED, (json.dumps(sorted(wanted)),))
        owed = frozenset(str(row["asset_id"]) for row in rows)
        self._owed_answer = (time.monotonic(), wanted, owed)
        return owed

    #: Each cache folder as its last walk left it: when (`time.monotonic`), its bytes counted since
    #: (each copy filed adds its own), the bytes the walk left, and whether it left nothing free.
    _cache_walks: Mapping[str, tuple[float, int, int, bool]] = MappingProxyType({})

    #: Each cache folder whose last walk dropped copies owed work, when, and the take-in copies
    #: not kept since that walk.
    _full_of_owed: Mapping[str, float] = MappingProxyType({})
    _not_kept: Mapping[str, int] = MappingProxyType({})

    def _at_its_ceiling(self, name: str) -> bool:
        """Whether this cache folder's walk had to drop copies owed work, `FULL_OF_OWED_SECONDS` ago
        or less."""
        return time.monotonic() - self._full_of_owed.get(name, float("-inf")) < FULL_OF_OWED_SECONDS

    async def _keep(self, folder: Path | str, budget: int, keep: Path) -> None:
        """Hold a cache folder to its budget: never the copy just made, one handed out lately, or,
        up to a ceiling, one whose asset still has work owed (`_drop`). Walked only when the bytes
        counted since the last walk say it is over budget; a folder whose walk left nothing it may
        drop, at most once a minute while what is filed since stays under a budget more."""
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
        # Timed: at one library's ceiling this walk was most of a probe's unrecorded time.
        with timing_hook("content.cache_keep", folder=str(folder)):
            held = await asyncio.to_thread(_cached, directory)
            total = sum(size for _, size, _ in held)
            if total <= budget:
                self._cache_walks = {
                    **self._cache_walks,
                    name: (time.monotonic(), total, total, False),
                }
                return
            # Named in the thread: thousands of paths, and the loop is everybody's.
            owed = await self._work_owed(await in_turn(_assets_of, directory, held))
            ceiling = await asyncio.to_thread(_owed_ceiling, directory, budget)
            dropped, owed_dropped, freed, nothing_free = await asyncio.to_thread(
                _drop, directory, held, budget, keep, owed=owed, ceiling=ceiling
            )
            left = total - freed
            # Nothing free was left to drop: the next copies wait for the minute, not a walk each.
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


#: The prefixes of a take-in's own scratch folders under `incoming` (`tempfile.mkdtemp`'s).
_SCRATCH_PREFIXES = ("copy-", "archive-", "spool-")


def _tidy_scratch(incoming: Path) -> int:
    """Remove every take-in scratch folder directly under `incoming`. Blocking, for a thread."""
    try:
        found = [one for one, _entry in listed(incoming) if one.name.startswith(_SCRATCH_PREFIXES)]
    except OSError:
        return 0
    for folder in found:
        # Sift's own scratch under its cache, never a library file.
        shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
            system_path(folder), ignore_errors=True
        )
    return len(found)


#: How many notes of copies handed out are kept before the stale ones are let go.
_HANDED_OUT_NOTES = 10_000


#: The keeper reads the handed-out copies in a thread while the loop hands more out: one lock.
_HANDED_OUT_LOCK = threading.RLock()


def _handed_out(path: Path) -> Path:
    lanes.own_copy(path)
    with _HANDED_OUT_LOCK:
        _HANDED_OUT[path] = time.monotonic()
        if len(_HANDED_OUT) > _HANDED_OUT_NOTES:
            _lately_handed_out()
        return path


def _lately_handed_out() -> frozenset[Path]:
    """The copies handed out within `HANDED_OUT_SECONDS`; older notes are let go."""
    with _HANDED_OUT_LOCK:
        now = time.monotonic()
        for path in [one for one, at in _HANDED_OUT.items() if now - at >= HANDED_OUT_SECONDS]:
            del _HANDED_OUT[path]
        return frozenset(_HANDED_OUT)


def _the_copy_in(folder: Path) -> Path | None:
    """The one whole file in an asset's copy folder, or None. Blocking."""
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
    """The size and free bytes of the disk where `folder` is, or will be made. Blocking."""
    while not os.path.exists(system_path(folder)) and folder.parent != folder:
        folder = folder.parent
    usage = shutil.disk_usage(system_path(folder))
    return usage.total, usage.free


def _copy_bytes(source: Path, scratch: Path, moved: Callable[[], object]) -> int:
    """Copy a file's bytes in one pass, telling `moved` of each block; how many. Blocking."""
    with open_whole(source, "rb") as reading, open_whole(scratch, "wb") as writing:
        shutil.copyfileobj(_Telling(reading, moved), writing, 1 << 20)
        return writing.tell()


class _Telling:
    """A file being read, saying so before each block is asked for."""

    def __init__(self, reading: BinaryIO, moved: Callable[[], object]) -> None:
        self._reading = reading
        self._moved = moved

    def read(self, size: int = -1) -> bytes:
        self._moved()
        return self._reading.read(size)


def _let_go(scratch: Path) -> None:
    """Remove a scratch copy, where it is still there. Blocking."""
    with suppress(FileNotFoundError):
        os.unlink(system_path(scratch))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def _place_copy(scratch: Path, destination: Path) -> None:
    """Rename a scratch copy into its place; one already there is the same bytes, so it stays."""
    try:
        os.makedirs(system_path(destination.parent), exist_ok=True)
        if os.path.isfile(system_path(destination)):
            _let_go(scratch)
            return
        # The cache's own scratch file into its place, nobody's file.
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        os.replace(system_path(scratch), system_path(destination))
    except OSError:
        _let_go(scratch)
        raise


def _asset_of(directory: Path, path: Path) -> str:
    """The asset a cached copy is filed under: the folder named for it."""
    return path.parts[len(directory.parts)]


def _assets_of(directory: Path, held: list[tuple[float, int, Path]]) -> frozenset[str]:
    return frozenset(_asset_of(directory, path) for _, _, path in held)


def _owed_ceiling(directory: Path, budget: int) -> int:
    """How far the copies owed work may take a cache: `OWED_CEILING_TIMES` its budget, and never
    past a share of the disk's free space. Blocking."""
    try:
        free = shutil.disk_usage(system_path(directory)).free
    except OSError:  # pragma: no cover (the cache's disk went away)
        return budget
    return max(budget, min(budget * OWED_CEILING_TIMES, free // OWED_CEILING_FREE_SHARE))


def _cached(directory: Path) -> list[tuple[float, int, Path]]:
    """Every whole file under a cache folder, with when it was last read and its size. Blocking;
    `scandir` carries each entry's figures, so a folder of 10,000 copies is one pass, not two."""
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
                except OSError:  # pragma: no cover (it went away between listing and asking)
                    continue
        except OSError:  # pragma: no cover (the directory was removed under us)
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
    """Drop the least recently ACCESSED copies down to the low-water mark; blocking and
    best-effort. Never `keep`, which a caller is about to open. A copy handed out lately, or whose
    asset still has work owed, goes only while the folder is over `ceiling`, oldest first. How
    many went, how many of those were spared until then, the bytes freed, and whether the folder
    was still over budget once every free copy had gone."""
    total = sum(size for _, size, _ in held)
    lately = _lately_handed_out()
    others = [one for one in sorted(held) if one[2] != keep]
    spared = {one[2] for one in others if one[2] in lately or _asset_of(directory, one[2]) in owed}
    free = [one for one in others if one[2] not in spared]
    still = [one for one in others if one[2] in spared]
    dropped = owed_dropped = freed = 0
    nothing_free = False
    # Down to the low-water mark, so the next walk waits for a tenth of the budget to be filed.
    low = budget * LOW_WATER_PERCENT // 100
    for limit, pool in ((low, free), (budget if ceiling is None else ceiling, still)):
        # Judged from what the free copies left: over budget with none of them left to drop.
        nothing_free = nothing_free or (pool is still and total > budget)
        for _, size, path in pool:
            if total <= limit:
                break
            try:
                os.unlink(system_path(path))  # nosemgrep: sift-no-file-removal-outside-delete-trash
            except OSError:  # pragma: no cover (somebody else got there first)
                continue
            total -= size
            freed += size
            dropped += 1
            owed_dropped += pool is still
            # Its directory holds only this picture, so it goes too.
            with suppress(OSError):
                # nosemgrep: sift-no-file-removal-outside-delete-trash
                os.rmdir(system_path(path.parent))
    return dropped, owed_dropped, freed, nothing_free


def _size_of(path: Path) -> int:
    try:
        return os.stat(system_path(path)).st_size
    except OSError:  # pragma: no cover (gone between filing and asking)
        return 0


def _keep_under_budget(directory: Path, budget: int, keep: Path) -> None:
    """`_drop` with no work owed: the least recently read copies go until the folder fits."""
    _drop(directory, _cached(directory), budget, keep)
