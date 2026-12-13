# SPDX-License-Identifier: AGPL-3.0-or-later
"""Arrays handed between processes by the name of a shared-memory block, never by their bytes.

A frame or a prepared input crosses from one process to another as a name, a dtype and a shape
(`SharedArray`); the process that needs the pixels maps the block itself. Each process that holds
a block holds a `SharedBlock`, which is released exactly once: by its holder, or when it is
dropped. On Windows a block lives while any process has it open; elsewhere its name also lives
until its owner unlinks it, so the one owner (the process that asked for the work) unlinks it
when it lets go.

A block made by a worker for its answer (`share`) is held by the worker until the asker says it
has opened it (`claimed`), so there is never a moment with nobody holding it. A worker that ends
first takes its handles with it.
"""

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
    """Where an array is: the block's name, the dtype as numpy spells it, and the shape."""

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
        # An array somebody still holds keeps the mapping (and its handle) until it goes: the
        # arrays here hold the mapping itself, never the memoryview `close` can release under
        # them. Dropped here, it is unmapped with the last of them.
        memory._mmap = None  # type: ignore[attr-defined]
    if unlink:
        _unlink(memory)


def _unlink(memory: shared_memory.SharedMemory) -> None:
    if _POSIX:  # pragma: no cover (Windows removes a block with its last handle)
        with contextlib.suppress(FileNotFoundError):
            # nosemgrep: sift-no-file-removal-outside-delete-trash (a shared memory block of Sift's own)
            memory.unlink()


def _untracked(memory: shared_memory.SharedMemory) -> None:
    """The name no longer goes when this process ends: another process owns it now."""
    if _POSIX:  # pragma: no cover (Windows has no names to leave behind)
        resource_tracker.unregister(memory._name, "shared_memory")  # type: ignore[attr-defined]


# --- blocks kept for the next frame ----------------------------------------------------------------

#: How many bytes of let-go blocks this process keeps for the next frames. A new block's pages
#: are zeroed by the system as they are first written, which costs several times the copy.
KEPT_BYTES = 64 << 20

_KEPT: list[shared_memory.SharedMemory] = []
_KEPT_LOCK = threading.Lock()


def _unviewed(memory: shared_memory.SharedMemory) -> int:
    """References to the mapping while no array holds it (each array holds one more)."""
    return sys.getrefcount(memory._mmap)  # type: ignore[attr-defined]


def _kept_near(size: int) -> shared_memory.SharedMemory | None:
    with _KEPT_LOCK:
        for index, memory in enumerate(_KEPT):
            if size <= memory.size <= 2 * size:
                return _KEPT.pop(index)
    return None


def _keep_or_close(memory: shared_memory.SharedMemory, unviewed: int) -> None:
    """Kept for the next frame when nothing still looks at it and there is room; else closed."""
    if _unviewed(memory) == unviewed:
        with _KEPT_LOCK:
            if sum(one.size for one in _KEPT) + memory.size <= KEPT_BYTES:
                _KEPT.append(memory)
                return
    _close(memory, True)


def empty_kept() -> None:
    """Close every kept block: at the end, or when memory is wanted back."""
    with _KEPT_LOCK:
        kept = list(_KEPT)
        _KEPT.clear()
    for memory in kept:
        _close(memory, True)


atexit.register(empty_kept)


class SharedBlock:
    """A block this process holds, and the array in it. `release` lets go, once."""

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
        """A block holding a copy of `array`, owned by this process. With `keep`, a block let go
        earlier is used again when one is near the size, and this one is kept when let go."""
        contiguous = np.ascontiguousarray(array)
        size = max(1, contiguous.nbytes)
        memory = _kept_near(size) if keep else None
        if memory is None:
            # Tracked: where names outlive processes, the name goes if this process dies.
            memory = shared_memory.SharedMemory(create=True, size=size)
        described = SharedArray(memory.name, contiguous.dtype.str, tuple(contiguous.shape))
        block = cls(memory, described, owner=True, keep=keep)
        np.copyto(block.array, contiguous)
        return block

    @classmethod
    def open(cls, described: SharedArray, *, owner: bool = False) -> SharedBlock:
        """A block another process made, mapped here. `FileNotFoundError` when it is gone."""
        # Tracked when `owner` is set: the name goes with this process, where names outlive it.
        memory = shared_memory.SharedMemory(name=described.name, track=owner)
        return cls(memory, described, owner=owner)

    @property
    def array(self) -> np.ndarray:
        """The array, mapped; valid until the block is released."""
        if not self._finalizer.alive:
            raise ValueError("the block was released")
        dtype = np.dtype(self.described.dtype)
        count = int(np.prod(self.described.shape, dtype=np.int64))
        # From the mapping, which then cannot be closed under the array; `buf` would let it be.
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
    """A frame copied once into a block, for as many asks as the caller makes inside."""
    block = SharedBlock.create(array, keep=True)
    try:
        yield block
    finally:
        block.release()


# --- blocks a worker makes for its answer ---------------------------------------------------------

#: Blocks this process made for an answer, held until the asker has opened them.
_PENDING: dict[str, SharedBlock] = {}


def share(array: np.ndarray) -> SharedArray:
    """`array` in a new block, for a step's answer: the asker maps it rather than reading it."""
    # Tracked as it is made: until it is claimed, a worker that ends takes the name with it.
    block = SharedBlock.create(array)
    _PENDING[block.described.name] = block
    return block.described


def claimed(names: Iterable[str]) -> None:
    """The asker has opened these: let go of them here without removing them."""
    for name in names:
        block = _PENDING.pop(name, None)
        if block is None:
            continue
        _untracked(block._memory)
        block._finalizer.detach()
        _close(block._memory, False)


def forget(names: Iterable[str]) -> None:
    """Remove these blocks: the asker could not open them."""
    for name in names:
        block = _PENDING.pop(name, None)
        if block is not None:
            block.release()


def unclaimed() -> list[str]:
    return list(_PENDING)


def forget_unclaimed() -> None:
    """Remove every block nobody claimed: the asker failed before it opened them."""
    for name in list(_PENDING):
        _PENDING.pop(name).release()


# --- an answer's blocks, on the asking side ---------------------------------------------------------


def blocks_in(value: Any) -> list[Any]:
    """Every `SharedArray` or `SharedBlock` inside a value."""
    if isinstance(value, SharedArray | SharedBlock):
        return [value]
    if isinstance(value, Mapping):
        return [one for inner in value.values() for one in blocks_in(inner)]
    if isinstance(value, list | tuple):
        return [one for inner in value for one in blocks_in(inner)]
    return []


def opened(value: Any) -> Any:
    """The value with every `SharedArray` in it opened here as an owned `SharedBlock`. On a
    failure every block opened so far is released before the error is raised."""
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
