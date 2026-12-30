# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moving a file to another disk, where a rename cannot: copied beside its new place under a
staging name, read back and compared, given its name without overwriting, its location repointed,
and only then removed from where it was.

An archive moves the same way, as one file, and every picture indexed from it is repointed in the
same write as the others, so no reader sees some of them moved and some not.

Every step is written down first (`kernel.content.transfers`), so a stop at any moment leaves at
least one whole copy, and `recover` finishes the move or takes it back. Only the staging copy and,
once the location names the new place, the first copy are ever removed: never the file at the
target."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from functools import partial
from pathlib import Path
from typing import cast

from blake3 import blake3

from sift.kernel import lanes, uncached
from sift.kernel.content import ContentStore, LibraryStore, Location
from sift.kernel.content.transfers import Step, Transfer, TransferStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs.retrying import is_disk_full
from sift.kernel.library_write import LibraryWriteRefused, because, check_folder_may_change
from sift.kernel.log import get_logger
from sift.kernel.long_paths import plain_path, system_path, system_tree, too_long
from sift.kernel.paths import PathEscape, confine
from sift.kernel.storage_waits import (
    Waited,
    between,
    copy_bytes,
    digest,
    digest_past_cache,
    heard,
    written_out,
)

log = get_logger(__name__)

#: What a scratch file in a library folder ends with: no media extension, so the walk skips it.
WORKING_SUFFIX = ".sift"

#: A scratch name, and the one earlier versions gave: the file's own name with 38 characters more,
#: which a stop may have left behind.
_WORKING = re.compile(r"\.[0-9A-Z]{8}\.sift|\..+\.sift-part", re.DOTALL)

#: How much of a file is read or written at a time.
CHUNK = 4 * 1024 * 1024

#: How often a move left waiting for a disk is tried again, in seconds.
SETTLE_EVERY = 300.0


#: What a moved archive takes with it that is not a location: what a scan remembers about it, told
#: as (from library folder, from path, to library folder, to path). Asked again after a stop, so it
#: does nothing the second time.
Carried = Callable[[str, str, str, str], Awaitable[None]]


async def nothing_carried(*where: str) -> None:
    """Nothing a scan remembers is carried: a move made without the scanner."""
    del where


def working_name(token: str) -> str:
    """The scratch name a file is built or copied under, before it is given its real one: 14
    characters whatever the file is called, so a path that fits is not made too long by it. The end
    of an id is its random part, so two operations never share one."""
    return f".{token[-8:]}{WORKING_SUFFIX}"


def is_working(name: str) -> bool:
    """Whether this is a scratch name, of this version or an earlier one."""
    return _WORKING.fullmatch(name) is not None


class TransferRefused(LibraryWriteRefused):
    """A move between disks did not happen, and the file is still where it was."""


class _ScratchTaken(Exception):
    """Something else has the scratch name: left alone, as it is not this move's to remove."""


class _Changed(Exception):
    """The file changed while it was being copied."""


NOT_THE_SAME = (
    "The copy Sift made didn't match the file when it was read back, so the file stays where it "
    "was. Try again."
)
SCRATCH_TAKEN = (
    "Something in that folder already has the name Sift gave its copy, so the file stays where it "
    "was. Try again."
)
CHANGED = "The file changed while Sift was copying it, so it stays where it was. Try again later."
NO_ROOM = (
    "There isn't enough free space in that folder for this file, so the file stays where it was."
)


def name_taken(name: str) -> str:
    """Why a move stopped at a name something there already has."""
    return (
        f'A file or folder named "{name}" is already in that folder, so the file stays where it is.'
    )


#: `name_taken` for a run that counts the files it left.
SAME_NAME = (
    "A file or folder with the same name is already in the folder the file goes to, so the file "
    "stays where it is."
)


#: A file that is not where Sift last saw it, for one and for several.
GONE = (
    "The file is no longer where Sift last saw it. If the file was moved, the next scan finds its "
    "new location."
)
GONE_MANY = (
    "The files are no longer where Sift last saw them. If the files were moved, the next scan finds "
    "their new locations."
)


#: What to do about a path too long for Windows, after either way of saying it.
_SHORTER = (
    "Give a folder on the way there a shorter name, or choose a folder nearer the top of its disk."
)
#: `check_length`'s refusal for a run that counts the files it left.
TOO_LONG = (
    f"Their full paths in the folder they go to would be too long for Windows to open. {_SHORTER}"
)


def check_length(destination: Path) -> None:
    """Refuse a move to a path Windows could not open: the file would arrive, and Sift and every
    other program would then read it as missing."""
    if too_long(destination):
        name = destination.name
        raise TransferRefused(
            f'The full path of "{name}" in that folder would be too long for Windows to open, so '
            f"the file stays where it is. {_SHORTER}",
            counted=TOO_LONG,
            names=name,
        )


class Stayed:
    """The files a move left where they were, counted by why: each reason with no file's name in
    it, the sentence of the first file that stayed for it, and that file's name if it is to be
    said."""

    def __init__(self) -> None:
        self._why: dict[str, tuple[int, str, str | None]] = {}

    def add(
        self, counted: str, said: str | None = None, *, files: int = 1, names: str | None = None
    ) -> None:
        so_far, first, named = self._why.get(counted, (0, said or counted, names))
        self._why[counted] = (so_far + files, first, named)

    def refused(self, refusal: LibraryWriteRefused) -> None:
        """One file that stayed, for the reason it was refused with."""
        self.add(refusal.counted, str(refusal), names=refusal.names)

    def add_all(self, other: Stayed) -> None:
        for counted, (files, said, names) in other._why.items():
            self.add(counted, said, files=files, names=names)

    @property
    def files(self) -> int:
        return sum(files for files, _said, _named in self._why.values())

    def words(self) -> str | None:
        """How many stayed and why, the most common reason first; None where none did."""
        there = {counted: why for counted, why in self._why.items() if counted != GONE_MANY}
        gone = self._why.get(GONE_MANY, (0, "", None))[0]
        said = [self._words(there)] if there else []
        if gone:
            # Not one that stayed: it is somewhere else, or deleted.
            said.append(GONE if gone == 1 else GONE_MANY.replace("The files", f"{gone:,} files", 1))
        return " ".join(said) or None

    @staticmethod
    def _words(why_each: Mapping[str, tuple[int, str, str | None]]) -> str:
        whole = _stayed(sum(files for files, _said, _named in why_each.values()))
        reasons = sorted(why_each.items(), key=lambda one: -one[1][0])
        if len(reasons) == 1:
            ((counted, why),) = reasons
            return f"{whole}: {_reason(counted, *why)}"
        each = [
            f"{'1 file' if why[0] == 1 else f'{why[0]:,} files'}: {_reason(counted, *why)}"
            for counted, why in reasons
        ]
        return " ".join([f"{whole}.", *each])


def _reason(counted: str, files: int, said: str, named: str | None) -> str:
    """Why these files stayed: one in its own sentence, several in one that counts them."""
    if files == 1:
        return said
    return counted if named is None else f'{counted} One of them is "{named}".'


def _stayed(files: int) -> str:
    return "1 file stayed where it was" if files == 1 else f"{files:,} files stayed where they were"


#: What the copy on this thread asks: the disk it reads, and the disk it writes. Set by `_asking`.
_SIDES: ContextVar[tuple[Waited, Waited] | None] = ContextVar("copy_sides", default=None)


def _sides() -> tuple[Waited, Waited]:
    return _SIDES.get() or (Waited(), Waited())


def _asking[T](work: Callable[[], T], source: Waited, target: Waited) -> T:
    """`work` with what it asks of its two disks heard. Blocking, on a thread of its own."""
    _SIDES.set((source, target))
    return work()


async def _between[T](source: Path, target: Path, work: Callable[[], T]) -> T:
    return await between(source, target, partial(_asking, work))


def copy_checked(source: Path, staging: Path) -> tuple[int, str]:
    """Copy `source` to a new file at `staging`, flushed to the disk, with its modified time; the
    size and digest of the bytes read. Refuses a file that changed while it was read. Blocking."""
    here, there = _sides()
    hasher = blake3()
    with here:
        before = os.stat(system_path(source))
        reading = open(system_path(source), "rb")  # noqa: SIM115 (closed by the `with` below)
    with reading:
        with there:
            try:
                writing = open(system_path(staging), "xb")  # noqa: SIM115
            except FileExistsError as taken:
                raise _ScratchTaken(staging.name) from taken
        with writing:
            size = copy_bytes(reading, writing, here, there, hasher.update)
            written_out(writing, there)
    with here:
        after = os.stat(system_path(source))
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or (
        size != after.st_size
    ):
        raise _Changed(source.name)
    # The same modified time, so a scan of the new place finds the file it already knows.
    with there:
        os.utime(system_path(staging), ns=(after.st_atime_ns, after.st_mtime_ns))
    return size, hasher.hexdigest()


def digest_of(path: Path, side: Waited | None = None) -> tuple[int, str]:
    """The size and digest of the whole file as it is on the disk now. Blocking."""
    return digest(path, side or Waited(), chunk=CHUNK)


def read_back(path: Path) -> tuple[int, str]:
    """The size and digest of the copy as the disk it is on holds it, read past this machine's
    cache, so the check is of the disk and not of what was just written. Blocking."""
    size, digested, past_the_cache = digest_past_cache(path, _sides()[1])
    if not past_the_cache:
        log.info("organize.read_back_cached", path_name=path.name)
    return size, digested


#: Whether a copy is read back whole: off only inside `checking(whole=False)`, for a rule that
#: says so. Every other move, a Move pressed and Change location among them, reads it all.
_WHOLE: ContextVar[bool] = ContextVar("whole_check", default=True)


@contextlib.contextmanager
def checking(*, whole: bool) -> Iterator[None]:
    """The moves made inside, each copy checked whole or by its size and both ends."""
    token = _WHOLE.set(whole)
    try:
        yield
    finally:
        _WHOLE.reset(token)


def copy_is_right(staging: Path, source: Path, size: int, digest: str, *, whole: bool) -> bool:
    """Whether the copy is the file. Whole: read back past the cache and compared by digest.
    Otherwise its size, and its first and last `uncached.STRETCH` bytes read back past the cache
    and compared with the file's: damage in the middle of a large file is not seen. Blocking."""
    if whole:
        return read_back(staging) == (size, digest)
    here, there = _sides()
    with there:
        got, head, tail, past_the_cache = uncached.ends(staging)
    if not past_the_cache:
        log.info("organize.read_back_cached", path_name=staging.name)
    with here, open(system_path(source), "rb") as reading:
        first = reading.read(uncached.STRETCH)
        reading.seek(max(0, size - uncached.STRETCH))
        last = reading.read()
    return (got, head, tail) == (size, first, last)


def place(staging: Path, destination: Path) -> None:
    """Give the checked copy its real name, refusing with `FileExistsError` where the name is
    taken. Windows' rename never replaces; elsewhere a hard link is the call that refuses."""
    if os.name == "nt":
        os.rename(system_path(staging), system_path(destination))
        return
    os.link(
        system_path(staging), system_path(destination)
    )  # pragma: no cover - not reached on Windows
    os.unlink(system_path(staging))  # pragma: no cover


def room_for(directory: Path, size: int) -> bool:
    """Whether the disk holding `directory` has space for `size` more bytes. Blocking."""
    return shutil.disk_usage(system_path(directory)).free > size


def _only_the_file_is_gone(path: Path) -> bool:
    """Whether the file is not there though its folder is. Blocking."""
    return os.path.isdir(system_path(path.parent)) and not os.path.lexists(system_path(path))


def _unlink_quietly(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(system_path(path))


def _size_of(path: Path) -> int | None:
    try:
        return os.stat(system_path(path)).st_size
    except OSError:
        return None


class Transferer:
    """The organizer's move between two disks, and the settling of one a stop interrupted."""

    def __init__(
        self,
        database: Database,
        content: ContentStore,
        library: LibraryStore,
        *,
        now: Callable[[], int],
        carried: Carried = nothing_carried,
    ) -> None:
        self._store = TransferStore(database)
        self._content = content
        self._library = library
        self._now = now
        self._carried = carried
        #: The moves this process is making now, which settling leaves alone.
        self._active: set[str] = set()

    async def move(
        self,
        location: Location,
        *,
        source: Path,
        destination: Path,
        to_root_id: str,
        to_rel_path: str,
        to_folder_id: str | None,
    ) -> Location:
        """Move one file to `destination` on another disk, and repoint its location there."""
        token = new_id()
        transfer = Transfer(
            id=token,
            location_id=location.id,
            asset_id=location.asset_id,
            from_root_id=location.root_id,
            from_rel_path=location.rel_path,
            to_root_id=to_root_id,
            to_rel_path=to_rel_path,
            to_folder_id=to_folder_id,
            staging=working_name(token),
            step=Step.INTENT,
        )
        return cast(Location, await self._carry_out(transfer, source, destination))

    async def move_archive(
        self,
        members: Sequence[Location],
        *,
        source: Path,
        destination: Path,
        to_root_id: str,
        to_rel_path: str,
        to_folder_id: str | None,
    ) -> int:
        """Move an archive to `destination` on another disk, every picture indexed from it
        repointed together; how many were."""
        first = members[0]
        token = new_id()
        transfer = Transfer(
            id=token,
            location_id=first.id,
            asset_id=first.asset_id,
            from_root_id=first.root_id,
            from_rel_path=first.archive_rel_path or first.rel_path,
            to_root_id=to_root_id,
            to_rel_path=to_rel_path,
            to_folder_id=to_folder_id,
            staging=working_name(token),
            step=Step.INTENT,
            archive=True,
        )
        return cast(int, await self._carry_out(transfer, source, destination))

    async def _carry_out(
        self, transfer: Transfer, source: Path, destination: Path
    ) -> Location | int:
        """Every step of one move, its row written before anything is copied."""
        size = await lanes.ask(source, partial(_size_of, source))
        if size is not None and not await lanes.ask(
            destination, partial(room_for, destination.parent, size)
        ):
            raise TransferRefused(NO_ROOM)
        self._active.add(transfer.id)
        try:
            await self._store.begin(transfer, now=self._now())
            await self._copy_and_place(transfer, source, destination)
            await self._store.placed(transfer.id, now=self._now())
            moved = await self._repoint(transfer)
            await self._remove_first(transfer)
        finally:
            self._active.discard(transfer.id)
        return moved

    async def _copy_and_place(self, transfer: Transfer, source: Path, destination: Path) -> None:
        """Copy, read back, compare, and name; anything refused takes the move back. One whose
        disk stopped answering is left to `recover`, which asks that disk again."""
        staging = destination.parent / transfer.staging
        try:
            size, digested = await _between(
                source, destination, partial(copy_checked, source, staging)
            )
            right = partial(copy_is_right, staging, source, size, digested, whole=_WHOLE.get())
            if not await _between(source, destination, right):
                raise TransferRefused(NOT_THE_SAME)
            await self._store.verified(transfer.id, size=size, digest=digested, now=self._now())
            await lanes.ask(destination, partial(place, staging, destination))
        except _ScratchTaken as taken:
            await self._store.finish(transfer.id)
            raise TransferRefused(SCRATCH_TAKEN) from taken
        except FileExistsError as taken:
            await self._take_back(transfer, staging)
            raise TransferRefused(name_taken(destination.name), counted=SAME_NAME) from taken
        except _Changed as changed:
            await self._take_back(transfer, staging)
            raise TransferRefused(CHANGED) from changed
        except TransferRefused:
            await self._take_back(transfer, staging)
            raise
        except OSError as failure:
            await self._take_back(transfer, staging)
            if is_disk_full(failure):
                raise TransferRefused(NO_ROOM) from failure
            if isinstance(failure, FileNotFoundError) and await lanes.ask(
                source, partial(_only_the_file_is_gone, source)
            ):
                raise TransferRefused(GONE, counted=GONE_MANY) from failure
            raise TransferRefused(
                f"Sift couldn't copy the file to that folder{because(failure)}, so the file stays where it was."
            ) from failure

    async def _take_back(self, transfer: Transfer, staging: Path) -> None:
        """Remove the staging copy, never the target, and forget the move."""
        await lanes.ask(staging, partial(_unlink_quietly, staging))
        await self._store.finish(transfer.id)
        log.info("organize.transfer_taken_back", transfer_id=transfer.id)

    async def _repoint(self, transfer: Transfer) -> Location | int:
        """The location names the new place, in the same write that records it."""
        if transfer.archive:
            return await self._repoint_archive(transfer)
        moved = await self._content.relocate(
            transfer.location_id,
            root_id=transfer.to_root_id,
            rel_path=transfer.to_rel_path,
            folder_id=transfer.to_folder_id,
            then=TransferStore.repointed(transfer.id, now=self._now()),
        )
        if moved is None:
            # Removed from the library meanwhile: the copy at the target is left for a scan.
            await self._store.finish(transfer.id)
            raise TransferRefused("That file is no longer in your library.")
        log.info("organize.transfer_repointed", transfer_id=transfer.id)
        return moved

    async def _repoint_archive(self, transfer: Transfer) -> int:
        """Every picture of the archive names the new place, in the write that records it; then
        what a scan remembers of the archive follows it."""
        moved = await self._content.relocate_archive(
            transfer.from_root_id,
            transfer.from_rel_path,
            to_root_id=transfer.to_root_id,
            to_rel_path=transfer.to_rel_path,
            folder_id=transfer.to_folder_id,
            then=TransferStore.repointed(transfer.id, now=self._now()),
        )
        if not moved:
            # Every picture removed from the library meanwhile: the copy at the target is a scan's.
            await self._store.finish(transfer.id)
            raise TransferRefused("That archive's pictures are no longer in your library.")
        await self._carry_memory(transfer)
        log.info("organize.transfer_repointed", transfer_id=transfer.id, pictures=moved)
        return moved

    async def _carry_memory(self, transfer: Transfer) -> None:
        await self._carried(
            transfer.from_root_id,
            transfer.from_rel_path,
            transfer.to_root_id,
            transfer.to_rel_path,
        )

    async def _still_at_first(self, transfer: Transfer) -> bool:
        """Whether the library still names the first copy, which is then never removed."""
        if transfer.archive:
            left = await self._content.archive_members(
                transfer.from_root_id, transfer.from_rel_path
            )
            return bool(left)
        location = await self._content.location(transfer.location_id)
        return location is None or (location.root_id, location.rel_path) != (
            transfer.to_root_id,
            transfer.to_rel_path,
        )

    async def _remove_first(self, transfer: Transfer) -> bool:
        """Remove the first copy, only while the location names the target; whether the move is
        finished. A copy that cannot go yet is tried again at the next start."""
        if await self._still_at_first(transfer):
            log.warning("organize.transfer_not_repointed", transfer_id=transfer.id)
            return False
        source = await self._path(transfer.from_root_id, transfer.from_rel_path)
        if source is None:
            return False
        try:
            await check_folder_may_change(source.parent)
            await lanes.ask(source, partial(_unlink_quietly, source))
        except (LibraryWriteRefused, OSError, lanes.StoppedAnswering) as kept:
            log.warning(
                "organize.transfer_first_copy_kept", transfer_id=transfer.id, error=str(kept)
            )
            return False
        await self._store.finish(transfer.id)
        log.info("organize.transfer_finished", transfer_id=transfer.id)
        return True

    async def _path(self, root_id: str, rel_path: str) -> Path | None:
        """Where a path of a library folder is on the disk, or None while it cannot be said: a
        drive that is not answering is never read as a file that is gone."""
        root = await self._library.get_root(root_id)
        if root is None:
            return None
        base = Path(root.abs_path)
        if not await lanes.ask(base / "any", partial(os.path.isdir, system_path(base))):
            return None
        try:
            return await lanes.ask(base / "any", partial(confine, base, base / rel_path))
        except PathEscape:  # pragma: no cover - the rows hold paths checked when they were written
            return None

    async def recover(self) -> int:
        """Finish or take back every move a stop interrupted; how many are still open after. One
        whose disk does not answer is left for the next start."""
        left = 0
        for transfer in await self._store.open():
            if transfer.id in self._active:
                left += 1
                continue
            try:
                settled = await self._settle(transfer)
            except TransferRefused:
                settled = True
            except (OSError, lanes.StoppedAnswering) as failure:
                log.warning(
                    "organize.transfer_unsettled", transfer_id=transfer.id, error=str(failure)
                )
                settled = False
            left += 0 if settled else 1
        return left

    async def keep_settling(self, stop: asyncio.Event, *, every: float = SETTLE_EVERY) -> None:
        """Settle interrupted moves at the start, and again while any waits for a disk to answer."""
        while not stop.is_set():
            try:
                await self.recover()
            except Exception:
                log.exception("organize.transfer_settling_failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every)

    async def _settle(self, transfer: Transfer) -> bool:
        """One interrupted move, from the step it reached."""
        if transfer.step is Step.REPOINTED:
            if transfer.archive:
                await self._carry_memory(transfer)
            return await self._remove_first(transfer)
        target = await self._path(transfer.to_root_id, transfer.to_rel_path)
        if target is None:
            return False
        staging = target.parent / transfer.staging
        # The rename may have happened before its step was written: the target says.
        if (
            transfer.step is Step.VERIFIED
            and not await lanes.ask(staging, partial(os.path.exists, system_path(staging)))
            and await heard(target, partial(_whole, target, transfer))
        ):
            await self._store.placed(transfer.id, now=self._now())
            return await self._finish_placed(transfer, target)
        if transfer.step is Step.PLACED:
            return await self._finish_placed(transfer, target)
        await self._take_back(transfer, staging)
        return True

    async def _finish_placed(self, transfer: Transfer, target: Path) -> bool:
        """The copy has its name at the target: repoint and remove the first, or, if the target is
        gone, forget the move, the first copy untouched."""
        if await lanes.ask(target, partial(_size_of, target)) != transfer.size_bytes:
            await self._store.finish(transfer.id)
            log.warning("organize.transfer_target_gone", transfer_id=transfer.id)
            return True
        await self._repoint(transfer)
        return await self._remove_first(transfer)


async def carry_the_loose(
    source_dir: Path, target_dir: Path, token: str, kept: set[str]
) -> tuple[int, Stayed]:
    """`carry_loose`, given up when either disk stops answering."""
    work = partial(carry_loose, source_dir, target_dir, token, kept)
    return await _between(source_dir / "any", target_dir / "any", work)


async def prune(directory: Path) -> bool:
    """`prune_empty`, given up when the disk stops answering."""
    return await heard(directory, partial(prune_empty, directory))


def carry_loose(
    source_dir: Path, target_dir: Path, token: str, kept: set[str]
) -> tuple[int, Stayed]:
    """Move every file under `source_dir` the library has no row for (`kept` are paths inside it
    that do, left alone) to the same place under `target_dir`: copied under a staging name, read
    back and compared, named without overwriting, then removed. A file already at the target with
    the same bytes is a stop's work finished. How many moved, and those that stayed.
    Blocking."""
    moved, stayed = 0, Stayed()
    for here, names in _walked(source_dir, _sides()[0]):
        for name in sorted(names):
            source = Path(here) / name
            inside = source.relative_to(source_dir).as_posix()
            if is_working(name) or inside in kept:
                continue
            try:
                check_length(target_dir / inside)
                _carry_one(source, target_dir / inside, token)
                moved += 1
            except TransferRefused as refused:
                stayed.refused(refused)
    return moved, stayed


def _carry_one(source: Path, destination: Path, token: str) -> None:
    """One file with no row: moved, or refused with why it stays. Blocking."""
    here, there = _sides()
    staging = destination.parent / working_name(token)
    with there:
        os.makedirs(system_path(destination.parent), exist_ok=True)
    try:
        with there:
            taken = os.path.lexists(system_path(destination))
            _unlink_quietly(staging)
        if taken:
            if digest_of(source, here) != digest_of(destination, there):
                raise TransferRefused(name_taken(destination.name), counted=SAME_NAME)
            with here:
                os.unlink(system_path(source))
            return
        try:
            size, digested = copy_checked(source, staging)
            if read_back(staging) != (size, digested):
                raise TransferRefused(NOT_THE_SAME)
            with there:
                place(staging, destination)
        except _Changed as changed:
            raise TransferRefused(CHANGED) from changed
        finally:
            _unlink_quietly(staging)
        with here:
            os.unlink(system_path(source))
    except FileExistsError as taken_since:
        raise TransferRefused(name_taken(destination.name), counted=SAME_NAME) from taken_since
    except OSError as failure:
        why = because(failure)
        raise TransferRefused(
            f"Sift couldn't copy {source.name} to that folder{why}.",
            counted=f"Sift couldn't copy the file to that folder{why}.",
        ) from failure


def _walked(directory: Path, side: Waited) -> Iterator[tuple[str, list[str]]]:
    """Each folder under `directory` and its files' names, each listing a question of its own."""
    walk = os.walk(system_tree(directory))
    while True:
        with side:
            step = next(walk, None)
        if step is None:
            return
        yield plain_path(step[0]), step[2]


def prune_empty(directory: Path, side: Waited | None = None) -> bool:
    """Remove the folders left empty under `directory`, deepest first, and it too if empty;
    whether it is gone. Blocking."""
    side = side or Waited()
    for here in sorted((one for one, _names in _walked(directory, side)), key=len, reverse=True):
        with side:
            remove_empty(Path(here))
    with side:
        return not os.path.lexists(system_path(directory))


def remove_empty(directory: Path) -> bool:
    """Remove one folder the disk says is empty; whether this removed it. A link to a folder stays:
    removing one never asks what is behind it. Blocking."""
    if os.path.islink(system_path(directory)) or os.path.isjunction(system_path(directory)):
        return False
    try:
        os.rmdir(system_path(directory))
    except OSError:
        return False
    return True


def _whole(target: Path, transfer: Transfer, side: Waited) -> bool:
    """Whether the file at the target is the checked copy. Blocking."""
    try:
        return digest_of(target, side) == (transfer.size_bytes, transfer.digest)
    except OSError:
        return False
