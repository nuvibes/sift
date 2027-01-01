# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import shutil
import subprocess
import sys
from enum import StrEnum
from functools import cache
from typing import Any

from sift.kernel.long_lived import LongLivedChild as LongLivedChild
from sift.kernel.long_lived import start_long_lived as start_long_lived
from sift.kernel.subprocess_jobs import (
    _job_api,
)


class Priority(StrEnum):
    # quirk: Windows starves an idle-class process while a program in the foreground is busy

    NORMAL = "normal"

    BACKGROUND = "background"


_BACKGROUND_NICE = "19"

_IDLE_IO_CLASS = "3"


_UNIX_PRIORITY_TOOLS = sys.platform != "win32"


@cache
def _priority_tools() -> tuple[str | None, str | None]:
    # quirk: A nice found on Windows is foreign to it and parses ffmpeg's escaped filter arguments again
    if not _UNIX_PRIORITY_TOOLS:
        return None, None
    return shutil.which("nice"), shutil.which("ionice")


_BACKGROUND_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def creation_flags(priority: Priority) -> int:
    if priority is not Priority.BACKGROUND or _UNIX_PRIORITY_TOOLS:
        return 0
    return _BACKGROUND_CLASS


_PROCESS_IO_PRIORITY = 33
_PROCESS_PAGE_PRIORITY = 39
IO_PRIORITY_VERY_LOW = 0
MEMORY_PRIORITY_VERY_LOW = 1

_STEP_ASIDE_FAILED_LOGGED = False


@cache
def _process_api() -> Any:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    try:
        ntdll = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined, unused-ignore]
    except (OSError, AttributeError):
        return None
    ntdll.NtSetInformationProcess.restype = ctypes.c_long
    ntdll.NtSetInformationProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.ULONG,
    ]
    ntdll.NtQueryInformationProcess.restype = ctypes.c_long
    ntdll.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
    ]
    ntdll.NtResumeProcess.restype = ctypes.c_long
    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    return ntdll


def lower_disk_and_memory(handle: int, api: Any = None) -> bool:
    global _STEP_ASIDE_FAILED_LOGGED
    api = _process_api() if api is None else api
    if api is None:
        return False
    import ctypes

    wanted = (
        (_PROCESS_IO_PRIORITY, IO_PRIORITY_VERY_LOW),
        (_PROCESS_PAGE_PRIORITY, MEMORY_PRIORITY_VERY_LOW),
    )
    refused: list[int] = []
    for information, value in wanted:
        setting = ctypes.c_ulong(value)
        status = api.NtSetInformationProcess(
            handle, information, ctypes.byref(setting), ctypes.sizeof(setting)
        )
        if status != 0:
            refused.append(information)
    if refused and not _STEP_ASIDE_FAILED_LOGGED:
        _STEP_ASIDE_FAILED_LOGGED = True
        from sift.kernel.log import get_logger

        get_logger(__name__).warning("subprocess.background_priority_refused", classes=refused)
    return not refused


def read_disk_and_memory(handle: int, api: Any = None) -> tuple[int, int] | None:
    api = _process_api() if api is None else api
    if api is None:
        return None
    import ctypes
    from ctypes import wintypes

    answers: list[int] = []
    for information in (_PROCESS_IO_PRIORITY, _PROCESS_PAGE_PRIORITY):
        value = ctypes.c_ulong(0)
        written = wintypes.ULONG(0)
        status = api.NtQueryInformationProcess(
            handle, information, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(written)
        )
        if status != 0:
            return None
        answers.append(value.value)
    return answers[0], answers[1]


def step_aside(process: subprocess.Popen[bytes], priority: Priority = Priority.BACKGROUND) -> None:
    if priority is not Priority.BACKGROUND or _UNIX_PRIORITY_TOOLS:
        return
    handle = getattr(process, "_handle", None)
    if handle is not None:
        lower_disk_and_memory(int(handle))


_MAY_SET_PRIORITY = 0x0200 | 0x1000
_NORMAL_CLASS = getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0)


class PriorityHandle:
    def __init__(self, pid: int) -> None:
        self._handle: int | None = None
        if not _UNIX_PRIORITY_TOOLS and _job_api() is not None:
            self._handle = _job_api().OpenProcess(_MAY_SET_PRIORITY, False, pid) or None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def set(self, priority: Priority) -> bool:
        if self._handle is None:
            return False
        wanted = _BACKGROUND_CLASS if priority is Priority.BACKGROUND else _NORMAL_CLASS
        return bool(_job_api().SetPriorityClass(self._handle, wanted))

    def read(self) -> int | None:
        if self._handle is None:
            return None
        return int(_job_api().GetPriorityClass(self._handle)) or None

    def step_aside(self) -> bool:
        return self._handle is not None and lower_disk_and_memory(self._handle)

    def disk_and_memory(self) -> tuple[int, int] | None:
        return None if self._handle is None else read_disk_and_memory(self._handle)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            _job_api().CloseHandle(handle)


def launch_prefix(priority: Priority) -> list[str]:
    if priority is not Priority.BACKGROUND:
        return []

    nice, ionice = _priority_tools()
    prefix: list[str] = []
    if nice is not None:
        prefix += [nice, "-n", _BACKGROUND_NICE]
    if ionice is not None:
        prefix += [ionice, "-c", _IDLE_IO_CLASS]
    return prefix


# quirk: A media decoder that is refused memory retries for ever instead of failing

BACKGROUND_MEMORY_SHARE = 4

ASSUMED_MACHINE_MEMORY = 8 << 30

_machine_memory: int | None = None


def set_machine_memory(total_bytes: int | None) -> None:
    global _machine_memory
    _machine_memory = total_bytes if total_bytes is not None and total_bytes > 0 else None


def background_memory_limit() -> int | None:
    if _machine_memory is None:
        return None
    return _machine_memory // BACKGROUND_MEMORY_SHARE


def planned_memory(at_once: int) -> int:
    machine = _machine_memory or ASSUMED_MACHINE_MEMORY
    return max(1, min(machine // BACKGROUND_MEMORY_SHARE // 2, machine // 2 // max(1, at_once)))


def memory_limit_for(priority: Priority) -> int | None:
    return background_memory_limit() if priority is Priority.BACKGROUND else None
