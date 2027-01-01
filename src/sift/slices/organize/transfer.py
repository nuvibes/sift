# SPDX-License-Identifier: AGPL-3.0-or-later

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

WORKING_SUFFIX = ".sift"

_WORKING = re.compile(r"\.[0-9A-Z]{8}\.sift|\..+\.sift-part", re.DOTALL)

CHUNK = 4 * 1024 * 1024

SETTLE_EVERY = 300.0


Carried = Callable[[str, str, str, str], Awaitable[None]]


async def nothing_carried(*where: str) -> None:
    del where


def working_name(token: str) -> str:
    return f".{token[-8:]}{WORKING_SUFFIX}"


def is_working(name: str) -> bool:
    return _WORKING.fullmatch(name) is not None


class TransferRefused(LibraryWriteRefused):
    pass


class _ScratchTaken(Exception):
    pass


class _Changed(Exception):
    pass


NOT_THE_SAME = "The new copy was damaged, so Sift didn't move the file. Try again."
SCRATCH_TAKEN = (
    "A temporary file with the same name already exists in that folder, so Sift"
    " didn't move the file. Try again."
)
CHANGED = "The file changed while Sift was copying it, so Sift didn't move it. Try again later."
NO_ROOM = "The destination folder doesn't have enough free space, so Sift didn't move the file."


def name_taken(name: str) -> str:
    return (
        f'A file or folder named "{name}" already exists in the destination folder, so'
        " Sift didn't move the file."
    )


SAME_NAME = (
    "A file or folder with the same name already exists in the destination folder, so"
    " Sift didn't move the file."
)


GONE = "Sift couldn't find the file. If you moved it, scan its new location."
GONE_MANY = "Sift couldn't find the files. If you moved them, scan their new location."


_SHORTER = (
    "Shorten the name of one of its folders, or choose a folder closer to the top of the drive."
)
TOO_LONG = f"Their full paths in the destination folder are too long for Windows. {_SHORTER}"


def check_length(destination: Path) -> None:
    if too_long(destination):
        name = destination.name
        raise TransferRefused(
            f'The full path of "{name}" in the destination folder is too long for Windows,'
            f" so Sift didn't move the file. {_SHORTER}",
            counted=TOO_LONG,
            names=name,
        )


class Stayed:
    def __init__(self) -> None:
        self._why: dict[str, tuple[int, str, str | None]] = {}

    def add(
        self, counted: str, said: str | None = None, *, files: int = 1, names: str | None = None
    ) -> None:
        so_far, first, named = self._why.get(counted, (0, said or counted, names))
        self._why[counted] = (so_far + files, first, named)

    def refused(self, refusal: LibraryWriteRefused) -> None:
        self.add(refusal.counted, str(refusal), names=refusal.names)

    def add_all(self, other: Stayed) -> None:
        for counted, (files, said, names) in other._why.items():
            self.add(counted, said, files=files, names=names)

    @property
    def files(self) -> int:
        return sum(files for files, _said, _named in self._why.values())

    def words(self) -> str | None:
        there = {counted: why for counted, why in self._why.items() if counted != GONE_MANY}
        gone = self._why.get(GONE_MANY, (0, "", None))[0]
        said = [self._words(there)] if there else []
        if gone:
            said.append(GONE if gone == 1 else GONE_MANY.replace("the files", f"{gone:,} files", 1))
        return " ".join(said) or None

    @staticmethod
    def _words(why_each: Mapping[str, tuple[int, str, str | None]]) -> str:
        whole = _stayed(sum(files for files, _said, _named in why_each.values()))
        reasons = sorted(why_each.items(), key=lambda one: -one[1][0])
        if len(reasons) == 1:
            ((counted, why),) = reasons
            return f"{whole}. {_reason(counted, *why)}"
        each = [
            f"{'1 file' if why[0] == 1 else f'{why[0]:,} files'}: {_reason(counted, *why)}"
            for counted, why in reasons
        ]
        return " ".join([f"{whole}.", *each])


def _reason(counted: str, files: int, said: str, named: str | None) -> str:
    if files == 1:
        return said
    return counted if named is None else f'{counted} One of them is "{named}".'


def _stayed(files: int) -> str:
    return "1 file wasn't moved" if files == 1 else f"{files:,} files weren't moved"


_SIDES: ContextVar[tuple[Waited, Waited] | None] = ContextVar("copy_sides", default=None)


def _sides() -> tuple[Waited, Waited]:
    return _SIDES.get() or (Waited(), Waited())


def _asking[T](work: Callable[[], T], source: Waited, target: Waited) -> T:
    _SIDES.set((source, target))
    return work()


async def _between[T](source: Path, target: Path, work: Callable[[], T]) -> T:
    return await between(source, target, partial(_asking, work))


def copy_checked(source: Path, staging: Path) -> tuple[int, str]:
    here, there = _sides()
    hasher = blake3()
    with here:
        before = os.stat(system_path(source))
        reading = open(system_path(source), "rb")  # noqa: SIM115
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
    with there:
        os.utime(system_path(staging), ns=(after.st_atime_ns, after.st_mtime_ns))
    return size, hasher.hexdigest()


def digest_of(path: Path, side: Waited | None = None) -> tuple[int, str]:
    return digest(path, side or Waited(), chunk=CHUNK)


def read_back(path: Path) -> tuple[int, str]:
    size, digested, past_the_cache = digest_past_cache(path, _sides()[1])
    if not past_the_cache:
        log.info("organize.read_back_cached", path_name=path.name)
    return size, digested


_WHOLE: ContextVar[bool] = ContextVar("whole_check", default=True)


@contextlib.contextmanager
def checking(*, whole: bool) -> Iterator[None]:
    token = _WHOLE.set(whole)
    try:
        yield
    finally:
        _WHOLE.reset(token)


def copy_is_right(staging: Path, source: Path, size: int, digest: str, *, whole: bool) -> bool:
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
    # quirk: A rename refuses a taken name on Windows, but replaces the file on other systems
    if os.name == "nt":
        os.rename(system_path(staging), system_path(destination))
        return
    os.link(system_path(staging), system_path(destination))  # pragma: no cover
    os.unlink(system_path(staging))  # pragma: no cover


def room_for(directory: Path, size: int) -> bool:
    return shutil.disk_usage(system_path(directory)).free > size


def _only_the_file_is_gone(path: Path) -> bool:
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
                f"Sift couldn't copy the file to the destination folder{because(failure)}."
            ) from failure

    async def _take_back(self, transfer: Transfer, staging: Path) -> None:
        await lanes.ask(staging, partial(_unlink_quietly, staging))
        await self._store.finish(transfer.id)
        log.info("organize.transfer_taken_back", transfer_id=transfer.id)

    async def _repoint(self, transfer: Transfer) -> Location | int:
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
            await self._store.finish(transfer.id)
            raise TransferRefused("That file isn't in your library anymore.")
        log.info("organize.transfer_repointed", transfer_id=transfer.id)
        return moved

    async def _repoint_archive(self, transfer: Transfer) -> int:
        moved = await self._content.relocate_archive(
            transfer.from_root_id,
            transfer.from_rel_path,
            to_root_id=transfer.to_root_id,
            to_rel_path=transfer.to_rel_path,
            folder_id=transfer.to_folder_id,
            then=TransferStore.repointed(transfer.id, now=self._now()),
        )
        if not moved:
            await self._store.finish(transfer.id)
            raise TransferRefused("The pictures in that .zip file aren't in your library anymore.")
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
        root = await self._library.get_root(root_id)
        if root is None:
            return None
        base = Path(root.abs_path)
        if not await lanes.ask(base / "any", partial(os.path.isdir, system_path(base))):
            return None
        try:
            return await lanes.ask(base / "any", partial(confine, base, base / rel_path))
        except PathEscape:  # pragma: no cover
            return None

    async def recover(self) -> int:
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
        while not stop.is_set():
            try:
                await self.recover()
            except Exception:
                log.exception("organize.transfer_settling_failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every)

    async def _settle(self, transfer: Transfer) -> bool:
        if transfer.step is Step.REPOINTED:
            if transfer.archive:
                await self._carry_memory(transfer)
            return await self._remove_first(transfer)
        target = await self._path(transfer.to_root_id, transfer.to_rel_path)
        if target is None:
            return False
        staging = target.parent / transfer.staging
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
        if await lanes.ask(target, partial(_size_of, target)) != transfer.size_bytes:
            await self._store.finish(transfer.id)
            log.warning("organize.transfer_target_gone", transfer_id=transfer.id)
            return True
        await self._repoint(transfer)
        return await self._remove_first(transfer)


async def carry_the_loose(
    source_dir: Path, target_dir: Path, token: str, kept: set[str]
) -> tuple[int, Stayed]:
    work = partial(carry_loose, source_dir, target_dir, token, kept)
    return await _between(source_dir / "any", target_dir / "any", work)


async def prune(directory: Path) -> bool:
    return await heard(directory, partial(prune_empty, directory))


def carry_loose(
    source_dir: Path, target_dir: Path, token: str, kept: set[str]
) -> tuple[int, Stayed]:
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
            f"Sift couldn't copy {source.name} to the destination folder{why}.",
            counted=f"Sift couldn't copy the files to the destination folder{why}.",
        ) from failure


def _walked(directory: Path, side: Waited) -> Iterator[tuple[str, list[str]]]:
    walk = os.walk(system_tree(directory))
    while True:
        with side:
            step = next(walk, None)
        if step is None:
            return
        yield plain_path(step[0]), step[2]


def prune_empty(directory: Path, side: Waited | None = None) -> bool:
    side = side or Waited()
    for here in sorted((one for one, _names in _walked(directory, side)), key=len, reverse=True):
        with side:
            remove_empty(Path(here))
    with side:
        return not os.path.lexists(system_path(directory))


def remove_empty(directory: Path) -> bool:
    if os.path.islink(system_path(directory)) or os.path.isjunction(system_path(directory)):
        return False
    try:
        os.rmdir(system_path(directory))
    except OSError:
        return False
    return True


def _whole(target: Path, transfer: Transfer, side: Waited) -> bool:
    try:
        return digest_of(target, side) == (transfer.size_bytes, transfer.digest)
    except OSError:
        return False
