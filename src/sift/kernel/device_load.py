# SPDX-License-Identifier: AGPL-3.0-or-later
"""How busy other programs keep this device, with Sift's own work taken out.

So is the system's side: the kernel, interrupts and Windows' services read Sift's files and check
its tools, and nothing tells that work from the same done for another program.

Read on Windows on the worker pool's reconfigure; off elsewhere, as `kernel.attention` is.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import time
import weakref
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from typing import Any, Literal, NamedTuple

from sift.kernel import subprocess as tools
from sift.kernel.attention import ATTENTION_SECONDS
from sift.kernel.log import get_logger
from sift.kernel.threads import waits_on_storage

log = get_logger(__name__)

Busy = Literal["processor", "graphics", "memory"]

#: Other programs' share of the whole processor that counts as busy. A placeholder until measured.
BUSY_PROCESSOR = 25.0
#: Other programs' use of any one graphics engine that counts as busy. A placeholder until measured.
BUSY_ENGINE = 30.0
#: Other programs leave less than this share of the whole memory: free, or held by Sift. A
#: placeholder until measured.
LOW_MEMORY = 10.0
#: Readings over a line in a row before it counts, so one spike never steps back.
BUSY_READINGS = 2
#: Two readings at least this far apart measure a load. A press wakes the pool early, and one
#: program's start fills the moment since the last reading.
LEAST_SECONDS = 1.0
#: Quiet is under this fraction of each line (and memory this far clear of its floor).
QUIET_FRACTION = 0.5
#: How long quiet must hold before the work comes back: the same patience as for input.
QUIET_SECONDS = ATTENTION_SECONDS
#: While other programs are busy, one log line this often, so a long spell leaves a record to judge.
SHADOW_EVERY = 60.0
#: A graphics read slower than this is taken only every `ENGINE_EVERY` readings.
SLOW_ENGINE_MS = 20.0
ENGINE_EVERY = 3

_ENGINE = re.compile(r"pid_(\d+)_luid_(\w+?)_phys_(\d+)_eng_(\d+)_engtype_(.*)$")


@dataclass(frozen=True, slots=True)
class Load:
    """One reading: shares of the device in percent, and what the reading itself cost."""

    processor: float
    own: float
    engines: dict[str, float] = field(default_factory=dict)
    memory_free: float = 100.0
    #: What Sift's own processes hold of it.
    memory_own: float = 0.0
    cost_ms: float = 0.0
    #: The system's side, in neither `processor` nor `own`.
    system: float = 0.0
    #: Virtual machines, already in `processor`.
    machines: float = 0.0

    @property
    def engine(self) -> float:
        return max(self.engines.values(), default=0.0)

    @property
    def memory_left(self) -> float:
        """What other programs leave: the memory free and what Sift holds itself."""
        return self.memory_free + self.memory_own

    def busy(self) -> list[Busy]:
        over: list[Busy] = []
        if self.processor >= BUSY_PROCESSOR:
            over.append("processor")
        if self.engine >= BUSY_ENGINE:
            over.append("graphics")
        if self.memory_left < LOW_MEMORY:
            over.append("memory")
        return over

    def quiet(self) -> bool:
        return (
            self.processor < BUSY_PROCESSOR * QUIET_FRACTION
            and self.engine < BUSY_ENGINE * QUIET_FRACTION
            and self.memory_left >= LOW_MEMORY * (2 - QUIET_FRACTION)
        )

    def said(self) -> dict[str, object]:
        machines = {"processor_machines": round(self.machines, 1)} if self.machines else {}
        return {
            "processor_others": round(self.processor, 1),
            "processor_sift": round(self.own, 1),
            "processor_system": round(self.system, 1),
            **machines,
            "engines_others": {
                name: round(value, 1) for name, value in self.engines.items() if value >= 0.1
            },
            "memory_free": round(self.memory_free, 1),
            "memory_sift": round(self.memory_own, 1),
            "cost_ms": round(self.cost_ms, 2),
        }


def summed(loads: list[Load]) -> Load:
    """Several readings as one: the processor's mean, each engine's peak, the memory where
    other programs left the least."""
    engines: dict[str, float] = {}
    least = min(loads, key=lambda one: one.memory_left)
    for one in loads:
        for name, value in one.engines.items():
            engines[name] = max(engines.get(name, 0.0), value)
    return Load(
        processor=sum(one.processor for one in loads) / len(loads),
        own=sum(one.own for one in loads) / len(loads),
        engines=engines,
        memory_free=least.memory_free,
        memory_own=least.memory_own,
        cost_ms=max(one.cost_ms for one in loads),
        system=sum(one.system for one in loads) / len(loads),
        machines=sum(one.machines for one in loads) / len(loads),
    )


def others_engines(
    instances: Iterable[tuple[str, float]], own: frozenset[int] | set[int]
) -> dict[str, float]:
    """Each engine type's busiest engine, counting only processes that are not Sift's."""
    per_engine: dict[tuple[str, str, str, str], float] = {}
    for name, value in instances:
        found = _ENGINE.search(name)
        if found is None or int(found[1]) in own:
            continue
        key = (found[2], found[3], found[4], found[5])
        per_engine[key] = per_engine.get(key, 0.0) + value
    busiest: dict[str, float] = {}
    for (_luid, _phys, _eng, kind), value in per_engine.items():
        busiest[kind] = max(busiest.get(kind, 0.0), min(100.0, value))
    return busiest


# --- the system's side ------------------------------------------------------------------------

#: Processes' processor time so far, in 100 ns units, by id and creation: an id is used again.
Times = dict[tuple[int, int], int]


@dataclass(frozen=True, slots=True)
class SystemSide:
    """The processor time so far of interrupts, the system's processes and virtual machines."""

    interrupts: int
    processes: Times
    machines: Times = field(default_factory=dict)


def used_since(last: Times, now: Times, own: set[int]) -> int:
    """What these processes used between two readings, without Sift's own; a process not in the
    last reading started since, so all its time is new."""
    return sum(max(0, used - last.get(key, 0)) for key, used in now.items() if key[0] not in own)


def is_virtual_machine(*, threads: int, handles: int, user_time: int, parent: int) -> bool:
    """Whether a process of the system's session carries a virtual machine's processors, which is a
    program somebody runs: it runs threads, holds no handle, has no time of its own outside the
    kernel, and was not started by the kernel."""
    return threads > 0 and handles == 0 and user_time == 0 and parent not in _KERNEL


# --- the busiest other program ----------------------------------------------------------------

#: What a program is to Sift, said in place of its name: started by Sift and missing from its own
#: count, the one in front, or one behind it.
Kind = Literal["started_by_sift", "in_front", "in_background"]


class Program(NamedTuple):
    """A process of this person's session: its processor time so far and what started it."""

    used: int
    parent: int


#: The session's processes by id and creation: an id is used again.
Programs = dict[tuple[int, int], Program]


def busiest_other(
    last: Programs, now: Programs, own: set[int], front: int
) -> tuple[int, Kind] | None:
    """The time the busiest process that is not counted as Sift's used between two listings, and
    its kind; None where none used any."""
    used = {
        key: one.used - (last[key].used if key in last else 0)
        for key, one in now.items()
        if key[0] not in own
    }
    key = max(used, key=lambda one: used[one], default=None)
    if key is None or used[key] <= 0:
        return None
    parents = {pid: (created, one.parent) for (pid, created), one in now.items()}
    if _started_by(key, own, parents):
        return used[key], "started_by_sift"
    beside = {key[0], now[key].parent, *(pid for pid, one in parents.items() if one[1] == key[0])}
    return used[key], "in_front" if front in beside else "in_background"


def _started_by(key: tuple[int, int], own: set[int], parents: dict[int, tuple[int, int]]) -> bool:
    """Whether one of `own` stands above this process. An id used again names a younger process
    than the one it is said to have started, which ends the climb."""
    pid, created = key
    while pid in parents:
        above = parents[pid][1]
        if above in parents and parents[above][0] > created:
            return False
        if above in own:
            return True
        if above not in parents or above == pid:
            return False
        pid, created = above, parents[above][0]
    return False


# --- Sift's own processes besides the server and its tools ------------------------------------

#: The model processes and the id each does its work under, weakly, so one dropped without
#: `child_ended` is never kept alive.
_CHILDREN: weakref.WeakKeyDictionary[subprocess.Popen[bytes], int] = weakref.WeakKeyDictionary()
#: Processor time of model processes that have ended, in 100 ns units.
_children_ended = 0


def own_child(process: subprocess.Popen[bytes], pid: int | None = None) -> None:
    """Count a long-running child of Sift's (the model process) as Sift's own work. `pid` is the id
    it says it works under: a virtual environment's Python on Windows is a launcher, and the
    interpreter it starts has an id of its own."""
    _CHILDREN[process] = pid or int(getattr(process, "pid", 0))


def child_ended(process: subprocess.Popen[bytes]) -> None:
    """Keep an ended child's processor time, once, so its work does not vanish from the sum."""
    global _children_ended
    if process not in _CHILDREN:
        return
    _CHILDREN.pop(process, None)
    api = _windows()
    if api is not None:
        _children_ended += api.process_time(_handle(process))


def _handle(process: subprocess.Popen[bytes]) -> int:
    """The process handle `subprocess` holds, or 0 for something that is not a real child."""
    return int(getattr(process, "_handle", 0))


# --- the Windows calls ------------------------------------------------------------------------


class _Windows:
    """The readings, typed. `pdh` is None where the graphics counters cannot be opened."""

    def __init__(self, kernel32: Any, pdh: Any, ntdll: Any, user32: Any = None) -> None:
        import ctypes

        self._k = kernel32
        self._pdh = pdh
        self._nt = ntdll
        self._user = user32
        self._processes = ctypes.create_string_buffer(_PROCESSES_BYTES)
        self._query = ctypes.c_void_p()
        self._counter = ctypes.c_void_p()
        if pdh is not None and not self._open_counters():
            self._pdh = None

    def _open_counters(self) -> bool:
        import ctypes

        if self._pdh.PdhOpenQueryW(None, 0, ctypes.byref(self._query)) != 0:
            return False
        path = "\\GPU Engine(*)\\Utilization Percentage"
        if self._pdh.PdhAddEnglishCounterW(self._query, path, 0, ctypes.byref(self._counter)):
            self._pdh.PdhCloseQuery(self._query)
            return False
        # The first collect is the baseline the next one's rate is measured from.
        self._pdh.PdhCollectQueryData(self._query)
        return True

    def system_times(self) -> tuple[int, int]:
        """The whole device's busy and total processor time, in 100 ns units, every core added."""
        import ctypes

        idle, kernel, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
        self._k.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        total = kernel.value + user.value
        return total - idle.value, total

    def process_time(self, handle: int) -> int:
        """A process's processor time so far, in 100 ns units; 0 when it cannot be read."""
        import ctypes

        times = [ctypes.c_uint64() for _ in range(4)]
        if not self._k.GetProcessTimes(handle, *(ctypes.byref(one) for one in times)):
            return 0
        return int(times[2].value + times[3].value)

    def own_time(self) -> int:
        return self.process_time(self._k.GetCurrentProcess())

    def system_side(self) -> SystemSide | int:
        """The system's side so far, or the error number where Windows refuses it."""
        import ctypes

        cores = (_structures()[2] * (os.cpu_count() or 1))()
        size = ctypes.c_ulong(0)
        refused = (
            self._nt.NtQuerySystemInformation(
                _PROCESSOR_TIMES, cores, ctypes.sizeof(cores), ctypes.byref(size)
            )
            or self._ask_processes()
        )
        if refused:
            return int(refused)
        interrupts = sum(int(one.DpcTime + one.InterruptTime) for one in cores)
        processes: Times = {}
        machines: Times = {}
        for one in self._listed():
            machine = is_virtual_machine(
                threads=one.NumberOfThreads,
                handles=one.HandleCount,
                user_time=one.UserTime,
                parent=one.ParentId,
            )
            times = machines if machine else processes
            times[one.ProcessId, one.CreateTime] = one.UserTime + one.KernelTime
        return SystemSide(interrupts, processes, machines)

    def programs(self) -> Programs:
        """The processes of the session Sift runs in; empty where Windows refuses it."""
        import ctypes

        mine = ctypes.c_ulong(0)
        asked = self._k.ProcessIdToSessionId(os.getpid(), ctypes.byref(mine))
        if not asked or self._ask_processes(mine.value):
            return {}
        return {
            (one.ProcessId, one.CreateTime): Program(one.UserTime + one.KernelTime, one.ParentId)
            for one in self._listed()
        }

    def in_front(self) -> int:
        """The id of the program whose window is in front, or 0."""
        import ctypes

        found = ctypes.c_ulong(0)
        self._user.GetWindowThreadProcessId(self._user.GetForegroundWindow(), ctypes.byref(found))
        return int(found.value)

    def _listed(self) -> Iterator[Any]:
        """The processes the buffer holds."""
        process = _structures()[3]
        at = 0
        while True:
            one = process.from_buffer(self._processes, at)
            yield one
            if not one.NextEntryOffset:
                return
            at += one.NextEntryOffset

    def _ask_processes(self, of: int = 0) -> int:
        """Fill the buffer with one session's processes, by default the system's (the kernel and
        the services); the error number or 0. Listing every process costs thirty times as much as
        that one."""
        import ctypes

        session = _structures()[4]
        size = ctypes.c_ulong(0)
        while True:
            asked = session(of, len(self._processes), ctypes.addressof(self._processes))
            status = int(
                self._nt.NtQuerySystemInformation(
                    _SESSION_PROCESSES,
                    ctypes.byref(asked),
                    ctypes.sizeof(asked),
                    ctypes.byref(size),
                )
            )
            if status & 0xFFFFFFFF != _TOO_SMALL or len(self._processes) >= _PROCESSES_MOST:
                return status
            self._processes = ctypes.create_string_buffer(2 * len(self._processes))

    def memory_free(self) -> float:
        import ctypes

        status = _structures()[0]()
        status.dwLength = ctypes.sizeof(status)
        if not self._k.GlobalMemoryStatusEx(ctypes.byref(status)) or not status.ullTotalPhys:
            return 100.0
        return float(100.0 * status.ullAvailPhys / status.ullTotalPhys)

    def memory_held(self, ids: Iterable[int]) -> float:
        """The share of the device's memory these processes hold, each one's own pages: the lesser
        of what it has in memory and what is private to it, so what they share is not counted once
        for each. One that has ended, or may not be asked, holds nothing."""
        import ctypes

        status = _structures()[0]()
        status.dwLength = ctypes.sizeof(status)
        if not self._k.GlobalMemoryStatusEx(ctypes.byref(status)) or not status.ullTotalPhys:
            return 0.0
        held = 0
        for one in ids:
            handle = self._k.OpenProcess(_MAY_ASK, False, one)
            if not handle:
                continue
            counters = _structures()[5]()
            counters.cb = ctypes.sizeof(counters)
            if self._k.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                held += min(counters.WorkingSetSize, counters.PrivateUsage)
            self._k.CloseHandle(handle)
        return float(100.0 * held / status.ullTotalPhys)

    def engines(self) -> list[tuple[str, float]] | None:
        """Every graphics engine instance's use since the last call, or None where unreadable."""
        if self._pdh is None:
            return None
        import ctypes
        from ctypes import wintypes

        if self._pdh.PdhCollectQueryData(self._query) != 0:
            return None
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        flags = _PDH_FMT_DOUBLE | _PDH_FMT_NOCAP100
        self._pdh.PdhGetFormattedCounterArrayW(
            self._counter, flags, ctypes.byref(size), ctypes.byref(count), None
        )
        if not size.value:
            return []
        buffer = ctypes.create_string_buffer(size.value)
        if self._pdh.PdhGetFormattedCounterArrayW(
            self._counter, flags, ctypes.byref(size), ctypes.byref(count), buffer
        ):
            return None
        items: Any = ctypes.cast(buffer, ctypes.POINTER(_structures()[1]))
        return [
            (str(items[i].szName), float(items[i].FmtValue.doubleValue))
            for i in range(count.value)
            if items[i].FmtValue.CStatus in (0, 1)
        ]


#: `PROCESS_QUERY_LIMITED_INFORMATION`.
_MAY_ASK = 0x1000
_PDH_FMT_DOUBLE = 0x200
_PDH_FMT_NOCAP100 = 0x8000

#: `SystemProcessorPerformanceInformation`, `SystemSessionProcessInformation` and the refusal
#: `STATUS_INFO_LENGTH_MISMATCH`.
_PROCESSOR_TIMES = 8
_SESSION_PROCESSES = 53
_TOO_SMALL = 0xC0000004
#: The ids of the idle process and the kernel.
_KERNEL = (0, 4)
#: The room for the system's processes and their threads, doubled while too small, up to a limit.
_PROCESSES_BYTES = 1 << 19
_PROCESSES_MOST = 1 << 24


@cache
def _structures() -> tuple[Any, Any, Any, Any, Any, Any]:
    """The memory status, the counter item, one core's times, one process, the question for one
    session's processes and one process's memory, made on first use: Windows' own types."""
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = (
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        )

    class Value(ctypes.Structure):
        _fields_ = (("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double))

    class Item(ctypes.Structure):
        _fields_ = (("szName", wintypes.LPWSTR), ("FmtValue", Value))

    class Core(ctypes.Structure):
        _fields_ = (
            ("IdleTime", ctypes.c_int64),
            ("KernelTime", ctypes.c_int64),
            ("UserTime", ctypes.c_int64),
            ("DpcTime", ctypes.c_int64),
            ("InterruptTime", ctypes.c_int64),
            ("InterruptCount", ctypes.c_uint32),
        )

    class Process(ctypes.Structure):
        _fields_ = (
            ("NextEntryOffset", ctypes.c_uint32),
            ("NumberOfThreads", ctypes.c_uint32),
            ("Memory", ctypes.c_int64),
            ("Faults", ctypes.c_uint32 * 2),
            ("CycleTime", ctypes.c_uint64),
            ("CreateTime", ctypes.c_int64),
            ("UserTime", ctypes.c_int64),
            ("KernelTime", ctypes.c_int64),
            ("ImageName", ctypes.c_size_t * 2),
            ("BasePriority", ctypes.c_int32),
            ("ProcessId", ctypes.c_size_t),
            ("ParentId", ctypes.c_size_t),
            ("HandleCount", ctypes.c_uint32),
            ("SessionId", ctypes.c_uint32),
        )

    class Session(ctypes.Structure):
        _fields_ = (
            ("SessionId", ctypes.c_uint32),
            ("Size", ctypes.c_uint32),
            ("Buffer", ctypes.c_void_p),
        )

    class Memory(ctypes.Structure):
        _fields_ = (
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("Quotas", ctypes.c_size_t * 4),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        )

    return MemoryStatus, Item, Core, Process, Session, Memory


@cache
def _windows() -> _Windows | None:
    if sys.platform != "win32":
        return None  # pragma: no cover (the other operating system's branch)
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined, unused-ignore]
    filetime = ctypes.POINTER(ctypes.c_uint64)
    kernel32.GetSystemTimes.argtypes = [filetime, filetime, filetime]
    kernel32.GetSystemTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, filetime, filetime, filetime, filetime]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    ntdll = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined, unused-ignore]
    ntdll.NtQuerySystemInformation.argtypes = [
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
    ]
    ntdll.NtQuerySystemInformation.restype = wintypes.LONG
    kernel32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.ULONG)]
    kernel32.ProcessIdToSessionId.restype = wintypes.BOOL
    user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined, unused-ignore]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.ULONG)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    return _Windows(kernel32, _typed_pdh(), ntdll, user32)


def _typed_pdh() -> Any:
    """The performance counter library with the five calls typed, or None where it will not load."""
    import ctypes
    from ctypes import wintypes

    try:
        pdh: Any = ctypes.WinDLL("pdh")  # type: ignore[attr-defined, unused-ignore]
    except OSError:  # pragma: no cover (every Windows since Vista has it)
        return None
    handle = ctypes.c_void_p
    pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(handle)]
    pdh.PdhAddEnglishCounterW.argtypes = [
        handle,
        wintypes.LPCWSTR,
        ctypes.c_size_t,
        ctypes.POINTER(handle),
    ]
    pdh.PdhCollectQueryData.argtypes = [handle]
    pdh.PdhCloseQuery.argtypes = [handle]
    pdh.PdhGetFormattedCounterArrayW.argtypes = [
        handle,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    for name in (
        "PdhOpenQueryW",
        "PdhAddEnglishCounterW",
        "PdhCollectQueryData",
        "PdhCloseQuery",
        "PdhGetFormattedCounterArrayW",
    ):
        getattr(pdh, name).restype = wintypes.LONG
    return pdh


# --- the reader and its rule ------------------------------------------------------------------


class DeviceLoad:
    """Reads the device each tick and says whether other programs are busy.

    Logs, acting or not, when it would step back, each busy minute, and when it would come back.
    """

    def __init__(
        self,
        api: Callable[[], Any] = _windows,
        clock: Callable[[], float] = time.monotonic,
        *,
        least: float = LEAST_SECONDS,
    ) -> None:
        self._api = api
        self._clock = clock
        self._least = least
        self._read_at = 0.0
        self._last: tuple[int, int, int] | None = None
        self._system: SystemSide | None = None
        self._refusal_said = False
        self._engines: dict[str, float] = {}
        self._engine_wait = 0
        self._over = 0
        self._quiet_since: float | None = None
        self._since = 0.0
        self._next_line = 0.0
        self._minute: list[Load] = []
        #: The last listing of the session's programs, and the device's time so far at it.
        self._programs: tuple[int, Programs] | None = None
        self._busiest: tuple[float, Kind] | None = None
        #: How many tasks run now, for the log lines; set once there is a pool.
        self.tasks_running: Callable[[], int] | None = None
        self.busy = False
        self.over: list[Busy] = []
        self.latest: Load | None = None

    def read(self) -> Load | None:
        """The load since the last reading; None on the first one, off Windows, and too soon after
        the last (`LEAST_SECONDS`), which then stays the one to measure from."""
        return self._read(list(_CHILDREN))

    async def read_off_loop(self) -> Load | None:
        """The same reading on a thread: the system's calls block for up to a second while every
        core is busy, and the loop answers requests meanwhile."""
        children = list(_CHILDREN)
        return await asyncio.to_thread(self._read, children)

    @waits_on_storage
    def _read(self, children: list[subprocess.Popen[bytes]]) -> Load | None:
        api = self._api()
        if api is None:
            return None
        now = self._clock()
        if self._last is not None and now - self._read_at < self._least:
            return None
        self._read_at = now
        began = time.perf_counter()
        own_tools, tool_ids = tools.tools_time()
        own = (
            api.own_time()
            + own_tools
            + _children_ended
            + sum(api.process_time(_handle(one)) for one in children)
        )
        busy, total = api.system_times()
        own_ids = {
            os.getpid(),
            *tool_ids,
            *(getattr(c, "pid", 0) for c in children),
            *(_CHILDREN.get(c, 0) for c in children),
        }
        side, self._system = self._system, self._read_system(api)
        engines = self._read_engines(api, own_ids)
        memory, held = api.memory_free(), api.memory_held(own_ids - {0})
        last, self._last = self._last, (busy, total, own)
        if last is None or total <= last[1]:
            return None
        span = total - last[1]
        sift = max(0, own - last[2])
        system = machines = others = 0
        # Unsplit, the system's work for Sift would read as another program's, so none is counted.
        if side is not None and self._system is not None:
            system = max(0, self._system.interrupts - side.interrupts) + used_since(
                side.processes, self._system.processes, own_ids
            )
            machines = used_since(side.machines, self._system.machines, own_ids)
            others = max(0, busy - last[0] - sift - system)
        cost = (time.perf_counter() - began) * 1000
        self.latest = Load(
            processor=min(100.0, 100.0 * others / span),
            own=min(100.0, 100.0 * sift / span),
            engines=engines,
            memory_free=memory,
            memory_own=held,
            cost_ms=cost,
            system=min(100.0, 100.0 * system / span),
            machines=min(100.0, 100.0 * machines / span),
        )
        self._read_programs(api, own_ids, total)
        return self.latest

    def _read_programs(self, api: Any, own: set[int], total: int) -> None:
        """List the session's programs where a log line needs them: at a reading over a line, and
        while busy once a minute. Dear beside the rest, so never while the device is quiet."""
        if self.busy:
            if self._clock() < self._next_line:
                return
        elif self.latest is None or not self.latest.busy():
            self._programs = None
            return
        last, self._programs = self._programs, (total, api.programs())
        self._busiest = None
        if last is None or total <= last[0]:
            return
        found = busiest_other(last[1], self._programs[1], own, api.in_front())
        if found is not None:
            self._busiest = min(100.0, 100.0 * found[0] / (total - last[0])), found[1]

    def _beside(self) -> dict[str, object]:
        """What tells a true step back from a false one: the busiest other program's share and
        kind, never its name, and how many tasks Sift runs."""
        said: dict[str, object] = {}
        found, self._busiest = self._busiest, None
        if found is not None:
            said["busiest_other"], said["busiest_other_kind"] = round(found[0], 1), found[1]
        if self.tasks_running is not None:
            said["tasks_running"] = self.tasks_running()
        return said

    def _read_system(self, api: Any) -> SystemSide | None:
        side = api.system_side()
        if isinstance(side, SystemSide):
            return side
        if not self._refusal_said:
            self._refusal_said = True
            log.warning("device_load.processor_unreadable", error=f"0x{side & 0xFFFFFFFF:08X}")
        return None

    def _read_engines(self, api: Any, own: set[int]) -> dict[str, float]:
        if self._engine_wait > 0:
            self._engine_wait -= 1
            return self._engines
        began = time.perf_counter()
        instances = api.engines()
        took = (time.perf_counter() - began) * 1000
        self._engines = {} if instances is None else others_engines(instances, frozenset(own))
        if took > SLOW_ENGINE_MS:
            self._engine_wait = ENGINE_EVERY - 1
        return self._engines

    def tick(self, *, acting: bool) -> bool:
        """Read once and judge: True while other programs keep the device busy."""
        return self._judged(self.read(), acting=acting)

    async def tick_off_loop(self, *, acting: bool) -> bool:
        """`tick`, with the reading taken off the loop."""
        return self._judged(await self.read_off_loop(), acting=acting)

    def _judged(self, load: Load | None, *, acting: bool) -> bool:
        if load is not None:
            self.judge(load, acting=acting)
        return self.busy

    def judge(self, load: Load, *, acting: bool) -> None:
        over = load.busy()
        self._over = self._over + 1 if over else 0
        now = self._clock()
        if not self.busy:
            if self._over >= BUSY_READINGS:
                self.busy = True
                self.over = over
                self._quiet_since = None
                self._since = now
                self._next_line = now + SHADOW_EVERY
                self._minute = []
                log.info(
                    "device_load.others_busy",
                    over=over,
                    acting=acting,
                    **load.said(),
                    **self._beside(),
                )
            return
        self.over = over or self.over
        self._minute.append(load)
        if now >= self._next_line:
            self._next_line = now + SHADOW_EVERY
            log.info(
                "device_load.others_still_busy",
                over=over,
                acting=acting,
                busy_seconds=round(now - self._since),
                readings=len(self._minute),
                **summed(self._minute).said(),
                **self._beside(),
            )
            self._minute = []
        if not load.quiet():
            self._quiet_since = None
            return
        if self._quiet_since is None:
            self._quiet_since = now
        if now - self._quiet_since >= QUIET_SECONDS:
            self.busy = False
            self._over = 0
            self.over = []
            log.info(
                "device_load.others_quiet",
                acting=acting,
                busy_seconds=round(now - self._since),
                **load.said(),
            )


READER = DeviceLoad()


__all__ = [
    "BUSY_ENGINE",
    "BUSY_PROCESSOR",
    "BUSY_READINGS",
    "LOW_MEMORY",
    "QUIET_SECONDS",
    "READER",
    "SHADOW_EVERY",
    "DeviceLoad",
    "Load",
    "Program",
    "SystemSide",
    "busiest_other",
    "child_ended",
    "is_virtual_machine",
    "others_engines",
    "own_child",
    "summed",
    "used_since",
]
