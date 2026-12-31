# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sending a folder or file to the Recycle Bin, only where the move really will be one."""

from __future__ import annotations

import ctypes
import os
import sys
from contextlib import suppress
from pathlib import Path

from sift.kernel.long_paths import listed, real_path, system_path


class NoRecycleBin(Exception):
    """The folder cannot be moved to a Recycle Bin, so it has been left where it is."""


#: `SHFileOperationW`'s own numbers (see SHFILEOPSTRUCTW).
_FO_DELETE = 0x0003
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400
_FOF_WANTNUKEWARNING = 0x4000
_DRIVE_FIXED = 3

#: `SHFileOperationW` takes no path of this many characters, whatever Windows is set to.
_EXPLORERS_LIMIT = 260


def _structures() -> tuple[type[ctypes.Structure], type[ctypes.Structure]]:
    """The two structures the calls take, built on Windows only (`wintypes` is Windows' own)."""
    from ctypes import wintypes

    class ShFileOp(ctypes.Structure):
        _fields_ = (
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        )

    class BinInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD),
            ("i64Size", ctypes.c_longlong),
            ("i64NumItems", ctypes.c_longlong),
        )

    return ShFileOp, BinInfo


def has_recycle_bin(place: Path) -> bool:  # pragma: no cover (asks this machine's Windows)
    """Whether `place` would go to a Recycle Bin if deleted: a fixed drive with a bin. Blocking."""
    if sys.platform != "win32":
        return False
    drive = real_path(place).anchor
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) != _DRIVE_FIXED:
        return False
    _operation, bininfo = _structures()
    info = bininfo()
    info.cbSize = ctypes.sizeof(bininfo)
    return bool(shell32.SHQueryRecycleBinW(ctypes.c_wchar_p(drive), ctypes.byref(info)) == 0)


def too_deep_for_the_bin(target: Path) -> bool:
    """Whether `target`, or anything in it, has a path longer than Explorer's own move takes: what
    it cannot put in the bin it may delete for good. Blocking."""
    waiting = [target]
    while waiting:
        here = waiting.pop()
        if len(str(here)) >= _EXPLORERS_LIMIT:
            return True
        if os.path.isdir(system_path(here)) and not os.path.isjunction(system_path(here)):
            with suppress(OSError):
                waiting += [path for path, _entry in listed(here)]
    return False


def to_recycle_bin(
    folder: Path,
) -> None:  # pragma: no cover (moves a real folder into this machine's bin)
    """Move `folder` to the Recycle Bin. Blocking. Raises `NoRecycleBin`. Never run by a test."""
    if sys.platform != "win32":
        raise NoRecycleBin(
            "Sift can't use the Recycle Bin on this device, so it didn't delete anything. If"
            f" you're sure, delete the library's folder yourself: {folder}"
        )
    target = real_path(folder)
    drive = target.anchor
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) != _DRIVE_FIXED:
        raise NoRecycleBin(
            "That library is on a network share or removable drive without a Recycle Bin, so"
            " deleting it would be permanent. Sift didn't delete anything."
        )
    shfileop, bininfo = _structures()
    info = bininfo()
    info.cbSize = ctypes.sizeof(bininfo)
    if shell32.SHQueryRecycleBinW(ctypes.c_wchar_p(drive), ctypes.byref(info)) != 0:
        raise NoRecycleBin(
            "Windows doesn't have a Recycle Bin on that library's drive, so Sift didn't"
            " delete anything."
        )
    if too_deep_for_the_bin(target):
        raise NoRecycleBin(
            "Sift didn't delete that library. It contains a file path that's too long for the"
            " Windows Recycle Bin."
        )
    operation = shfileop()
    operation.wFunc = _FO_DELETE
    # A list of paths, each ended by a NUL, and the list ended by one more.
    operation.pFrom = str(target) + "\0\0"
    operation.fFlags = (
        _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI | _FOF_WANTNUKEWARNING
    )
    failed = shell32.SHFileOperationW(ctypes.byref(operation))
    if failed or operation.fAnyOperationsAborted:
        raise NoRecycleBin(
            "Windows couldn't move the library to the Recycle Bin. Sift didn't delete anything."
        )
    if os.path.exists(system_path(target)):
        raise NoRecycleBin(
            "Windows only moved part of the library to the Recycle Bin. Restore that part,"
            " then try again."
        )
