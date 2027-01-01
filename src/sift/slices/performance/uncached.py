# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import mmap
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from sift.kernel.long_paths import system_path
from sift.kernel.uncached import ALIGN as ALIGN
from sift.kernel.uncached import AVAILABLE as AVAILABLE


def read(path: Path, places: Sequence[int], size: int) -> int:
    buffer = mmap.mmap(-1, size)
    try:
        return _read(path, places, buffer)
    finally:
        buffer.close()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    from sift.kernel.uncached import OPEN_UNBUFFERED as _OPEN
    from sift.kernel.uncached import kernel32 as _kernel32

    def _read(path: Path, places: Sequence[int], buffer: mmap.mmap) -> int:
        kernel32 = _kernel32()
        handle = kernel32.CreateFileW(system_path(path), *_OPEN)
        if handle is None or handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        target = (ctypes.c_char * len(buffer)).from_buffer(buffer)
        try:
            read = 0
            came = wintypes.DWORD(0)
            for place in places:
                if not kernel32.SetFilePointerEx(handle, place, None, 0) or not kernel32.ReadFile(
                    handle, ctypes.addressof(target), len(buffer), ctypes.byref(came), None
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                read += came.value
            return read
        finally:
            del target
            kernel32.CloseHandle(handle)

    _PERFORMANCE = 0x70020
    _COUNTERS_SIZE = 88

    def moved(storage: str) -> int | None:
        bare = storage.rstrip("\\/")
        if len(bare) != 2 or bare[1] != ":" or not bare[0].isalpha():
            return None
        kernel32 = _kernel32()
        handle = kernel32.CreateFileW(system_path(f"\\\\.\\{bare}"), 0, 3, None, 3, 0, None)
        if handle is None or handle == wintypes.HANDLE(-1).value:
            return None
        counters = ctypes.create_string_buffer(_COUNTERS_SIZE)
        came = wintypes.DWORD(0)
        try:
            if not kernel32.DeviceIoControl(
                handle, _PERFORMANCE, None, 0, counters, _COUNTERS_SIZE, ctypes.byref(came), None
            ):
                return None
        finally:
            kernel32.CloseHandle(handle)
        return int.from_bytes(counters.raw[0:8], "little") + int.from_bytes(
            counters.raw[8:16], "little"
        )

else:  # pragma: no cover

    def moved(storage: str) -> int | None:
        del storage
        return None

    def _read(path: Path, places: Sequence[int], buffer: mmap.mmap) -> int:
        descriptor = os.open(system_path(path), os.O_RDONLY)
        try:
            read = 0
            for place in places:
                os.posix_fadvise(descriptor, place, len(buffer), os.POSIX_FADV_DONTNEED)
                read += os.preadv(descriptor, [buffer], place)
            return read
        finally:
            os.close(descriptor)
