# SPDX-License-Identifier: AGPL-3.0-or-later
"""How much of the machine a spawned tool may take: its processor, disk and memory priority."""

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
    """How much of the machine a spawned tool may take: whether anybody is waiting for it.

    On Windows a background child is below normal, not idle, which a busy foreground starves.
    """

    NORMAL = "normal"
    """Somebody is waiting for this. Playback, downloads, and anything on a request path."""

    BACKGROUND = "background"
    """Generated work nobody asked for yet. It yields the processor and the disk to everything else
    and takes as long as it takes, which for a thumbnail nobody has scrolled to is free."""


#: How far below normal a background child is put on the processor: the most Linux takes.
_BACKGROUND_NICE = "19"

#: The idle disk-scheduling class, which needs no privileges.
_IDLE_IO_CLASS = "3"


#: A constant rather than an inline check, so tests can drive either machine's path.
_UNIX_PRIORITY_TOOLS = sys.platform != "win32"


@cache
def _priority_tools() -> tuple[str | None, str | None]:
    """Where `nice` and `ionice` are, looked up once; never on Windows, where a foreign `nice`
    re-parses ffmpeg's escaped filter arguments."""
    if not _UNIX_PRIORITY_TOOLS:
        return None, None
    return shutil.which("nice"), shutil.which("ionice")


#: The class a background child is created in on Windows. See `Priority` for why this one.
_BACKGROUND_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def creation_flags(priority: Priority) -> int:
    """The Windows creation flags for `priority`, zero elsewhere, so it never runs at full."""
    if priority is not Priority.BACKGROUND or _UNIX_PRIORITY_TOOLS:
        return 0
    return _BACKGROUND_CLASS


# --- the disk and the memory, on Windows ----------------------------------------------------------
# A below-normal child keeps normal disk and memory priority, set here through its handle.

#: `PROCESS_INFORMATION_CLASS`: the process's I/O priority, and its memory (page) priority.
_PROCESS_IO_PRIORITY = 33
_PROCESS_PAGE_PRIORITY = 39
#: `IoPriorityVeryLow`: the disk serves this process when nobody else is waiting. Background mode's.
IO_PRIORITY_VERY_LOW = 0
#: `MEMORY_PRIORITY_VERY_LOW`: this process's pages are the first to leave memory. Background mode's.
MEMORY_PRIORITY_VERY_LOW = 1

#: Whether a refusal to lower a child has been logged: once per run says it.
_STEP_ASIDE_FAILED_LOGGED = False


@cache
def _process_api() -> Any:
    """ntdll with the two process-information calls typed, or None where there is no such thing."""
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
    """Put the process behind `handle` at the back of the disk's and memory's lines."""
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
    """The I/O priority and memory priority of the process behind `handle`, or None if unreadable."""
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
    """Lower a freshly started background child's disk and memory priority, on Windows."""
    if priority is not Priority.BACKGROUND or _UNIX_PRIORITY_TOOLS:
        return
    # The process handle `subprocess` holds: the one thing Windows accepts to name the process.
    handle = getattr(process, "_handle", None)
    if handle is not None:
        lower_disk_and_memory(int(handle))


#: `PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION`: what changing a priority needs.
_MAY_SET_PRIORITY = 0x0200 | 0x1000
_NORMAL_CLASS = getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0)


class PriorityHandle:
    """A child's processor priority, set as often as needed through a handle opened once by the
    child's own id. A child started through a launcher (a virtual environment's interpreter
    starts the real one) is not the process `Popen` holds, so the id is the one it reports.

    On Windows only; elsewhere a lowered priority cannot be raised again without privileges, and
    the child stays at the priority it was started with.
    """

    def __init__(self, pid: int) -> None:
        self._handle: int | None = None
        if not _UNIX_PRIORITY_TOOLS and _job_api() is not None:
            self._handle = _job_api().OpenProcess(_MAY_SET_PRIORITY, False, pid) or None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def set(self, priority: Priority) -> bool:
        """Below normal for `BACKGROUND`, normal otherwise; False when it cannot be set."""
        if self._handle is None:
            return False
        wanted = _BACKGROUND_CLASS if priority is Priority.BACKGROUND else _NORMAL_CLASS
        return bool(_job_api().SetPriorityClass(self._handle, wanted))

    def read(self) -> int | None:
        """The priority class it has now, as Windows numbers it."""
        if self._handle is None:
            return None
        return int(_job_api().GetPriorityClass(self._handle)) or None

    def step_aside(self) -> bool:
        """The disk's and memory's lowest priority, as `step_aside` gives a tool."""
        return self._handle is not None and lower_disk_and_memory(self._handle)

    def disk_and_memory(self) -> tuple[int, int] | None:
        """Its disk and memory priorities now, as `read_disk_and_memory` reads them."""
        return None if self._handle is None else read_disk_and_memory(self._handle)

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            _job_api().CloseHandle(handle)


def launch_prefix(priority: Priority) -> list[str]:
    """What to put in front of a tool's arguments to launch it at `priority`, on Unix.

    Both tools replace themselves, so the kill still reaches the tool at the same process id.
    """
    if priority is not Priority.BACKGROUND:
        return []

    nice, ionice = _priority_tools()
    prefix: list[str] = []
    if nice is not None:
        prefix += [nice, "-n", _BACKGROUND_NICE]
    if ionice is not None:
        prefix += [ionice, "-c", _IDLE_IO_CLASS]
    return prefix


# --- how much memory a background tool may take --------------------------------------------------
# A decoder refused memory retries for ever, so a breach ends the tool rather than starving it.

#: One background tool may commit this fraction of the machine's memory: a quarter.
BACKGROUND_MEMORY_SHARE = 4

#: What a background tool plans against while nothing has said how much memory the machine has.
ASSUMED_MACHINE_MEMORY = 8 << 30

#: The machine's memory in bytes, from the hardware report, or None while nothing has said.
_machine_memory: int | None = None


def set_machine_memory(total_bytes: int | None) -> None:
    """Record how much memory this machine has. None, or nothing at all, where it could not say."""
    global _machine_memory
    _machine_memory = total_bytes if total_bytes is not None and total_bytes > 0 else None


def background_memory_limit() -> int | None:
    """The most one background tool may commit, or None where the machine's memory is unknown."""
    if _machine_memory is None:
        return None
    return _machine_memory // BACKGROUND_MEMORY_SHARE


def planned_memory(at_once: int) -> int:
    """What one of `at_once` background tools should plan to use, well clear of its limit."""
    machine = _machine_memory or ASSUMED_MACHINE_MEMORY
    return max(1, min(machine // BACKGROUND_MEMORY_SHARE // 2, machine // 2 // max(1, at_once)))


def memory_limit_for(priority: Priority) -> int | None:
    """The memory a tool at `priority` is held to. Somebody waiting on a tool means no limit."""
    return background_memory_limit() if priority is Priority.BACKGROUND else None
