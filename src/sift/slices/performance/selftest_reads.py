# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the self-test reads of a storage: a file's places, a seek, a whole read, the walk's sort."""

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

#: A photo, by its name: the small files read whole are photos, read as a scan opens one.
PHOTO_SUFFIXES = frozenset(
    suffix for media in ALLOWED_MEDIA if media.kind is Kind.IMAGE for suffix in media.extensions
)
#: A video, by its name: what the card's previews are built from.
VIDEO_SUFFIXES = frozenset(
    suffix for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO for suffix in media.extensions
)

#: Archives whose index is read for the photos inside them, chosen across the folders as the
#: sample is: enough to tell how many photos a library keeps in archives and of what kinds, few
#: enough to stay quick on a slow share (an index is read, never a picture).
ARCHIVES_LOOKED = 8


@dataclass(frozen=True)
class InArchive:
    """A photo inside an archive, read the way the passes read one: the archive opened and the
    photo pulled out of it into a folder of the reader's own (`archives.extract_member`)."""

    archive: Path
    member: str
    size: int


#: A walk of a storage's folders, before anything is imported: breadth first, at most
#: `ENTRIES_PER_FOLDER` of any one folder, `WALK_ENTRIES` in all and `WALK_SECONDS` of listing, so
#: it reaches across the library quickly on a slow share and no one large folder fills it.
WALK_ENTRIES = 4000
ENTRIES_PER_FOLDER = 400
WALK_SECONDS = 5.0


@dataclass(frozen=True)
class Seen:
    """A file the walk listed: where, how large, its format by name, and its folder."""

    path: Path
    size: int
    suffix: str
    folder: str


def _entry(entry: os.DirEntry[str], folder: Path) -> Seen | Path | None:
    """A listed file, or a folder to list next; None for a link or what cannot be read."""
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
    """The files a bounded walk lists, and how many entries it looked at. `missed` is handed each
    folder another walk may read: one that did not answer or that time ran out before, and an
    empty root, which is how an unmounted drive looks. Blocking."""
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
            # Under a root, a folder closed to Sift is closed to every walk.
            if folder in roots or not isinstance(error, PermissionError):
                unread.append(folder)
            continue
        if looked == before and folder in roots:
            unread.append(folder)
    if looked < entries:
        unread.extend(pending)
    return seen, looked


def mirrored(files: Sequence[Seen], wanted: int) -> list[Path]:
    """`wanted` of `files` in the library's own mix: each format and size (to the doubling) in its
    share of what was found, every such kind at least once while there is room, and each kind's
    files taken in turn from its folders, so no one folder, size or format fills the sample."""
    kinds: dict[tuple[str, int], list[Seen]] = defaultdict(list)
    for one in files:
        kinds[(one.suffix, one.size.bit_length())].append(one)
    ordered = sorted(kinds, key=lambda kind: (-len(kinds[kind]), kind))
    counts = _shares({kind: len(kinds[kind]) for kind in ordered}, wanted)
    # Interleaved by each kind's share, so any first part of the sample keeps the mix too.
    placed: list[tuple[float, int, Path]] = []
    for rank, kind in enumerate(ordered):
        taken = _across_folders(kinds[kind], counts.get(kind, 0))
        placed += [((at + 0.5) / len(taken), rank, path) for at, path in enumerate(taken)]
    return [path for _, _, path in sorted(placed, key=lambda one: one[:2])]


def _shares(found: dict[tuple[str, int], int], wanted: int) -> dict[tuple[str, int], int]:
    """How many of each kind: one each first (the most common, where kinds outnumber the
    sample), then the rest by each kind's share, the largest remainders rounding up."""
    total = sum(found.values())
    if wanted <= 0 or total == 0:
        return {}
    wanted = min(wanted, total)
    counts = dict.fromkeys(list(found)[:wanted], 1)
    left = wanted - len(counts)
    if left > 0:
        room = {kind: found[kind] - counts.get(kind, 0) for kind in found}
        open_total = sum(room.values())
        # `left` is at most `open_total`, so no kind's share passes its room; the remainders add up
        # to what the whole parts leave, one each for the largest.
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
    """`count` of one kind's files, one from each folder in turn, each folder's in a fixed order
    that is not the listing's."""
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


#: How many places in a file one reader seeks to, and how much it reads at each: about what a
#: decoder pulls to rebuild one frame from the keyframe before it.
SEEKS_PER_FILE = 6
BYTES_PER_SEEK = 1 << 20

#: The smallest file worth seeking into. Below this the six reads overlap and measure the cache.
SAMPLE_FLOOR_BYTES = 16 << 20

#: The small files read whole, a picture's size: above a page, below the seek sample's floor.
SMALL_FLOOR_BYTES = 64 << 10

#: The readers-at-once levels, doubling up to the most the lanes allow one storage.
STORAGE_LEVELS = tuple(1 << step for step in range(MAX_READS_AT_ONCE.bit_length()))

#: How finely the first salts spread: the old grid, kept so salt 0 reads the places it always did.
_SALTS = 2 * (len(STORAGE_LEVELS) + 1) * REPEATS

#: Whether a share can be read past this system's cache too, so a place read earlier is never
#: served from memory. Windows opens a file on a share unbuffered as it does on a disk.
UNCACHED_ON_SHARES = sys.platform == "win32"

#: Each salt moves a file's places by this share of the gap between them, never landing where
#: another salt did: a share's own cache then never holds a place a later reading asks for.
_STEP = 0.6180339887498949

#: Why a local disk is not measured where the system cannot read past its cache: a read from
#: memory is not a read from the disk.
NO_UNCACHED = (
    "Sift can only read this disk through the system's cache, so a measured speed would be wrong"
)


@dataclass(frozen=True)
class StorageToMeasure:
    """One storage and the library folders on it, as the composition root hands them in."""

    storage: str
    label: str
    remote: bool
    roots: tuple[Path, ...]


#: Bytes a second that something besides the measurement may move on a storage while it is quiet,
#: or this share of what the measurement itself moved, whichever is more.
OTHERS_FLOOR_BYTES = 1_000_000
OTHERS_SHARE = 0.05

#: The shortest span a rate is taken over: two asks a moment apart never read a file's opening as
#: a stream of traffic.
SPAN_FLOOR_SECONDS = 0.5


def sift_reading(storage: str) -> tuple[int, int]:
    """Sift's own readers holding a place on `storage` now, and the bytes they have read in all."""
    installed = lanes.installed()
    lane = (installed.readings() if installed is not None else {}).get(storage, {})
    active, nbytes = lane.get("active"), lane.get("bytes_read")
    return (active if isinstance(active, int) else 0, nbytes if isinstance(nbytes, int) else 0)


#: How long in all a storage measured by itself may be found read by something else before the
#: measurement gives up (`StorageQuiet`'s `give_up`): a folder held for it waits no longer.
GIVE_UP_SECONDS = 20.0


class ReadByOthers(Exception):
    """Something else read the storage for `give_up` seconds in all while it was measured."""


class StorageQuiet:
    """Whether anything besides the measurement reads a storage: Sift's own readers there, and on
    a drive anybody at all, by the drive's own counters less the bytes the measurement `took`. A
    share's other clients are out of sight; the readings' own spread judges them (`choosing`).
    How busy the CPU, the GPU or memory are does not come into it.

    Without `count_ours`, Sift's own readers never make it busy: Sift pauses them for the
    measurement, and a drive's counters less their bytes still show anyone else. With `give_up`,
    the seconds between an answer and a busy one after it add up, and past it `ReadByOthers`."""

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
        """The measurement read `nbytes` from the storage, which is not somebody else's traffic."""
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
    """What a bounded walk of a storage's folders found, and how quickly it listed them."""

    large: list[Path]
    small: Sequence[Path | InArchive]
    entries: int
    seconds: float
    archived_share: float | None = None
    """About what share of the photos are inside archives, from the archives looked into; None
    where the walk found no archive."""
    whole: bool = True
    """Whether nothing was `missed`, so another walk of the same folders finds the same."""

    @property
    def listed_per_second(self) -> float | None:
        return self.entries / self.seconds if self.entries and self.seconds > 0 else None


def _places(size: int, salt: int) -> list[int]:
    """Where in a file of `size` bytes one reader seeks, moved by `salt` so runs never overlap."""
    span = max(1, size - BYTES_PER_SEEK)
    within = (salt * _STEP + 0.5 / _SALTS) % 1
    places = (
        int(((at + within) % SEEKS_PER_FILE) / SEEKS_PER_FILE * span)
        for at in range(SEEKS_PER_FILE)
    )
    return [place - place % uncached.ALIGN for place in places]


def _seek_and_read(path: Path, *, salt: int, uncached: bool = False) -> int:
    """Read `BYTES_PER_SEEK` at each of a file's places. How many bytes came back."""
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
    """Read a small file start to end, as a scan's copy reads a picture. How many bytes came back."""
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
    """The photos inside some of `archives`, from their indexes alone, each as a `Seen` whose
    folder is its archive; the same as `InArchive` by path; and the photos an archive holds on
    average. An archive Sift would refuse is passed over, as the take-in passes it. Blocking."""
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
    """`wanted` photos, loose and inside archives in the library's own proportion, each part in
    its own mix; with the archived share, None where there is no archive."""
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
    """Pull a photo out of its archive as the passes do, into a folder of its own that goes with
    it; how many bytes came out."""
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
    """One photo read whole as a scan opens it: a loose one from its file, one in an archive
    pulled out of it. How many bytes came back."""
    if isinstance(photo, InArchive):
        from sift.kernel.archives import ArchiveRefused

        try:
            return _pull_member(photo)
        except ArchiveRefused as refused:
            raise OSError(str(refused)) from refused
    return _read_whole(photo, salt=salt, uncached=uncached)
