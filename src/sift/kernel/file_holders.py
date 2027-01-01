# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which programs hold a file open, asked of Windows' Restart Manager.

Said beside a delete or a move the disk refused, so the log names what held the file. Bounded in
time and never raising: anything that goes wrong, and every other system, answers None (unknown).
Only a program's file name and process id are read, never its command line.
"""

from __future__ import annotations

import asyncio
import contextlib
import ntpath
import os
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from sift.kernel.log import get_logger

log = get_logger(__name__)

_WINDOWS = sys.platform == "win32"

#: How long the question may take; the Restart Manager can be slow on a busy machine.
HOLDERS_LIMIT_SECONDS = 2.0

_ERROR_MORE_DATA = 234
#: A FILETIME counts tenths of a microsecond from 1601; this many seconds of it come before 1970.
_TICKS_A_SECOND, _BEFORE_1970 = 10_000_000, 11_644_473_600
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
#: `CCH_RM_SESSION_KEY`, and the most holders read in one answer.
_SESSION_KEY_CHARS = 32
_MOST_HOLDERS = 64
#: How far up from a holder a parent is looked for: a launcher can stand between Sift and its child.
_GENERATIONS = 4


@dataclass(frozen=True, slots=True)
class Holder:
    """A process holding a file open: its id, its program's file name, and whether it is this
    Sift process or one it started."""

    pid: int
    program: str
    ours: bool


def described(holders: Sequence[Holder] | None) -> str:
    """The holders for a log line: "unknown", "none", or each program and its process id."""
    if holders is None:
        return "unknown"
    if not holders:
        return "none"
    return "; ".join(f"{one.program} {one.pid}{' (Sift)' if one.ours else ''}" for one in holders)


#: Set while a question has run past its limit: none is asked until it ends.
_overdue = threading.Event()
#: One question at a time: the Restart Manager holds a session per question.
_asking = threading.Lock()
#: Held while a question's progress is read or moved, so an overrun is never marked after its end.
_marking = threading.Lock()
_said_failure = False


async def who_holds(path: Path, *, limit: float = HOLDERS_LIMIT_SECONDS) -> list[Holder] | None:
    """The processes holding `path` open, or None when that cannot be told within `limit`."""
    if not _WINDOWS or _overdue.is_set():
        return None
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[list[Holder] | None] = loop.create_future()
    # "asking" once the question is put, "ended" once it is answered.
    progress: list[str] = []

    def run() -> None:
        found: list[Holder] | None = None
        if _asking.acquire(timeout=limit):
            with _marking:
                progress.append("asking")
            try:
                found = _ask(path)
            except Exception as error:
                _say_failure(error)
            finally:
                with _marking:
                    progress.append("ended")
                    _overdue.clear()
                _asking.release()
        # The loop may be gone by the time an overdue question ends.
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(answer.set_result, found)

    # A thread of its own, not the shared pool: a question that never returns holds only itself.
    threading.Thread(target=run, name="file-holders", daemon=True).start()
    try:
        return await asyncio.wait_for(asyncio.shield(answer), limit)
    except TimeoutError:
        with _marking:
            if progress == ["asking"]:
                _overdue.set()
        return None


def _say_failure(error: BaseException) -> None:
    global _said_failure
    if not _said_failure:
        _said_failure = True
        log.debug("file_holders.unknown", error=type(error).__name__, detail=str(error))


def _signatures(ctypes: Any, w: Any) -> dict[str, dict[str, tuple[list[Any], Any]]]:
    """Each call used here, by library: its arguments' types and its answer's."""
    p, h, d, ok, ref = ctypes.c_void_p, w.HANDLE, w.DWORD, w.BOOL, ctypes.POINTER
    return {
        "rstrtmgr": {
            "RmStartSession": ([ref(d), d, w.LPWSTR], d),
            "RmRegisterResources": ([d, w.UINT, ref(w.LPCWSTR), w.UINT, p, w.UINT, p], d),
            "RmGetList": ([d, ref(w.UINT), ref(w.UINT), p, ref(d)], d),
            "RmEndSession": ([d], d),
        },
        "kernel32": {
            "OpenProcess": ([d, ok, d], h),
            "CloseHandle": ([h], ok),
            "GetCurrentProcess": ([], h),
            "QueryFullProcessImageNameW": ([h, d, w.LPWSTR, ref(d)], ok),
            "GetProcessTimes": ([h, *[ref(w.FILETIME)] * 4], ok),
        },
        "ntdll": {"NtQueryInformationProcess": ([h, ctypes.c_int, p, w.ULONG, p], ctypes.c_long)},
    }


@cache
def _api() -> dict[str, Any]:
    """The libraries with the calls used here typed. Windows only."""
    import ctypes
    from ctypes import wintypes as w

    loaded = {}
    for name, calls in _signatures(ctypes, w).items():
        library = ctypes.WinDLL(name, use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        for call, (arguments, answer) in calls.items():
            function = getattr(library, call)
            function.argtypes = arguments
            function.restype = answer
        loaded[name] = library
    return loaded


def _structures() -> tuple[Any, Any]:
    """`RM_PROCESS_INFO` and `PROCESS_BASIC_INFORMATION`."""
    import ctypes
    from ctypes import wintypes as w

    class Unique(ctypes.Structure):
        _fields_ = (("dwProcessId", w.DWORD), ("ProcessStartTime", w.FILETIME))

    class ProcessInfo(ctypes.Structure):
        _fields_ = (
            ("Process", Unique),
            ("strAppName", w.WCHAR * 256),
            ("strServiceShortName", w.WCHAR * 64),
            ("ApplicationType", ctypes.c_int),
            ("AppStatus", w.ULONG),
            ("TSSessionId", w.DWORD),
            ("bRestartable", w.BOOL),
        )

    class Basic(ctypes.Structure):
        _fields_ = (
            ("ExitStatus", ctypes.c_void_p),
            ("PebBaseAddress", ctypes.c_void_p),
            ("AffinityMask", ctypes.c_size_t),
            ("BasePriority", ctypes.c_long),
            ("UniqueProcessId", ctypes.c_size_t),
            ("InheritedFromUniqueProcessId", ctypes.c_size_t),
        )

    return ProcessInfo, Basic


def _ask(path: Path) -> list[Holder]:
    """The Restart Manager's answer for one file. Blocking; raises OSError when it refuses."""
    import ctypes
    from ctypes import wintypes as w

    rm = _api()["rstrtmgr"]
    session = w.DWORD()
    key = ctypes.create_unicode_buffer(_SESSION_KEY_CHARS + 1)
    if code := rm.RmStartSession(ctypes.byref(session), 0, key):
        raise OSError(code, "RmStartSession")
    try:
        names = (w.LPCWSTR * 1)(str(path))
        if code := rm.RmRegisterResources(session, 1, names, 0, None, 0, None):
            raise OSError(code, "RmRegisterResources")
        process_info, _ = _structures()
        found = (process_info * _MOST_HOLDERS)()
        needed, given, reasons = w.UINT(), w.UINT(_MOST_HOLDERS), w.DWORD()
        code = rm.RmGetList(
            session, ctypes.byref(needed), ctypes.byref(given), found, ctypes.byref(reasons)
        )
        if code not in (0, _ERROR_MORE_DATA):
            raise OSError(code, "RmGetList")
        listed = found[: min(given.value, _MOST_HOLDERS)]
    finally:
        rm.RmEndSession(session)
    return [_holder(int(one.Process.dwProcessId), str(one.strAppName)) for one in listed]


def started_at(pid: int) -> datetime | None:
    """When a process started, or None when Windows does not say. Windows only."""
    facts = _facts(pid)
    if facts is None or not facts[1]:
        return None
    return datetime.fromtimestamp(facts[1] / _TICKS_A_SECOND - _BEFORE_1970, UTC)


def _holder(pid: int, app_name: str) -> Holder:
    facts = _facts(pid)
    program = facts[2] if facts is not None else app_name
    return Holder(pid, program, ours=_descends_from_us(pid, facts))


def _facts(pid: int) -> tuple[int, int, str] | None:
    """A process's parent's id, when it started (a FILETIME count) and its program's file name;
    None when it cannot be opened (gone, or protected)."""
    import ctypes
    from ctypes import wintypes as w

    api = _api()
    kernel32 = api["kernel32"]
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        _, basic_type = _structures()
        basic = basic_type()
        status = api["ntdll"].NtQueryInformationProcess(
            handle, 0, ctypes.byref(basic), ctypes.sizeof(basic), None
        )
        parent = int(basic.InheritedFromUniqueProcessId) if status == 0 else 0
        name = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(len(name))
        image = name.value if kernel32.QueryFullProcessImageNameW(handle, 0, name, size) else ""
        return parent, _started(handle), ntpath.basename(image)
    finally:
        kernel32.CloseHandle(handle)


def _started(handle: Any) -> int:
    import ctypes
    from ctypes import wintypes as w

    times = [w.FILETIME() for _ in range(4)]
    if not _api()["kernel32"].GetProcessTimes(handle, *(ctypes.byref(one) for one in times)):
        return 0
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


@cache
def _our_start() -> int:
    return _started(_api()["kernel32"].GetCurrentProcess())


def _descends_from_us(pid: int, facts: tuple[int, int, str] | None) -> bool:
    """Whether `pid` is this process or was started by it, directly or through a launcher. A
    parent must have started before its child, or its id has been reused."""
    own = os.getpid()
    if pid == own:
        return True
    for _ in range(_GENERATIONS):
        if facts is None:
            return False
        parent, started, _ = facts
        if parent == own:
            return started >= _our_start()
        above = _facts(parent)
        if above is None or above[1] > started:
            return False
        facts = above
    return False
