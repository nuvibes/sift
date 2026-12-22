# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Windows job object a tool is held in: its limits, its memory watch, its rate and its time."""

from __future__ import annotations

import contextlib
import subprocess
import sys
import threading
import weakref
from collections.abc import Callable, Iterator
from functools import cache
from typing import Any

#: `JOBOBJECT_EXTENDED_LIMIT_INFORMATION.BasicLimitInformation.LimitFlags`: end every process in
#: the job when the last handle to it closes.
_KILL_ON_JOB_CLOSE = 0x2000
#: The same flags: hold everything in the job, together, to `JobMemoryLimit` bytes of commit.
_JOB_MEMORY = 0x200
#: The same flags: no more than `ActiveProcessLimit` processes in the job, so a decoder that
#: starts nothing of its own cannot start anything.
_ACTIVE_PROCESS = 0x8
#: The information class `SetInformationJobObject` is told it is being handed.
_EXTENDED_LIMIT_INFORMATION = 9
#: The information class that ties a job to a completion port, which is how a breach is heard.
_ASSOCIATE_COMPLETION_PORT = 7
#: The message a job posts when something in it asked for more than the job's memory limit.
_MESSAGE_JOB_MEMORY_LIMIT = 10
#: The message a job posts when it refused a process because it already held its most.
_MESSAGE_PROCESS_LIMIT = 3
#: The exit status a tool stopped for memory is given: Windows' own "not enough memory".
_NO_MEMORY_STATUS = 0xC0000017


@cache
def _extended_limits() -> Any:
    """`JOBOBJECT_EXTENDED_LIMIT_INFORMATION`: a job's limits, set, and its peaks, read back."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = (
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        )

    class Counters(ctypes.Structure):
        _fields_ = tuple(
            (name, ctypes.c_ulonglong)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        )

    class Extended(ctypes.Structure):
        _fields_ = (
            ("BasicLimitInformation", Basic),
            ("IoInfo", Counters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        )

    return Extended


def _kill_on_close_limits(memory_limit: int | None = None, processes: int | None = None) -> Any:
    """`JOBOBJECT_EXTENDED_LIMIT_INFORMATION` with `KILL_ON_JOB_CLOSE` set, and the memory limit
    and the most processes the job may hold together with it when there are such."""
    limits = _extended_limits()()
    limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
    if memory_limit is not None:
        limits.BasicLimitInformation.LimitFlags |= _JOB_MEMORY
        limits.JobMemoryLimit = memory_limit
    if processes is not None:
        limits.BasicLimitInformation.LimitFlags |= _ACTIVE_PROCESS
        limits.BasicLimitInformation.ActiveProcessLimit = processes
    return limits


#: The tools a job ended for asking past their memory limit. Read once the tool has been reaped.
_OVER_MEMORY: weakref.WeakSet[subprocess.Popen[bytes]] = weakref.WeakSet()


def _over_memory(argv: list[str]) -> str:
    return f"{argv[0]!r} needed more memory than a background tool may use and was stopped"


@cache
def _port_tie() -> Any:
    """`JOBOBJECT_ASSOCIATE_COMPLETION_PORT`."""
    import ctypes

    class Associate(ctypes.Structure):
        _fields_ = (("CompletionKey", ctypes.c_void_p), ("CompletionPort", ctypes.c_void_p))

    return Associate


class _MemoryWatch:
    """One completion port every memory-limited job reports to, and one thread reading it.

    A job is known by a number for as long as its handle is open, and forgotten under the same
    lock before the handle is closed, so a late message about a job that has gone finds nothing
    to end, and never a handle Windows has since given to something else.
    """

    def __init__(self, api: Any) -> None:
        self._api = api
        self._lock = threading.Lock()
        self._jobs: dict[int, tuple[int, weakref.ref[subprocess.Popen[bytes]]]] = {}
        self._next = 0
        self._port: int | None = None

    def watch(self, job: int, process: subprocess.Popen[bytes]) -> int | None:
        """Have the job report a breach here. The number to forget it by, or None if it cannot."""
        import ctypes

        with self._lock:
            if self._port is None:
                invalid = ctypes.c_void_p(-1).value
                port = self._api.CreateIoCompletionPort(invalid, None, 0, 1)
                if not port:
                    return None
                self._port = port
                threading.Thread(target=self._listen, name="sift-tool-memory", daemon=True).start()
            self._next += 1
            key = self._next
            tie = _port_tie()(key, self._port)
            if not self._api.SetInformationJobObject(
                job, _ASSOCIATE_COMPLETION_PORT, ctypes.byref(tie), ctypes.sizeof(tie)
            ):
                return None
            self._jobs[key] = (job, weakref.ref(process))
            return key

    def forget(self, key: int) -> None:
        with self._lock:
            self._jobs.pop(key, None)

    def _listen(self) -> None:
        import ctypes
        from ctypes import wintypes

        message = wintypes.DWORD()
        key = ctypes.c_size_t()
        detail = ctypes.c_void_p()
        while True:
            if not self._api.GetQueuedCompletionStatus(
                self._port,
                ctypes.byref(message),
                ctypes.byref(key),
                ctypes.byref(detail),
                0xFFFFFFFF,
            ):
                if detail.value is None:
                    # Nothing was taken off the port: it is gone, and waiting again would spin.
                    return
                continue
            if message.value != _MESSAGE_JOB_MEMORY_LIMIT:
                continue
            with self._lock:
                held = self._jobs.get(key.value)
                if held is None:
                    continue
                job, tool = held
                # Marked before it is ended, so whoever reaps it already knows why it stopped.
                process = tool()
                if process is not None:
                    _OVER_MEMORY.add(process)
                self._api.TerminateJobObject(job, _NO_MEMORY_STATUS)


def _refused_another(api: Any, port: int) -> bool:
    """Whether a job reporting to `port` has refused a process, of the messages there now."""
    import ctypes
    from ctypes import wintypes

    message, key, detail = wintypes.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
    into = (ctypes.byref(message), ctypes.byref(key), ctypes.byref(detail))
    while api.GetQueuedCompletionStatus(port, *into, 0):
        if message.value == _MESSAGE_PROCESS_LIMIT:
            return True
    return False


@contextlib.contextmanager
def _held_to(handle: int, processes: int | None) -> Iterator[Callable[[], bool]]:
    """The paused process behind `handle` held in a job of at most `processes`, ended with the
    block; yields whether the job has refused it another. A job Windows will not make holds
    nothing, as for a tool's own."""
    import ctypes

    api = _job_api()
    job = api.CreateJobObjectW(None, None)
    port = api.CreateIoCompletionPort(ctypes.c_void_p(-1).value, None, 0, 1)
    try:
        limits = _kill_on_close_limits(None, processes)
        tie = _port_tie()(1, port)
        held = (
            job
            and port
            and api.SetInformationJobObject(
                job, _ASSOCIATE_COMPLETION_PORT, ctypes.byref(tie), ctypes.sizeof(tie)
            )
            and api.SetInformationJobObject(
                job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
            )
            and api.AssignProcessToJobObject(job, handle)
        )
        yield lambda: bool(held) and _refused_another(api, port)
    finally:
        for one in (job, port):
            if one:
                api.CloseHandle(one)


#: The information class for a job's processor rate.
_CPU_RATE_INFORMATION = 15
#: Its flags: the rate is on, and it is a ceiling rather than a weight among jobs.
_CPU_RATE_ON = 0x1
_CPU_RATE_HARD_CAP = 0x4


def _set_rate(api: Any, job: int, rate: int | None) -> bool:
    """Hold one job to `rate` hundredths of a percent of the machine, or lift its rate (None)."""
    import ctypes

    class Rate(ctypes.Structure):
        _fields_ = (("ControlFlags", ctypes.c_uint32), ("CpuRate", ctypes.c_uint32))

    info = Rate(0, 0) if rate is None else Rate(_CPU_RATE_ON | _CPU_RATE_HARD_CAP, rate)
    return bool(
        api.SetInformationJobObject(
            job, _CPU_RATE_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
        )
    )


#: `JOBOBJECT_BASIC_ACCOUNTING_INFORMATION` and `JOBOBJECT_BASIC_PROCESS_ID_LIST`.
_ACCOUNTING = 1
_PROCESS_IDS = 3
#: How many process ids one tool's job is asked for: a tool and a helper or two.
_IDS_ASKED = 32


@cache
def _job_records() -> tuple[Any, Any]:
    """The two job records read back: basic accounting, and the process id list."""
    import ctypes
    from ctypes import wintypes

    class Accounting(ctypes.Structure):
        _fields_ = (
            ("TotalUserTime", ctypes.c_int64),
            ("TotalKernelTime", ctypes.c_int64),
            ("ThisPeriodTotalUserTime", ctypes.c_int64),
            ("ThisPeriodTotalKernelTime", ctypes.c_int64),
            ("TotalPageFaultCount", wintypes.DWORD),
            ("TotalProcesses", wintypes.DWORD),
            ("ActiveProcesses", wintypes.DWORD),
            ("TotalTerminatedProcesses", wintypes.DWORD),
        )

    class Ids(ctypes.Structure):
        _fields_ = (
            ("NumberOfAssignedProcesses", wintypes.DWORD),
            ("NumberOfProcessIdsInList", wintypes.DWORD),
            ("ProcessIdList", ctypes.c_size_t * _IDS_ASKED),
        )

    return Accounting, Ids


def _job_time(api: Any, job: int) -> int:
    """Every process's processor time in the job, ended ones included; 0 when unreadable."""
    import ctypes

    info = _job_records()[0]()
    if not api.QueryInformationJobObject(
        job, _ACCOUNTING, ctypes.byref(info), ctypes.sizeof(info), None
    ):
        return 0
    return int(info.TotalUserTime + info.TotalKernelTime)


def _job_peak(api: Any, job: int) -> int | None:
    """The most memory the job's processes committed together, in bytes; None when unreadable."""
    import ctypes

    info = _extended_limits()()
    if not api.QueryInformationJobObject(
        job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info), None
    ):
        return None
    return int(info.PeakJobMemoryUsed)


def _job_ids(api: Any, job: int) -> list[int]:
    """The ids of the processes in the job now, up to `_IDS_ASKED`."""
    import ctypes

    held = _job_records()[1]()
    # A job with more processes than asked for fails the call but still fills the list it was given.
    api.QueryInformationJobObject(job, _PROCESS_IDS, ctypes.byref(held), ctypes.sizeof(held), None)
    listed = min(_IDS_ASKED, int(held.NumberOfProcessIdsInList))
    return [int(one) for one in held.ProcessIdList[:listed]]


#: `JobObjectBasicAndIoAccountingInformation`: the job's processor time and its I/O counters.
_IO_ACCOUNTING = 8


@cache
def _io_accounting() -> Any:
    """`JOBOBJECT_BASIC_AND_IO_ACCOUNTING_INFORMATION`, flattened."""
    import ctypes
    from ctypes import wintypes

    class Both(ctypes.Structure):
        _fields_ = (
            *((name, ctypes.c_int64) for name in ("User", "Kernel", "PeriodUser", "PeriodKernel")),
            *((name, wintypes.DWORD) for name in ("Faults", "Total", "Active", "Terminated")),
            *(
                (name, ctypes.c_ulonglong)
                for name in (
                    "ReadOperationCount",
                    "WriteOperationCount",
                    "OtherOperationCount",
                    "ReadTransferCount",
                    "WriteTransferCount",
                    "OtherTransferCount",
                )
            ),
        )

    return Both


@cache
def _job_api() -> Any:
    """kernel32 with the job calls typed (an untyped handle is truncated), or None off Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
    except (OSError, AttributeError):
        return None
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.SetPriorityClass.restype = wintypes.BOOL
    kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetPriorityClass.restype = wintypes.DWORD
    kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
    kernel32.CreateIoCompletionPort.restype = wintypes.HANDLE
    kernel32.CreateIoCompletionPort.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.c_size_t,
        wintypes.DWORD,
    ]
    kernel32.GetQueuedCompletionStatus.restype = wintypes.BOOL
    kernel32.GetQueuedCompletionStatus.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.DWORD,
    ]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    return kernel32
