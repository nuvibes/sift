# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from sift.kernel.long_paths import plain_path, real_path, system_path

# quirk: mypy calls the other branch of a literal sys.platform comparison unreachable
_WINDOWS = sys.platform == "win32"

REMOTE_FILESYSTEMS = frozenset(
    {
        "9p",
        "afs",
        "ceph",
        "cifs",
        "coda",
        "fuse.sshfs",
        "fuse.rclone",
        "fuse.s3fs",
        "fuseblk",
        "ftpfs",
        "gfs2",
        "glusterfs",
        "lustre",
        "ncpfs",
        "nfs",
        "nfs4",
        "smb2",
        "smb3",
        "smbfs",
        "sshfs",
    }
)

_MOUNTS = Path("/proc/self/mounts")
_SYS_BLOCK = Path("/sys/block")

_DRIVE_REMOTE = 4
_DRIVE_FIXED = 3


@dataclass(frozen=True, slots=True)
class Mount:
    point: str
    kind: str
    source: str


def _mount_table() -> list[Mount]:
    try:
        raw = _MOUNTS.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found: list[Mount] = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        point = parts[1].replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n")
        found.append(Mount(point=point, kind=parts[2].lower(), source=parts[0]))
    found.sort(key=lambda mount: len(mount.point), reverse=True)
    return found


def _covering_mount(path: Path) -> Mount | None:
    try:
        target = real_path(path)
    except OSError:
        return None
    as_text = str(target).replace(os.sep, "/")
    for mount in _mount_table():
        if (
            as_text == mount.point
            or as_text.startswith(mount.point.rstrip("/") + "/")
            or mount.point == "/"
        ):
            return mount
    return None


def _volume_root(path: Path) -> str | None:
    import ctypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]

        volume = ctypes.create_unicode_buffer(261)
        if not kernel32.GetVolumePathNameW(system_path(path), volume, len(volume)):
            return None
        return plain_path(volume.value) or None
    # quirk: ctypes raises ArgumentError, which is not a ValueError, for a path with a NUL in it
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return None


def _drive_type(path: Path) -> int | None:
    import ctypes

    root = _volume_root(path)
    if root is None:
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        return int(kernel32.GetDriveTypeW(root))
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return None


def filesystem_of(path: Path) -> str | None:
    mount = _covering_mount(path)
    return None if mount is None else mount.kind


@dataclass(frozen=True, slots=True)
class Storage:
    key: str
    remote: bool


def storage_of(path: Path) -> Storage:
    return storage_of_known(path)[0]


def storage_of_known(path: Path) -> tuple[Storage, bool]:
    if _WINDOWS:
        try:
            target = real_path(path)
        except OSError:
            target = path
        root = _volume_root(target)
        if root is None:
            drive = os.path.splitdrive(str(target))[0]
            return Storage(key=(drive + os.sep) if drive else os.sep, remote=False), False
        return Storage(key=root, remote=_drive_type(target) == _DRIVE_REMOTE), True

    mount = _covering_mount(path)
    if mount is None:
        return Storage(key="/", remote=False), False
    return Storage(key=mount.point, remote=is_remote(path)), True


_QUERY_PROPERTY = 0x2D1400
_SEEK_PENALTY_PROPERTY = 7
_OPEN_EXISTING = 3
_SHARE_READ_WRITE = 0x3


def seek_penalty_of(storage: Storage) -> bool | None:
    if storage.remote:
        return None
    if _WINDOWS:
        return _windows_seek_penalty(storage.key)
    return _linux_seek_penalty(storage.key)


def _windows_seek_penalty(root: str) -> bool | None:
    import ctypes
    from ctypes import wintypes

    device = root.rstrip("\\")
    if len(device) == 2 and device[1] == ":":
        device = "\\\\.\\" + device
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        handle = kernel32.CreateFileW(
            system_path(device), 0, _SHARE_READ_WRITE, None, _OPEN_EXISTING, 0, None
        )
        if handle in (None, wintypes.HANDLE(-1).value):
            return None
        try:
            query = (ctypes.c_uint32 * 3)(_SEEK_PENALTY_PROPERTY, 0, 0)
            answer = (ctypes.c_uint32 * 3)()
            returned = wintypes.DWORD()
            ok = kernel32.DeviceIoControl(
                wintypes.HANDLE(handle),
                _QUERY_PROPERTY,
                ctypes.byref(query),
                ctypes.sizeof(query),
                ctypes.byref(answer),
                ctypes.sizeof(answer),
                ctypes.byref(returned),
                None,
            )
        finally:
            kernel32.CloseHandle(wintypes.HANDLE(handle))
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
        return None
    if not ok or returned.value < 9:
        return None
    return bool(answer[2] & 0xFF)


def _linux_seek_penalty(point: str) -> bool | None:
    mount = next((one for one in _mount_table() if one.point == point), None)
    if mount is None or not mount.source.startswith("/dev/"):
        return None
    name = Path(mount.source).name
    for candidate in (name, name.rstrip("0123456789"), name.rstrip("0123456789").removesuffix("p")):
        rotational = _SYS_BLOCK / candidate / "queue" / "rotational"
        try:
            return rotational.read_text(encoding="ascii").strip() == "1"
        except OSError:
            continue
    return None


def on_a_fixed_disk(folder: Path) -> bool:
    if not _WINDOWS:
        return False
    try:
        target = real_path(folder, strict=True)
    except OSError:
        return False
    root = _volume_root(target) or ""
    return len(root) == len("C:\\") and _drive_type(target) == _DRIVE_FIXED


def is_remote(path: Path) -> bool:
    if _WINDOWS:
        try:
            target = real_path(path)
        except OSError:
            return False
        return _drive_type(target) == _DRIVE_REMOTE

    kind = filesystem_of(path)
    if kind is None:
        return False
    if kind in REMOTE_FILESYSTEMS:
        return True
    return kind.startswith("fuse.") and kind in REMOTE_FILESYSTEMS
