# SPDX-License-Identifier: AGPL-3.0-or-later
"""Proving a path is inside a directory, fail-closed: what will not resolve is an escape."""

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

# A flag, so mypy checks both platforms' branches on either host.
_WINDOWS = sys.platform == "win32"


# Absent on Windows, where a named pipe has no path form; callers test S_ISREG on the open fd.
O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


class PathEscape(Exception):
    """A candidate path does not resolve to somewhere inside its root."""


def confine(root: Path, candidate: Path) -> Path:
    """`candidate` resolved and proved inside `root`, else `PathEscape`; a symlink loop escapes."""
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
    """Whether this path's filesystem is mounted read-only; unanswerable reads as read-only."""
    flag = _volume_readonly(path)
    return True if flag is None else flag


def _volume_readonly(path: Path) -> bool | None:
    """The volume's own read-only flag, or None where nothing answered the question."""
    if _WINDOWS:
        return _windows_volume_is_readonly(path)
    try:
        # `statvfs` is absent on Windows, so the ignore is needed there and unused in CI.
        return bool(os.statvfs(system_path(path)).f_flag & os.ST_RDONLY)  # type: ignore[attr-defined, unused-ignore]
    except OSError:
        return None


def _windows_volume_is_readonly(path: Path) -> bool | None:
    """The same question on Windows, from the volume's own read-only flag; None unanswered."""
    FILE_READ_ONLY_VOLUME = 0x0008_0000
    try:
        # Asked first, so a deleted folder is unanswered as on POSIX.
        os.stat(system_path(path))

        # `WinDLL` is absent off Windows, so the ignore carries both codes for both hosts.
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


#: What a caller is about to create. Windows allows each on its own: an ordinary account may
#: create folders at the top of C: and no files.
Making = Literal["file", "folder"]

#: The Windows right each one needs.
_RIGHT_TO_ADD: Mapping[Making, int] = {"file": 0x2, "folder": 0x4}

#: How the folder is opened to ask: as a folder, and for a new folder with backup intent too,
#: since Windows creates folders that way and files without it.
_OPENED_AS: Mapping[Making, int] = {"file": 0x1, "folder": 0x4001}

#: The Windows right to delete, which it also gives for a right to delete in the folder; and how a
#: file or a folder is opened to ask: itself, where it is a link, and with backup intent, as
#: Windows opens it to delete.
_RIGHT_TO_DELETE, _OPENED_ITSELF = 0x10000, 0x20_4000

#: Windows' refusals: access denied, a write-protected disk, and a share's own no.
_NOT_ALLOWED = frozenset({5, 19, 65})

#: Another program holds the folder. Windows asks this after the permission, and it stops no file.
_SHARING_VIOLATION = 32


def _may_create(path: Path, making: Making) -> bool:
    """Whether this account may create a file or a folder in here, asked without creating one."""
    if _WINDOWS:
        return _windows_allows(path, _RIGHT_TO_ADD[making], _OPENED_AS[making])
    return os.access(system_path(path), os.W_OK)


@waits_on_storage
def may_delete(path: Path) -> bool:
    """Ask if Windows would delete this for Sift, deleting nothing; elsewhere no. Blocking."""
    if not _WINDOWS or mount_is_readonly(path.parent):
        return False
    return _windows_allows(path, _RIGHT_TO_DELETE, _OPENED_ITSELF)


#: NtCreateFile's two structures, made once: ctypes keeps every pointer type it is given.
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
    """Windows' own permission check, made by opening the file or folder with the right asked for.
    `os.access` says yes there for every folder. Asked of NtCreateFile because CreateFileW opens a
    folder only for backup, which lets an elevated Sift past permissions its writes are held to.
    Deleting is asked of each file (`may_delete`): Modify gives it there, not on the folder."""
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
    """Whether Sift could create this in the folder now, proved without writing. Blocking."""
    return writability(path, making=making) == "writable"


#: Why a folder can or cannot be written in now: it can; it is not there ("missing"); the drive
#: under it did not answer ("silent"); its disk is read-only; or this account may not write there.
Writability = Literal["writable", "missing", "silent", "read_only", "not_allowed"]


@waits_on_storage
def writability(path: Path, *, making: Making = "file") -> Writability:
    """Whether Sift may write in this folder, with the reason for a no. Blocking."""
    where = presence(path)
    if where != "here":
        return where
    flag = _volume_readonly(path)
    if flag is None:
        # There a moment ago and silent now: the folder is present, so only its drive is in doubt.
        return "silent" if presence(path) != "here" else "read_only"
    if flag:
        return "read_only"
    if _may_create(path, making):
        return "writable"
    # Asked again, as the drive can go silent during the check.
    where = presence(path)
    return "not_allowed" if where == "here" else where


def same_filesystem(one: Path, other: Path) -> bool:
    """Whether two paths share a filesystem, so a move is a rename; unanswerable reads as no."""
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


#: Windows codes for a share that did not answer; only 2 means the file is not there.
_NOTHING_ANSWERED = frozenset({53, 64, 1231})

#: A missing drive or a gone folder; the root is asked to tell which.
_PATH_NOT_FOUND = 3


def is_absence(error: OSError, *, under: Path | None = None) -> bool:
    """Whether an error means the file is not there, rather than a problem of access."""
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


#: It answers; nothing answered ("silent"); or the drive answered without it ("missing").
Presence = Literal["here", "silent", "missing"]


@waits_on_storage
def presence(path: Path) -> Presence:
    """Whether a folder is here, missing, or silent behind a drive that did not answer."""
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
