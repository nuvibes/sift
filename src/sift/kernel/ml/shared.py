# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Windows frees shared memory as its last handle closes, where other systems keep it until it is unlinked

from __future__ import annotations

import atexit
import contextlib
import dataclasses
import sys
import threading
import weakref
from collections.abc import Iterable, Iterator, Mapping
from multiprocessing import resource_tracker, shared_memory
from typing import Any

import numpy as np

__all__ = [
    "SharedArray",
    "SharedBlock",
    "blocks_in",
    "claimed",
    "empty_kept",
    "forget",
    "forget_unclaimed",
    "opened",
    "place",
    "release_all",
    "share",
    "unclaimed",
]

_POSIX = sys.platform != "win32"


@dataclasses.dataclass(frozen=True, slots=True)
class SharedArray:
    name: str
    dtype: str
    shape: tuple[int, ...]

    @property
    def nbytes(self) -> int:
        return int(np.prod(self.shape, dtype=np.int64)) * np.dtype(self.dtype).itemsize


def _close(memory: shared_memory.SharedMemory, unlink: bool) -> None:
    try:
        memory.close()
    except BufferError:
        # quirk: Python's SharedMemory.close raises BufferError while an array still stands on its mapping
        memory._mmap = None  # type: ignore[attr-defined]
    if unlink:
        _unlink(memory)


def _unlink(memory: shared_memory.SharedMemory) -> None:
    if _POSIX:  # pragma: no cover
        with contextlib.suppress(FileNotFoundError):
            # nosemgrep: sift-no-file-removal-outside-delete-trash
            memory.unlink()


def _untracked(memory: shared_memory.SharedMemory) -> None:
    if _POSIX:  # pragma: no cover
        resource_tracker.unregister(memory._name, "shared_memory")  # type: ignore[attr-defined]


KEPT_BYTES = 64 << 20

_KEPT: list[shared_memory.SharedMemory] = []
_KEPT_LOCK = threading.Lock()


def _unviewed(memory: shared_memory.SharedMemory) -> int:
    return sys.getrefcount(memory._mmap)  # type: ignore[attr-defined]


def _kept_near(size: int) -> shared_memory.SharedMemory | None:
    with _KEPT_LOCK:
        for index, memory in enumerate(_KEPT):
            if size <= memory.size <= 2 * size:
                return _KEPT.pop(index)
    return None


def _keep_or_close(memory: shared_memory.SharedMemory, unviewed: int) -> None:
    if _unviewed(memory) == unviewed:
        with _KEPT_LOCK:
            if sum(one.size for one in _KEPT) + memory.size <= KEPT_BYTES:
                _KEPT.append(memory)
                return
    _close(memory, True)


def empty_kept() -> None:
    with _KEPT_LOCK:
        kept = list(_KEPT)
        _KEPT.clear()
    for memory in kept:
        _close(memory, True)


atexit.register(empty_kept)


class SharedBlock:
    def __init__(
        self,
        memory: shared_memory.SharedMemory,
        described: SharedArray,
        *,
        owner: bool,
        keep: bool = False,
    ) -> None:
        self._memory = memory
        self.described = described
        self._finalizer: weakref.finalize[Any, Any]
        if keep:
            self._finalizer = weakref.finalize(self, _keep_or_close, memory, _unviewed(memory))
        else:
            self._finalizer = weakref.finalize(self, _close, memory, owner)

    @classmethod
    def create(cls, array: np.ndarray, *, keep: bool = False) -> SharedBlock:
        contiguous = np.ascontiguousarray(array)
        size = max(1, contiguous.nbytes)
        memory = _kept_near(size) if keep else None
        if memory is None:
            memory = shared_memory.SharedMemory(create=True, size=size)
        described = SharedArray(memory.name, contiguous.dtype.str, tuple(contiguous.shape))
        block = cls(memory, described, owner=True, keep=keep)
        np.copyto(block.array, contiguous)
        return block

    @classmethod
    def open(cls, described: SharedArray, *, owner: bool = False) -> SharedBlock:
        memory = shared_memory.SharedMemory(name=described.name, track=owner)
        return cls(memory, described, owner=owner)

    @property
    def array(self) -> np.ndarray:
        if not self._finalizer.alive:
            raise ValueError("the block was released")
        dtype = np.dtype(self.described.dtype)
        count = int(np.prod(self.described.shape, dtype=np.int64))
        flat = np.frombuffer(self._memory._mmap, dtype=dtype, count=count)  # type: ignore[attr-defined]
        return flat.reshape(self.described.shape)

    @property
    def shape(self) -> tuple[int, ...]:
        return self.described.shape

    @property
    def dtype(self) -> np.dtype[Any]:
        return np.dtype(self.described.dtype)

    @property
    def released(self) -> bool:
        return not self._finalizer.alive

    def release(self) -> None:
        self._finalizer()

    def __enter__(self) -> SharedBlock:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


@contextlib.contextmanager
def place(array: np.ndarray) -> Iterator[SharedBlock]:
    block = SharedBlock.create(array, keep=True)
    try:
        yield block
    finally:
        block.release()


_PENDING: dict[str, SharedBlock] = {}


def share(array: np.ndarray) -> SharedArray:
    block = SharedBlock.create(array)
    _PENDING[block.described.name] = block
    return block.described


def claimed(names: Iterable[str]) -> None:
    for name in names:
        block = _PENDING.pop(name, None)
        if block is None:
            continue
        _untracked(block._memory)
        block._finalizer.detach()
        _close(block._memory, False)


def forget(names: Iterable[str]) -> None:
    for name in names:
        block = _PENDING.pop(name, None)
        if block is not None:
            block.release()


def unclaimed() -> list[str]:
    return list(_PENDING)


def forget_unclaimed() -> None:
    for name in list(_PENDING):
        _PENDING.pop(name).release()


def blocks_in(value: Any) -> list[Any]:
    if isinstance(value, SharedArray | SharedBlock):
        return [value]
    if isinstance(value, Mapping):
        return [one for inner in value.values() for one in blocks_in(inner)]
    if isinstance(value, list | tuple):
        return [one for inner in value for one in blocks_in(inner)]
    return []


def opened(value: Any) -> Any:
    held: list[SharedBlock] = []

    def walk(one: Any) -> Any:
        if isinstance(one, SharedArray):
            block = SharedBlock.open(one, owner=True)
            held.append(block)
            return block
        if isinstance(one, Mapping):
            return {key: walk(inner) for key, inner in one.items()}
        if isinstance(one, list | tuple):
            return [walk(inner) for inner in one]
        return one

    try:
        return walk(value)
    except BaseException:
        for block in held:
            block.release()
        raise


def release_all(value: Any) -> None:
    for block in blocks_in(value):
        if isinstance(block, SharedBlock):
            block.release()
