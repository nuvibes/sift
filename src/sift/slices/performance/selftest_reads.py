# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import sys
import time
import zlib
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.lanes import MAX_READS_AT_ONCE
from sift.kernel.long_paths import system_path
from sift.slices.performance import uncached
from sift.slices.performance.clip import REPEATS

PHOTO_SUFFIXES = frozenset(
    suffix for media in ALLOWED_MEDIA if media.kind is Kind.IMAGE for suffix in media.extensions
)
VIDEO_SUFFIXES = frozenset(
    suffix for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO for suffix in media.extensions
)

ARCHIVES_LOOKED = 8


@dataclass(frozen=True)
class InArchive:
    archive: Path
    member: str
    size: int


WALK_ENTRIES = 4000
ENTRIES_PER_FOLDER = 400
WALK_SECONDS = 5.0


@dataclass(frozen=True)
class Seen:
    path: Path
    size: int
    suffix: str
    folder: str


def _entry(entry: os.DirEntry[str], folder: Path) -> Seen | Path | None:
    try:
        if entry.is_dir(follow_symlinks=False):
            return folder / entry.name
        if not entry.is_file(follow_symlinks=False):
            return None
        size = entry.stat(follow_symlinks=False).st_size
    except OSError:
        return None
    return Seen(folder / entry.name, size, Path(entry.name).suffix.lower(), str(folder))


def walk_folders(
    roots: Sequence[Path],
    *,
    entries: int = WALK_ENTRIES,
    per_folder: int = ENTRIES_PER_FOLDER,
    seconds: float = WALK_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    missed: list[Path] | None = None,
) -> tuple[list[Seen], int]:
    unread: list[Path] = [] if missed is None else missed
    seen: list[Seen] = []
    pending: deque[Path] = deque(roots)
    looked = 0
    ends = clock() + seconds
    while pending and looked < entries and clock() < ends:
        folder = pending.popleft()
        before = looked
        try:
            with os.scandir(system_path(folder)) as listing:
                for taken, entry in enumerate(listing):
                    if taken >= per_folder or looked >= entries:
                        break
                    looked += 1
                    found = _entry(entry, folder)
                    if isinstance(found, Seen):
                        seen.append(found)
                    elif found is not None:
                        pending.append(found)
        except OSError as error:
            if folder in roots or not isinstance(error, PermissionError):
                unread.append(folder)
            continue
        if looked == before and folder in roots:
            unread.append(folder)
    if looked < entries:
        unread.extend(pending)
    return seen, looked


def mirrored(files: Sequence[Seen], wanted: int) -> list[Path]:
    kinds: dict[tuple[str, int], list[Seen]] = defaultdict(list)
    for one in files:
        kinds[(one.suffix, one.size.bit_length())].append(one)
    ordered = sorted(kinds, key=lambda kind: (-len(kinds[kind]), kind))
    counts = _shares({kind: len(kinds[kind]) for kind in ordered}, wanted)
    placed: list[tuple[float, int, Path]] = []
    for rank, kind in enumerate(ordered):
        taken = _across_folders(kinds[kind], counts.get(kind, 0))
        placed += [((at + 0.5) / len(taken), rank, path) for at, path in enumerate(taken)]
    return [path for _, _, path in sorted(placed, key=lambda one: one[:2])]


def _shares(found: dict[tuple[str, int], int], wanted: int) -> dict[tuple[str, int], int]:
    total = sum(found.values())
    if wanted <= 0 or total == 0:
        return {}
    wanted = min(wanted, total)
    counts = dict.fromkeys(list(found)[:wanted], 1)
    left = wanted - len(counts)
    if left > 0:
        room = {kind: found[kind] - counts.get(kind, 0) for kind in found}
        open_total = sum(room.values())
        exact = {kind: left * room[kind] / open_total for kind in found if room[kind]}
        whole = {kind: int(share) for kind, share in exact.items()}
        short = left - sum(whole.values())
        by_remainder = sorted(exact, key=lambda kind: exact[kind] - whole[kind], reverse=True)
        for kind in by_remainder[:short]:
            whole[kind] += 1
        for kind, more in whole.items():
            counts[kind] = counts.get(kind, 0) + more
    return counts


def _across_folders(files: Sequence[Seen], count: int) -> list[Path]:
    folders: dict[str, list[Seen]] = defaultdict(list)
    for one in sorted(files, key=lambda one: zlib.crc32(str(one.path).encode())):
        folders[one.folder].append(one)
    queues = [deque(folders[name]) for name in sorted(folders)]
    taken: list[Path] = []
    while len(taken) < count and queues:
        for queue in list(queues):
            if len(taken) >= count:
                break
            taken.append(queue.popleft().path)
            if not queue:
                queues.remove(queue)
    return taken


SEEKS_PER_FILE = 6
BYTES_PER_SEEK = 1 << 20

SAMPLE_FLOOR_BYTES = 16 << 20

SMALL_FLOOR_BYTES = 64 << 10

STORAGE_LEVELS = tuple(1 << step for step in range(MAX_READS_AT_ONCE.bit_length()))

_SALTS = 2 * (len(STORAGE_LEVELS) + 1) * REPEATS

UNCACHED_ON_SHARES = sys.platform == "win32"

_STEP = 0.6180339887498949

NO_UNCACHED = (
    "Sift can only read this disk through the system's cache, so a measured speed would be wrong"
)


@dataclass(frozen=True)
class StorageToMeasure:
    storage: str
    label: str
    remote: bool
    roots: tuple[Path, ...]


OTHERS_FLOOR_BYTES = 1_000_000
OTHERS_SHARE = 0.05

SPAN_FLOOR_SECONDS = 0.5


def sift_reading(storage: str) -> tuple[int, int]:
    installed = lanes.installed()
    lane = (installed.readings() if installed is not None else {}).get(storage, {})
    active, nbytes = lane.get("active"), lane.get("bytes_read")
    return (active if isinstance(active, int) else 0, nbytes if isinstance(nbytes, int) else 0)


GIVE_UP_SECONDS = 20.0


class ReadByOthers(Exception):
    pass


class StorageQuiet:
    def __init__(
        self,
        storage: str,
        *,
        moved: Callable[[str], int | None] | None = None,
        ours: Callable[[str], tuple[int, int]] = sift_reading,
        count_ours: bool = True,
        give_up: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._storage = storage
        self._moved = moved
        self._ours = ours
        self._count_ours = count_ours
        self._give_up = give_up
        self._clock = clock
        self._taken = 0
        self._asked: float | None = None
        self.busy_seconds = 0.0
        self._last = self._read()

    def _read(self) -> tuple[float, int | None, int, int, int]:
        active, read_by_sift = self._ours(self._storage)
        moved = (self._moved or uncached.moved)(self._storage)
        return self._clock(), moved, read_by_sift, self._taken, active

    def took(self, nbytes: int) -> None:
        self._taken += nbytes

    def __call__(self) -> bool:
        now = self._read()
        busy = self._busy(self._last, now)
        self._last = now
        if self._give_up is not None:
            if busy and self._asked is not None:
                self.busy_seconds += now[0] - self._asked
            self._asked = now[0]
            if self.busy_seconds >= self._give_up:
                raise ReadByOthers
        return busy

    def _busy(
        self,
        last: tuple[float, int | None, int, int, int],
        now: tuple[float, int | None, int, int, int],
    ) -> bool:
        span = max(SPAN_FLOOR_SECONDS, now[0] - last[0])
        own = now[3] - last[3]
        sift = now[2] - last[2]
        others = sift if self._count_ours else 0
        if now[1] is not None and last[1] is not None:
            others = max(others, now[1] - last[1] - own - (0 if self._count_ours else sift))
        ours_reading = self._count_ours and now[4] > 0
        return ours_reading or others / span > max(OTHERS_FLOOR_BYTES, OTHERS_SHARE * own / span)


@dataclass(frozen=True)
class Walked:
    large: list[Path]
    small: Sequence[Path | InArchive]
    entries: int
    seconds: float
    archived_share: float | None = None
    whole: bool = True

    @property
    def listed_per_second(self) -> float | None:
        return self.entries / self.seconds if self.entries and self.seconds > 0 else None


def _places(size: int, salt: int) -> list[int]:
    span = max(1, size - BYTES_PER_SEEK)
    within = (salt * _STEP + 0.5 / _SALTS) % 1
    places = (
        int(((at + within) % SEEKS_PER_FILE) / SEEKS_PER_FILE * span)
        for at in range(SEEKS_PER_FILE)
    )
    return [place - place % uncached.ALIGN for place in places]


def _seek_and_read(path: Path, *, salt: int, uncached: bool = False) -> int:
    if uncached:
        return _read_uncached(path, salt)
    read = 0
    with open(system_path(path), "rb", buffering=0) as handle:
        for place in _places(os.fstat(handle.fileno()).st_size, salt):
            handle.seek(place)
            read += len(handle.read(BYTES_PER_SEEK))
    return read


def _read_uncached(path: Path, salt: int) -> int:
    return uncached.read(path, _places(os.stat(system_path(path)).st_size, salt), BYTES_PER_SEEK)


def _whole_uncached(path: Path) -> int:
    size = os.stat(system_path(path)).st_size
    return min(size, uncached.read(path, [0], -(-size // uncached.ALIGN) * uncached.ALIGN))


def _read_whole(path: Path, *, salt: int = 0, uncached: bool = False) -> int:
    del salt
    if uncached:
        return _whole_uncached(path)
    read = 0
    with open(system_path(path), "rb", buffering=0) as handle:
        while chunk := handle.read(BYTES_PER_SEEK):
            read += len(chunk)
    return read


def photos_in_archives(
    archives: Sequence[Seen], *, looked: int = ARCHIVES_LOOKED
) -> tuple[list[Seen], dict[Path, InArchive], float]:
    from sift.kernel.archives import ArchiveRefused, inspect

    seen: list[Seen] = []
    inside: dict[Path, InArchive] = {}
    counted: list[int] = []
    by_path = {one.path: one for one in archives}
    for path in mirrored(archives, looked):
        try:
            members = inspect(path, wanted=PHOTO_SUFFIXES)
        except ArchiveRefused:
            continue
        counted.append(len(members))
        for member in members:
            where = path / member.path
            suffix = Path(member.name).suffix.lower()
            seen.append(Seen(where, member.size_bytes, suffix, str(by_path[path].path)))
            inside[where] = InArchive(path, member.path, member.size_bytes)
    each = sum(counted) / len(counted) if counted else 0.0
    return seen, inside, each


def photo_sample(
    loose: Sequence[Seen], archives: Sequence[Seen], wanted: int
) -> tuple[list[Path | InArchive], float | None]:
    if not archives:
        return list(mirrored(loose, wanted)), None
    members, inside, each = photos_in_archives(archives)
    archived = each * len(archives)
    total = archived + len(loose)
    share = archived / total if total else 0.0
    from_archives = min(len(members), round(wanted * share))
    if members and share > 0 and from_archives == 0:
        from_archives = 1
    taken: list[Path | InArchive] = [inside[path] for path in mirrored(members, from_archives)]
    return [*mirrored(loose, wanted - len(taken)), *taken], share


def _pull_member(photo: InArchive) -> int:
    import tempfile

    from sift.kernel.archives import extract_member

    with tempfile.TemporaryDirectory(prefix="sift-selftest-") as folder:
        return extract_member(
            photo.archive,
            photo.member,
            Path(folder) / Path(photo.member).name,
            cache_dir=Path(folder),
        )


def read_photo(photo: Path | InArchive, *, salt: int, uncached: bool = False) -> int:
    if isinstance(photo, InArchive):
        from sift.kernel.archives import ArchiveRefused

        try:
            return _pull_member(photo)
        except ArchiveRefused as refused:
            raise OSError(str(refused)) from refused
    return _read_whole(photo, salt=salt, uncached=uncached)
