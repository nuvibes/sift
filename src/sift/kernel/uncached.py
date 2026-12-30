# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading a file straight from its disk, past this machine's cache.

A read that the system answers from memory says nothing about the disk: a benchmark would measure
memory, and a copy read back to be checked would be compared with itself. Windows opens the file
unbuffered; elsewhere each stretch is dropped from the cache before it is read. Where neither can be
done the read is an ordinary one, and `digest` says which it was.
"""

from __future__ import annotations

import mmap
import os
import sys
from functools import cache
from pathlib import Path

from blake3 import blake3

from sift.kernel.long_paths import system_path

#: Places and sizes are on this boundary, which an unbuffered read needs.
ALIGN = 4096

#: Whether this system can read past its cache at all.
AVAILABLE = sys.platform == "win32" or hasattr(os, "posix_fadvise")

#: How much is read at a time: a whole number of `ALIGN`.
STRETCH = 4 * 1024 * 1024


def digest(path: Path, *, stretch: int = STRETCH) -> tuple[int, str, bool]:
    """The size and digest of the whole file as its disk holds it, and whether the read went past
    the cache. Blocking."""
    buffer = mmap.mmap(-1, stretch)  # page aligned, as an unbuffered read needs
    try:
        answer = _uncached(path, buffer)
    finally:
        buffer.close()
    if answer is not None:
        return answer[0], answer[1], True
    size, digested = _ordinary(path, stretch)
    return size, digested, False


def ends(path: Path, *, span: int = STRETCH) -> tuple[int, bytes, bytes, bool]:
    """The size of a file, its first and its last `span` bytes as its disk holds them (the
    whole file, twice, when it is shorter), and whether the reads went past the cache. Blocking."""
    size = os.stat(system_path(path)).st_size
    tail_from = max(0, size - span)
    aligned = tail_from - tail_from % ALIGN
    buffer = mmap.mmap(-1, span + ALIGN)  # page aligned, a whole number of ALIGN
    try:
        head = _range(path, buffer, 0)
        tail = _range(path, buffer, aligned)
    finally:
        buffer.close()
    if head is not None and tail is not None:
        return size, head[: min(size, span)], tail[tail_from - aligned :], True
    with open(system_path(path), "rb") as reading:
        first = reading.read(span)
        reading.seek(tail_from)
        return size, first, reading.read(), False


def _ordinary(path: Path, stretch: int) -> tuple[int, str]:
    hasher = blake3()
    size = 0
    with open(system_path(path), "rb") as reading:
        while chunk := reading.read(stretch):
            hasher.update(chunk)
            size += len(chunk)
    return size, hasher.hexdigest()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    @cache
    def kernel32() -> ctypes.WinDLL:
        """The system calls an unbuffered read needs, with their argument types declared."""
        library = ctypes.WinDLL("kernel32", use_last_error=True)
        library.CreateFileW.restype = wintypes.HANDLE
        library.CreateFileW.argtypes = (
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        )
        library.SetFilePointerEx.argtypes = (
            wintypes.HANDLE,
            ctypes.c_longlong,
            wintypes.LPVOID,
            wintypes.DWORD,
        )
        library.ReadFile.argtypes = (
            wintypes.HANDLE,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        )
        library.CloseHandle.argtypes = (wintypes.HANDLE,)
        library.DeviceIoControl.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        )
        return library

    #: Read access, every share mode, an existing file, and no buffering by the system.
    OPEN_UNBUFFERED = (0x80000000, 7, None, 3, 0x20000000, None)

    def _uncached(path: Path, buffer: mmap.mmap) -> tuple[int, str] | None:
        """None where the file cannot be opened unbuffered, which an ordinary read then answers."""
        library = kernel32()
        handle = library.CreateFileW(system_path(path), *OPEN_UNBUFFERED)
        if handle is None or handle == wintypes.HANDLE(-1).value:
            return None
        target = (ctypes.c_char * len(buffer)).from_buffer(buffer)
        try:
            hasher = blake3()
            size = 0
            came = wintypes.DWORD(0)
            while True:
                if not library.ReadFile(
                    handle, ctypes.addressof(target), len(buffer), ctypes.byref(came), None
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                hasher.update(buffer[: came.value])
                size += came.value
                # A short read is the end: past it an unbuffered read would start off its boundary.
                if came.value < len(buffer):
                    return size, hasher.hexdigest()
        finally:
            del target
            library.CloseHandle(handle)

    def _range(path: Path, buffer: mmap.mmap, offset: int) -> bytes | None:
        """Up to a buffer's worth from `offset`, on the boundary, past the cache; None where the
        file cannot be opened unbuffered."""
        library = kernel32()
        handle = library.CreateFileW(system_path(path), *OPEN_UNBUFFERED)
        if handle is None or handle == wintypes.HANDLE(-1).value:
            return None
        target = (ctypes.c_char * len(buffer)).from_buffer(buffer)
        try:
            if not library.SetFilePointerEx(handle, offset, None, 0):
                raise ctypes.WinError(ctypes.get_last_error())
            came = wintypes.DWORD(0)
            if not library.ReadFile(
                handle, ctypes.addressof(target), len(buffer), ctypes.byref(came), None
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return bytes(buffer[: came.value])
        finally:
            del target
            library.CloseHandle(handle)

else:  # pragma: no cover (the suite runs on Windows)

    def _range(path: Path, buffer: mmap.mmap, offset: int) -> bytes | None:
        if not hasattr(os, "posix_fadvise"):
            return None
        descriptor = os.open(system_path(path), os.O_RDONLY)
        try:
            os.posix_fadvise(descriptor, offset, len(buffer), os.POSIX_FADV_DONTNEED)
            came = os.preadv(descriptor, [buffer], offset)
            return bytes(buffer[:came])
        finally:
            os.close(descriptor)

    def _uncached(path: Path, buffer: mmap.mmap) -> tuple[int, str] | None:
        if not hasattr(os, "posix_fadvise"):
            return None
        descriptor = os.open(system_path(path), os.O_RDONLY)
        try:
            hasher = blake3()
            size = 0
            while True:
                os.posix_fadvise(descriptor, size, len(buffer), os.POSIX_FADV_DONTNEED)
                came = os.preadv(descriptor, [buffer], size)
                hasher.update(buffer[:came])
                size += came
                if came < len(buffer):
                    return size, hasher.hexdigest()
        finally:
            os.close(descriptor)
