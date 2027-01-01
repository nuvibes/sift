# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ctypes
import os
import stat
import sys
from collections.abc import Mapping
from ctypes import wintypes
from pathlib import Path
from typing import Literal

from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, system_path
from sift.kernel.threads import waits_on_storage

log = get_logger(__name__)

_WINDOWS = sys.platform == "win32"


O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


class PathEscape(Exception):
    pass


def confine(root: Path, candidate: Path) -> Path:
    try:
        resolved_root = real_path(root)
        resolved = real_path(candidate)
    except (OSError, RuntimeError, ValueError) as exc:
        raise PathEscape(f"{candidate} does not resolve") from exc
    if os.path.islink(system_path(resolved)):
        raise PathEscape(f"{candidate} does not resolve")
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise PathEscape(f"{candidate} is not inside {root}")
    return resolved


def mount_is_readonly(path: Path) -> bool:
    flag = _volume_readonly(path)
    return True if flag is None else flag


def _volume_readonly(path: Path) -> bool | None:
    if _WINDOWS:
        return _windows_volume_is_readonly(path)
    try:
        return bool(os.statvfs(system_path(path)).f_flag & os.ST_RDONLY)  # type: ignore[attr-defined, unused-ignore]
    except OSError:
        return None


def _windows_volume_is_readonly(path: Path) -> bool | None:
    FILE_READ_ONLY_VOLUME = 0x0008_0000
    try:
        os.stat(system_path(path))

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]

        volume = ctypes.create_unicode_buffer(max(261, len(str(path)) + 16))
        if not kernel32.GetVolumePathNameW(system_path(path), volume, len(volume)):
            return None

        flags = wintypes.DWORD()
        got = kernel32.GetVolumeInformationW(
            volume, None, 0, None, None, ctypes.byref(flags), None, 0
        )
        if not got:
            return None
        return bool(flags.value & FILE_READ_ONLY_VOLUME)
    except (OSError, AttributeError, ValueError):
        return None


# quirk: Windows lets an ordinary account create folders at the top of C: but no files
Making = Literal["file", "folder"]

_RIGHT_TO_ADD: Mapping[Making, int] = {"file": 0x2, "folder": 0x4}

_OPENED_AS: Mapping[Making, int] = {"file": 0x1, "folder": 0x4001}

_RIGHT_TO_DELETE, _OPENED_ITSELF = 0x10000, 0x20_4000

_NOT_ALLOWED = frozenset({5, 19, 65})

_SHARING_VIOLATION = 32


def _may_create(path: Path, making: Making) -> bool:
    if _WINDOWS:
        return _windows_allows(path, _RIGHT_TO_ADD[making], _OPENED_AS[making])
    return os.access(system_path(path), os.W_OK)


@waits_on_storage
def may_delete(path: Path) -> bool:
    if not _WINDOWS or mount_is_readonly(path.parent):
        return False
    return _windows_allows(path, _RIGHT_TO_DELETE, _OPENED_ITSELF)


class _UnicodeString(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.USHORT),
        ("MaximumLength", wintypes.USHORT),
        ("Buffer", ctypes.c_void_p),
    ]


class _ObjectAttributes(ctypes.Structure):
    _fields_ = [
        ("Length", wintypes.ULONG),
        ("RootDirectory", wintypes.HANDLE),
        ("ObjectName", ctypes.POINTER(_UnicodeString)),
        ("Attributes", wintypes.ULONG),
        ("SecurityDescriptor", ctypes.c_void_p),
        ("SecurityQualityOfService", ctypes.c_void_p),
    ]


def _windows_allows(path: Path, right: int, opened_as: int) -> bool:
    # quirk: CreateFileW opens a folder only for backup, which lets an elevated program past its permissions
    OBJ_CASE_INSENSITIVE = 0x40
    SHARE_ALL = 0x7
    FILE_OPEN = 1
    pointer, ulong = ctypes.c_void_p, wintypes.ULONG
    try:
        ntdll = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined, unused-ignore]
        ntdll.RtlDosPathNameToNtPathName_U.argtypes = [wintypes.LPCWSTR, pointer, pointer, pointer]
        ntdll.RtlDosPathNameToNtPathName_U.restype = wintypes.BOOLEAN
        ntdll.RtlFreeUnicodeString.argtypes = [pointer]
        ntdll.RtlFreeUnicodeString.restype = None
        ntdll.NtCreateFile.argtypes = [
            *(pointer, ulong, pointer, pointer, pointer),
            *(ulong, ulong, ulong, ulong, pointer, ulong),
        ]
        ntdll.NtCreateFile.restype = ctypes.c_long
        ntdll.NtClose.argtypes = [wintypes.HANDLE]
        ntdll.RtlNtStatusToDosError.argtypes = [ctypes.c_long]
        ntdll.RtlNtStatusToDosError.restype = ulong

        name = _UnicodeString()
        if not ntdll.RtlDosPathNameToNtPathName_U(
            system_path(path), ctypes.byref(name), None, None
        ):
            raise OSError("Windows cannot read this path")
        try:
            asked = _ObjectAttributes(
                ctypes.sizeof(_ObjectAttributes), None, ctypes.pointer(name), OBJ_CASE_INSENSITIVE
            )
            handle = wintypes.HANDLE()
            answer = (ctypes.c_void_p * 2)()
            status = ntdll.NtCreateFile(
                ctypes.byref(handle),
                right,
                ctypes.byref(asked),
                ctypes.byref(answer),
                None,
                0,
                SHARE_ALL,
                FILE_OPEN,
                opened_as,
                None,
                0,
            )
        finally:
            ntdll.RtlFreeUnicodeString(ctypes.byref(name))
        if status >= 0:
            ntdll.NtClose(handle)
            return True
        code = ntdll.RtlNtStatusToDosError(status)
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError) as error:
        log.warning("paths.write_check_failed", path_name=path.name, error=str(error))
        return False
    if code == _SHARING_VIOLATION:
        return True
    if code not in _NOT_ALLOWED:
        log.warning("paths.write_check_failed", path_name=path.name, code=code)
    return False


def is_writable(path: Path, *, making: Making = "file") -> bool:
    return writability(path, making=making) == "writable"


Writability = Literal["writable", "missing", "silent", "read_only", "not_allowed"]


@waits_on_storage
def writability(path: Path, *, making: Making = "file") -> Writability:
    where = presence(path)
    if where != "here":
        return where
    flag = _volume_readonly(path)
    if flag is None:
        return "silent" if presence(path) != "here" else "read_only"
    if flag:
        return "read_only"
    if _may_create(path, making):
        return "writable"
    where = presence(path)
    return "not_allowed" if where == "here" else where


def same_filesystem(one: Path, other: Path) -> bool:
    try:
        return os.stat(system_path(one)).st_dev == os.stat(system_path(other)).st_dev
    except OSError:
        return False


__all__ = [
    "PathEscape",
    "Writability",
    "confine",
    "is_writable",
    "may_delete",
    "mount_is_readonly",
    "same_filesystem",
    "writability",
]


# quirk: Python raises FileNotFoundError for a share that did not answer, and only code 2 means no such file
_NOTHING_ANSWERED = frozenset({53, 64, 1231})

_PATH_NOT_FOUND = 3


def is_absence(error: OSError, *, under: Path | None = None) -> bool:
    if not isinstance(error, FileNotFoundError):
        return False
    code = getattr(error, "winerror", None)
    if code is None:
        return True
    if code == _PATH_NOT_FOUND:
        if under is None:
            return False
        try:
            os.stat(system_path(under))
        except OSError:
            return False
        return True
    return code not in _NOTHING_ANSWERED


Presence = Literal["here", "silent", "missing"]


@waits_on_storage
def presence(path: Path) -> Presence:
    try:
        found = os.stat(system_path(path))
    except OSError as error:
        if not is_absence(error, under=Path(path.anchor) if path.anchor else None):
            return "silent"
        if getattr(error, "winerror", None) is None:
            try:
                os.stat(system_path(path.parent))
            except OSError:
                return "silent"
        return "missing"
    return "here" if stat.S_ISDIR(found.st_mode) else "missing"
