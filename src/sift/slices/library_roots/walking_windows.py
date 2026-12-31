# SPDX-License-Identifier: AGPL-3.0-or-later
"""One folder listed by Windows' own large-fetch call, for the walk.

`os.scandir` asks for a folder a small buffer at a time; on a network share each buffer is a round
trip. `FIND_FIRST_EX_LARGE_FETCH` asks for larger ones. The answer carries the same find data
`scandir` reads its size and modification time from, so the walk learns exactly what it did.
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Iterator
from ctypes import wintypes
from functools import cache
from typing import Any, NamedTuple

from sift.kernel.long_paths import system_path

_INFO_BASIC = 1
_SEARCH_NAME_MATCH = 0
_LARGE_FETCH = 2
_NO_MORE_FILES = 18
_DIRECTORY = 0x10
_REPARSE_POINT = 0x400
#: A symbolic link and a junction: `scandir`'s walk descends neither nor reads them as files.
_LINKS = frozenset({0xA000000C, 0xA0000003})
#: 1601 to 1970, in the 100-nanosecond steps a FILETIME counts.
_EPOCH_STEPS = 116_444_736_000_000_000


class Found(NamedTuple):
    """A file's size and modification time, as `os.stat_result` names them."""

    st_size: int
    st_mtime_ns: int


class Entry(NamedTuple):
    """One name in a folder: a folder to descend, or a file with what its listing said of it."""

    name: str
    is_directory: bool
    found: Found


@cache
def _calls() -> Any:
    """kernel32's three find calls, typed."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
    data = ctypes.POINTER(wintypes.WIN32_FIND_DATAW)
    kernel32.FindFirstFileExW.restype = wintypes.HANDLE
    kernel32.FindFirstFileExW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        data,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    kernel32.FindNextFileW.restype = wintypes.BOOL
    kernel32.FindNextFileW.argtypes = [wintypes.HANDLE, data]
    kernel32.FindClose.restype = wintypes.BOOL
    kernel32.FindClose.argtypes = [wintypes.HANDLE]
    return kernel32


def _refused(directory: str) -> OSError:
    code = ctypes.get_last_error()
    return OSError(None, ctypes.FormatError(code), directory, code)  # type: ignore[attr-defined, unused-ignore]


def entries(directory: str) -> Iterator[Entry]:
    """Every name in one folder but links and junctions, in the order Windows lists them. Raises
    `OSError` as `os.scandir` does when the folder will not list."""
    kernel32 = _calls()
    data = wintypes.WIN32_FIND_DATAW()
    handle = kernel32.FindFirstFileExW(
        system_path(os.path.join(directory, "*")),
        _INFO_BASIC,
        ctypes.byref(data),
        _SEARCH_NAME_MATCH,
        None,
        _LARGE_FETCH,
    )
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise _refused(directory)
    try:
        while True:
            name = data.cFileName
            attributes = data.dwFileAttributes
            if name not in (".", "..") and not (
                attributes & _REPARSE_POINT and data.dwReserved0 in _LINKS
            ):
                written = data.ftLastWriteTime
                steps = (written.dwHighDateTime << 32 | written.dwLowDateTime) - _EPOCH_STEPS
                size = data.nFileSizeHigh << 32 | data.nFileSizeLow
                yield Entry(name, bool(attributes & _DIRECTORY), Found(size, steps * 100))
            if not kernel32.FindNextFileW(handle, ctypes.byref(data)):
                if ctypes.get_last_error() != _NO_MORE_FILES:
                    raise _refused(directory)
                return
    finally:
        kernel32.FindClose(handle)
