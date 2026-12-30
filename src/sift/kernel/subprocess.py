# SPDX-License-Identifier: AGPL-3.0-or-later
"""Running an external tool: a list never a shell, bounded in time and machine, always reaped.

The one spawn point, so a cancelled job never leaves an orphan tool running. A non-zero exit is the
caller's to interpret, and nothing here logs: a tool's output can carry a URL or a path.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import subprocess
import threading
import time
import weakref
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import IO, Any, overload

from sift.kernel import subprocess_confine as confine
from sift.kernel.background_group import GROUP, Patience
from sift.kernel.long_lived import LongLivedChild as LongLivedChild
from sift.kernel.long_lived import start_long_lived as start_long_lived
from sift.kernel.long_lived import started_or_ended as started_or_ended
from sift.kernel.media_frames import Pixels
from sift.kernel.sizes import size_said
from sift.kernel.subprocess_capture import capture_once as _capture_once
from sift.kernel.subprocess_jobs import (
    _EXTENDED_LIMIT_INFORMATION,
    _IO_ACCOUNTING,
    _OVER_MEMORY,
    _io_accounting,
    _job_api,
    _job_ids,
    _job_peak,
    _job_time,
    _kill_on_close_limits,
    _MemoryWatch,
    _over_memory,
    _set_rate,
)
from sift.kernel.subprocess_policy import (
    FFMPEG,
    FFPROBE,
    LIBWEBP,
    Plan,
    program,
    without_the_list,
)
from sift.kernel.subprocess_priority import (
    IO_PRIORITY_VERY_LOW as IO_PRIORITY_VERY_LOW,
)
from sift.kernel.subprocess_priority import (
    MEMORY_PRIORITY_VERY_LOW as MEMORY_PRIORITY_VERY_LOW,
)
from sift.kernel.subprocess_priority import (
    Priority,
    _process_api,
    background_memory_limit,
    creation_flags,
    launch_prefix,
    lower_disk_and_memory,
    memory_limit_for,
    planned_memory,
    read_disk_and_memory,
    set_machine_memory,
    step_aside,
)
from sift.kernel.subprocess_priority import PriorityHandle as PriorityHandle
from sift.kernel.thread_marks import waits_on_storage

_READ_CHUNK = 1 << 16  # 64 KiB per read

# Past the cap output is read and thrown away, so the tool never blocks on a full pipe.
_MAX_OUTPUT_BYTES = 16 * 1024 * 1024


class SubprocessError(Exception):
    """A tool could not be started, or did not finish within its time budget."""


class ToolFailed(SubprocessError):
    """A tool ended with a non-zero status; `said` is the tail of what it wrote to its errors."""

    def __init__(self, message: str, *, returncode: int, said: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.said = said


#: How much of a failed tool's error output its failure keeps, from the end. A decoder's cause comes
#: first and its consequences after, so this holds the whole of an ordinary refusal.
SAID_TAIL_CHARS = 2000


class TookTooLong(SubprocessError):
    """A tool ran past its time limit and was stopped: a hung read more often than broken bytes."""


class OutputTooLong(SubprocessError):
    """A tool's answer ran past what Sift keeps of one, so only part of it was read."""


class ToolIsALauncher(SubprocessError):
    """The tool Sift found starts another program, which a job of its own refuses; worded for a
    person, since every start of it fails until they change it."""


#: The tools whose path a setting names (`SIFT_FFMPEG_PATH`).
_NAMED_TOOLS = frozenset({FFMPEG, FFPROBE, *LIBWEBP})


#: The words every launcher refusal carries, by which one is known again once an error has been
#: wrapped in another (`says_launcher`).
_A_LAUNCHER = "The program is a launcher that starts another program"


def says_launcher(error: BaseException) -> bool:
    """Whether this failure is a tool refused as a launcher, however it was wrapped on the way."""
    return _A_LAUNCHER in str(error)


def _launcher(named: str) -> ToolIsALauncher:
    name = program([named])
    said = (
        f"Sift can't run the {name} you have installed. {_A_LAUNCHER}, and Sift doesn't let a "
        "media tool start other programs."
    )
    if name in _NAMED_TOOLS:
        # A path given in a setting wins over the folder of Sift's own tools.
        place = (
            "in Sift's own vendor\\bin folder"
            if Path(named).parent == Path()
            else f"where SIFT_{name.upper()}_PATH says"
        )
        said += f" Put the real {name}.exe {place}, then restart Sift."
    return ToolIsALauncher(said)


async def refuse_launchers(*programs: str) -> None:
    """`ToolIsALauncher` for the first of these tools no start of Sift's can run. Proven once per
    program, so asking before each job costs a lookup."""

    def ask() -> None:
        for one in programs:
            try:
                confine.refuse_launcher(one)
            except confine.StartsAnother as refused:
                raise _launcher(one) from refused

    await asyncio.to_thread(ask)


def _prepared(
    argv: list[str],
    extra_env: Mapping[str, str] | None = None,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> tuple[Plan, bool, confine.Opened | None]:
    """`subprocess_confine.prepare`, a launcher refused in words."""
    try:
        return confine.prepare(argv, extra_env, confined, writes)
    except confine.StartsAnother as refused:
        raise _launcher(argv[0]) from refused


def said_tail(stderr: bytes | None) -> str:
    """At most `SAID_TAIL_CHARS` of what a tool wrote to its errors, as text: its first line, a
    cause a tool of many outputs follows with a line per output, and the rest from the end."""
    said = without_the_list(stderr or b"").decode("utf-8", "replace").strip()
    if len(said) <= SAID_TAIL_CHARS:
        return said
    first = said.splitlines()[0][: SAID_TAIL_CHARS // 4]
    return first + "\n" + said[-(SAID_TAIL_CHARS - len(first) - 1) :]


#: The statuses Windows ends a program with when it could not be started at all: a file it needs
#: in use, a library missing, not a program for this machine, a library that would not initialise.
_NEVER_STARTED = frozenset({0xC0000043, 0xC0000135, 0xC000007B, 0xC0000142})

#: What a caller says of such a tool in place of the words it never wrote.
NEVER_STARTED = "it couldn't start because a file it needs is in use or missing"


def could_not_start(returncode: int) -> bool:
    """Whether this exit status is Windows saying the program never started."""
    return returncode & 0xFFFFFFFF in _NEVER_STARTED


def unsaid(returncode: int) -> str:
    """What to say of a tool that ended badly and wrote nothing."""
    return NEVER_STARTED if could_not_start(returncode) else "no detail"


@dataclass(frozen=True, slots=True)
class SubprocessResult:
    """What a finished tool left behind: its exit status and the two streams, as raw bytes."""

    returncode: int
    stdout: bytes
    stderr: bytes


#: Told each line a tool writes to its output, as it writes it, for a tool reporting progress.
OnLine = Callable[[str], None]


_LINE_BREAK = re.compile(r"[\r\n]")


#: What a tool is given on its input: the bytes, or pieces written one after another, so that one
#: piece said many times is held once.
ToolInput = bytes | Sequence[bytes]


async def run(
    argv: list[str],
    *,
    time_limit: float,
    capture_stdout: bool = True,
    priority: Priority = Priority.NORMAL,
    stdin: ToolInput | None = None,
    on_line: OnLine | None = None,
    extra_env: Mapping[str, str] | None = None,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> SubprocessResult:
    """Run `argv` to completion on threads, killed with all it started past `time_limit` or on
    cancel; `SubprocessError` if it will not run. A refusal a mender rewrites is run once more.
    `confined=True` confines a program reading anybody's file, to write only `writes`."""

    async def once(command: list[str]) -> SubprocessResult:
        started = time.perf_counter()
        process = await _spawn(
            command,
            priority,
            stdin=stdin is not None,
            stdout=capture_stdout,
            extra_env=extra_env,
            confined=confined,
            writes=writes,
        )
        stdout, stderr, cut = await _collect_within(
            process, command, stdin=stdin, on_line=on_line, time_limit=time_limit, started=started
        )
        if process in _OVER_MEMORY:
            raise SubprocessError(_over_memory(command))
        # Streamed lines were each handed over whole; otherwise the output is the answer.
        if cut and on_line is None:
            raise OutputTooLong(
                f"{command[0]!r} answered with more than {size_said(_MAX_OUTPUT_BYTES)},"
                " which is over the limit"
            )
        return SubprocessResult(
            returncode=process.returncode or 0, stdout=stdout, stderr=without_the_list(stderr)
        )

    result = await once(argv)
    if result.returncode == 0:
        return result
    again = await _mended(argv, said_tail(result.stderr))
    return result if again is None else await once(again)


async def _collect_within(
    process: subprocess.Popen[bytes],
    argv: list[str],
    *,
    stdin: ToolInput | None,
    on_line: OnLine | None,
    time_limit: float,
    started: float,
) -> tuple[bytes, bytes, bool]:
    """The tool's output, read to the end within `time_limit`, and whether its output passed the
    cap; the tool killed if it overruns."""
    patience = patience_with(process, time_limit)
    collecting = asyncio.ensure_future(_collect(process, stdin, on_line))
    try:
        given: float | None = time_limit
        while given is not None:
            if (await asyncio.wait((collecting,), timeout=given))[0]:
                return collecting.result()
            given = patience.longer()
        await _kill(process)
        raise TookTooLong(f"{argv[0]!r} took too long and was stopped")
    except asyncio.CancelledError:
        # The kill before any wait: a second cancel ends a wait, and the tool must be gone by then.
        await _kill(process)
        raise
    finally:
        collecting.add_done_callback(_nobody_waits)
        collecting.cancel()
        _ran(process, started)
        # Closing the job ends whatever the tool started, after a kill or an ordinary exit.
        await _given_back(process)


def _nobody_waits(read: asyncio.Future[Any]) -> None:
    """Take what the reading of a killed tool ended in, or the loop says nobody did."""
    if not read.cancelled():
        read.exception()


async def _spawn(
    argv: list[str],
    priority: Priority,
    *,
    stdin: bool,
    stdout: bool,
    extra_env: Mapping[str, str] | None = None,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> subprocess.Popen[bytes]:
    """Start the tool on a thread, in its own job on Windows; `SubprocessError` if it cannot."""
    paused = _paused_start()

    def start() -> subprocess.Popen[bytes]:
        process = _start(argv, priority, paused, stdin, stdout, extra_env, confined, writes)
        try:
            _hold_then_start(process, priority, paused)
        except BaseException:
            # Nobody would wait for it: left running, it holds its input open until it ends.
            _abandon(process)
            raise
        return process

    try:
        return await started_or_ended(start)
    except OSError as exc:
        raise SubprocessError(f"couldn't run {argv[0]!r}") from exc


def _start(
    argv: list[str],
    priority: Priority,
    paused: int,
    stdin: bool,
    stdout: bool,
    extra_env: Mapping[str, str] | None,
    confined: bool | None,
    writes: Sequence[Path],
) -> subprocess.Popen[bytes]:
    """Start the tool as `subprocess_confine.prepare` plans it; not yet in its job."""
    chosen, confining, opened = _prepared(argv, extra_env, confined, writes)
    with confine.launching(opened), confine.confining(confining):
        process = subprocess.Popen(  # noqa: S603 (a list, never a shell; see the module header)
            [*launch_prefix(priority), *chosen.argv],
            stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
            stdout=subprocess.PIPE if stdout else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=creation_flags(priority) | paused,
            env=chosen.variables,
        )
    confine.launched(process, chosen, opened)
    return process


# --- the whole tree, on Windows -------------------------------------------------------------------
# A kill reaches one process, and a one-file launcher's real program is its child; a kill-on-close
# job ends everything the tool started when its last handle closes.

#: Each tool's job handle, closed exactly once by a finaliser; weak, so no tool is kept alive.
_JOBS: weakref.WeakKeyDictionary[subprocess.Popen[bytes], weakref.finalize[Any, Any]] = (
    weakref.WeakKeyDictionary()
)


@cache
def _memory_watch() -> _MemoryWatch | None:
    api = _job_api()
    return None if api is None else _MemoryWatch(api)


def _close_job(api: Any, job: int, key: int | None) -> None:
    """Close a tool's job, having first stopped listening for it."""
    if key is not None:
        watch = _memory_watch()
        if watch is not None:
            watch.forget(key)
    # Under the rate's lock, so `hold_background` never sets a rate on a handle closed beside it.
    global _tools_ended
    with _RATE_LOCK:
        if job in _LIVE_JOBS:
            _LIVE_JOBS.discard(job)
            _tools_ended += _job_time(api, job)
        api.CloseHandle(job)


# --- the share of the processor a background tool may use -----------------------------------------
# Background children are held together (`kernel.background_group`). One that Windows would not put
# in the group is held alone, to the share one tool has.

#: The rate each tool outside the group is held to, in hundredths of a percent, or None.
_background_rate: int | None = None
#: The background tools outside the group, so a moved rate reaches the ones already running.
_BACKGROUND: weakref.WeakSet[subprocess.Popen[bytes]] = weakref.WeakSet()
#: So a rate is never set on a handle another thread has just closed.
_RATE_LOCK = threading.Lock()
#: The children in the group: only these are given longer while it is held.
_TOGETHER: weakref.WeakSet[subprocess.Popen[bytes]] = weakref.WeakSet()


def hold_background(rate: int | None) -> None:
    """Hold each background tool outside the group, running ones too, to `rate` hundredths of a
    percent, or None."""
    global _background_rate
    api = _job_api()
    with _RATE_LOCK:
        if rate == _background_rate:
            return
        _background_rate = rate
        if api is None:
            return
        for process in list(_BACKGROUND):
            close = _JOBS.get(process)
            held = None if close is None else close.peek()
            if held is not None:
                _set_rate(api, held[2][1], rate)


def cores_held_apart() -> float:
    """What the background tools outside the group may use together now, in cores."""
    with _RATE_LOCK:
        closes = [_JOBS.get(process) for process in list(_BACKGROUND)]
        apart = sum(close is not None and close.alive for close in closes)
        return apart * (_background_rate or 0) * (os.cpu_count() or 1) / 10_000


def background_rate() -> int | None:
    """The rate each background tool outside the group is held to now, or None while none is."""
    return _background_rate


def _contain(
    process: subprocess.Popen[bytes],
    memory_limit: int | None = None,
    *,
    background: bool = False,
) -> None:
    """Put a freshly started tool into a job of its own, on Windows; a refusal still runs it."""
    api = _job_api()
    if api is None:
        return
    import ctypes

    job = api.CreateJobObjectW(None, None)
    if not job:
        return
    processes = confine.process_limit(process)
    limits = _kill_on_close_limits(memory_limit, processes)
    key = None
    if memory_limit is not None:
        watch = _memory_watch()
        key = None if watch is None else watch.watch(job, process)
        if key is None:
            # A limit nobody hears would leave a tool refused memory and never ended.
            limits = _kill_on_close_limits(None, processes)
    # The process handle `subprocess` holds: the one thing Windows accepts to name the process.
    handle = int(process._handle)  # type: ignore[attr-defined, unused-ignore]
    # The group first: a job can only be put inside one already around the process.
    together = background and GROUP.take(handle)
    if not (
        api.SetInformationJobObject(
            job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        and api.AssignProcessToJobObject(job, handle)
    ):
        _close_job(api, job, key)
        return
    _JOBS[process] = weakref.finalize(process, _close_job, api, job, key)
    with _RATE_LOCK:
        _LIVE_JOBS.add(job)
    if together:
        _TOGETHER.add(process)
    elif background:
        with _RATE_LOCK:
            _BACKGROUND.add(process)
            if _background_rate is not None:
                _set_rate(api, job, _background_rate)


# --- a tool held until its job holds it ---------------------------------------------------------
# A tool started running reads before it is put in its job, and the job never counts those bytes
# (a quick enough tool has finished first), so it starts paused and is let go once it is held.

#: `CREATE_SUSPENDED`.
_PAUSED = 0x00000004


def _paused_start() -> int:
    """The creation flag that holds a tool still until `_hold_then_start`, where it can be let go."""
    return _PAUSED if _job_api() is not None and _process_api() is not None else 0


def _hold_then_start(process: subprocess.Popen[bytes], priority: Priority, paused: int) -> None:
    """Lower and contain a freshly started tool, then let it run if it was started paused. One
    that raises here is never let go: its caller ends it (`_abandon`)."""
    step_aside(process, priority)
    _contain(process, memory_limit_for(priority), background=priority is Priority.BACKGROUND)
    if paused:
        _let_go(process)


def _abandon(process: subprocess.Popen[bytes]) -> None:
    """End a tool nobody will wait for, and let go of its pipes and its job."""
    with contextlib.suppress(OSError):
        process.kill()
    process.wait()
    _release(process)
    _close_pipes(process)


def _let_go(process: subprocess.Popen[bytes]) -> None:
    """Start a paused tool; one that will not start is ended, never left waiting for its limit."""
    handle = int(process._handle)  # type: ignore[attr-defined, unused-ignore]
    if _process_api().NtResumeProcess(handle) != 0:
        process.kill()


#: `PROCESS_SUSPEND_RESUME`: the one right letting a paused tool go needs.
_MAY_RESUME = 0x0800


def _let_go_by_id(pid: int) -> bool:
    """Start a paused tool known only by its id, which then runs uncontained; False if it cannot."""
    api = _job_api()
    handle = api.OpenProcess(_MAY_RESUME, False, pid)
    if not handle:
        return False
    try:
        return bool(_process_api().NtResumeProcess(handle) == 0)
    finally:
        api.CloseHandle(handle)


# --- the processor time Sift's tools have used, for `kernel.device_load` ------------------------

#: The job handles still open, read under `_RATE_LOCK` so none is closed while it is asked.
_LIVE_JOBS: set[int] = set()
#: Processor time of the tools whose jobs have closed, in 100 ns units.
_tools_ended = 0


def tools_time() -> tuple[int, frozenset[int]]:
    """The processor time every tool has used, in 100 ns units, and the ids of those running."""
    api = _job_api()
    if api is None:
        return 0, frozenset()
    with _RATE_LOCK:
        jobs = list(_LIVE_JOBS)
        used = _tools_ended + sum(_job_time(api, job) for job in jobs)
        ids = frozenset(one for job in jobs for one in _job_ids(api, job))
    return used, ids


def _job_of(process: subprocess.Popen[bytes] | None) -> tuple[Any, int] | None:
    """The job calls and the tool's job, while its job is open; None where there is none."""
    close = None if process is None else _JOBS.get(process)
    held = None if close is None else close.peek()
    return None if held is None else (held[2][0], held[2][1])


def processor_seconds(process: subprocess.Popen[bytes] | None) -> float | None:
    """The processor time the tool and all it started have used; None where there is no job."""
    held = _job_of(process)
    return None if held is None else _job_time(*held) / 1e7


def patience_with(process: subprocess.Popen[bytes] | None, seconds: float) -> Patience:
    """A time limit for this child, which counts its processor time while the group holds it; for
    a child outside the group, the clock alone."""
    together = process is not None and process in _TOGETHER
    return Patience(seconds, lambda: processor_seconds(process) if together else None)


def _read_bytes(process: subprocess.Popen[bytes] | None) -> int:
    """What the tool and all it started have read, from its job; 0 where there is no job."""
    held = _job_of(process)
    if held is None:
        return 0
    import ctypes

    api, job = held
    info = _io_accounting()()
    if not api.QueryInformationJobObject(
        job, _IO_ACCOUNTING, ctypes.byref(info), ctypes.sizeof(info), None
    ):
        return 0
    return int(info.ReadTransferCount)


def read_peak(process: subprocess.Popen[bytes] | None) -> int | None:
    """The most memory the tool and all it started committed together, from its job, in bytes;
    None where there is no job or it cannot be read. Before `_release`."""
    held = _job_of(process)
    return None if held is None else _job_peak(*held)


def _ran(process: subprocess.Popen[bytes] | None, started: float) -> None:
    """File one run of a tool, what it read and its peak memory, to the job it ran for. Before
    `_release`."""
    # Here, not at the top: this module is loaded by bare interpreters with no logging installed.
    from sift.kernel.log import job_cost

    cost = job_cost()
    if cost is not None:
        cost.launched(started, time.perf_counter(), _read_bytes(process), read_peak(process))


def _close_tree(process: subprocess.Popen[bytes]) -> None:
    """Close the tool's job handle, once, which ends anything still in it."""
    close = _JOBS.pop(process, None)
    if close is not None:
        close()


def _release(process: subprocess.Popen[bytes]) -> None:
    """Close the tool's job and its outputs. On a thread: from the loop, `_given_back`."""
    _close_tree(process)
    confine.released(process)


async def _given_back(process: subprocess.Popen[bytes]) -> None:
    """`_release` from the loop: the outputs are closed on a thread, because each label waits on
    its disk. A cancel is passed on once they are closed, so nobody meets one still open."""
    _close_tree(process)
    opened = confine.taken(process)
    if opened is None:
        return
    closing = asyncio.ensure_future(asyncio.to_thread(confine.close_outputs, opened))
    try:
        await asyncio.shield(closing)
    except asyncio.CancelledError:
        await asyncio.wait((closing,))
        raise


#: Given a refused command and the end of what its tool said, the command to try once more, or
#: None. Registered by the module that knows the tool (`mends_refusals`).
Mender = Callable[[list[str], str], Awaitable[list[str] | None]]

_MENDERS: list[Mender] = []


def mends_refusals(mender: Mender) -> None:
    """Have `capture` and `run` try a refused command once more as `mender` rewrites it."""
    if mender not in _MENDERS:
        _MENDERS.append(mender)


async def _mended(argv: list[str], said: str) -> list[str] | None:
    """The first rewrite of a refused command a mender offers, or None."""
    for mender in _MENDERS:
        again = await mender(argv, said)
        if again is not None:
            return again
    return None


@overload
async def capture(
    argv: list[str],
    *,
    time_limit: float,
    priority: Priority = ...,
    confined: bool | None = ...,
    writes: Sequence[Path] = ...,
) -> bytes: ...


@overload
async def capture(
    argv: list[str],
    *,
    time_limit: float,
    priority: Priority = ...,
    confined: bool | None = ...,
    writes: Sequence[Path] = ...,
    wanted: int,
) -> Pixels: ...


async def capture(
    argv: list[str],
    *,
    time_limit: float,
    priority: Priority = Priority.NORMAL,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
    wanted: int = 0,
) -> Pixels:
    """Run `argv` on threads and hand back all it wrote, uncapped; killed past `time_limit` or on
    cancel. A non-zero exit raises `ToolFailed` with the end of what the tool said, unless a
    mender rewrites the command and the rewrite succeeds (`mends_refusals`). `confined` and
    `writes` are as `run` takes them.

    With `wanted`, that many bytes are read, into a buffer used before (`buffer_of`)."""
    try:
        return await _capture_once(
            argv,
            time_limit=time_limit,
            priority=priority,
            confined=confined,
            writes=writes,
            wanted=wanted,
        )
    except ToolFailed as refused:
        again = await _mended(argv, refused.said)
        if again is None:
            raise
    return await _capture_once(
        again,
        time_limit=time_limit,
        priority=priority,
        confined=confined,
        writes=writes,
        wanted=wanted,
    )


async def _collect(
    process: subprocess.Popen[bytes],
    stdin: ToolInput | None = None,
    on_line: OnLine | None = None,
) -> tuple[bytes, bytes, bool]:
    """Read both streams to EOF, each bounded, while feeding the input, then reap; and whether the
    output passed the cap.

    On threads of its own: a shared pool short of three would deadlock the tool."""
    own = ThreadPoolExecutor(max_workers=3, thread_name_prefix="sift-tool-pipes")
    read = False
    try:
        (stdout, cut), (stderr, _), _ = await asyncio.gather(
            _capped_read(process.stdout, own, on_line),
            _capped_read(process.stderr, own),
            _feed(process, stdin, own),
        )
        await asyncio.get_running_loop().run_in_executor(own, process.wait)
        read = True
    finally:
        own.shutdown(wait=False)
        if read:
            _close_pipes(process)
        else:
            # A pipe is closed only once no thread reads it, which is after the caller's kill.
            asyncio.get_running_loop().run_in_executor(None, _close_when_read, own, process)
    return stdout, stderr, cut


def _close_pipes(process: subprocess.Popen[bytes]) -> None:
    """Let go of the tool's three pipes."""
    for pipe in (process.stdin, process.stdout, process.stderr):
        if pipe is not None:
            with contextlib.suppress(OSError):
                pipe.close()


@waits_on_storage
def _close_when_read(threads: ThreadPoolExecutor, process: subprocess.Popen[bytes]) -> None:
    """Close the tool's pipes once the threads reading them have ended."""
    threads.shutdown(wait=True)
    _close_pipes(process)


async def _feed(
    process: subprocess.Popen[bytes], payload: ToolInput | None, threads: Executor
) -> None:
    """Hand the tool its input and close it; a broken pipe is an ordinary end."""
    pipe = process.stdin
    if payload is None or pipe is None:
        return

    def write_and_close() -> None:
        with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
            for part in (payload,) if isinstance(payload, bytes) else payload:
                pipe.write(part)
            pipe.flush()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
            pipe.close()

    await asyncio.get_running_loop().run_in_executor(threads, write_and_close)


def _read_some(pipe: IO[bytes]) -> bytes:
    """What the tool has written so far, up to a chunk: the raw descriptor never waits for more."""
    return os.read(pipe.fileno(), _READ_CHUNK)


async def _capped_read(
    stream: IO[bytes] | None, threads: Executor, on_line: OnLine | None = None
) -> tuple[bytes, bool]:
    """Read a stream to EOF keeping at most the cap, handing each line to `on_line` on the loop;
    and whether there was more than the cap."""
    if stream is None:
        return b"", False
    loop = asyncio.get_running_loop()
    buffer = bytearray()
    pending = ""
    while len(buffer) <= _MAX_OUTPUT_BYTES:
        chunk = await loop.run_in_executor(threads, _read_some, stream)
        if not chunk:
            if on_line is not None and pending.strip():
                _tell(on_line, pending)
            return bytes(buffer), False
        buffer.extend(chunk)
        if on_line is not None:
            pending = _lines(pending + chunk.decode("utf-8", "replace"), on_line)
    while True:
        chunk = await loop.run_in_executor(threads, _read_some, stream)
        if not chunk:
            break
        if on_line is not None:
            pending = _lines(pending + chunk.decode("utf-8", "replace"), on_line)
    return bytes(buffer[:_MAX_OUTPUT_BYTES]), True


def _lines(text: str, on_line: OnLine) -> str:
    """Hand over every complete line in `text`, split on carriage returns too; return the tail."""
    parts = _LINE_BREAK.split(text)
    tail = parts.pop()
    for part in parts:
        if part.strip():
            _tell(on_line, part)
    return tail


def _tell(on_line: OnLine, line: str) -> None:
    """Hand one line over; a caller that raises must not stop the read and hang the tool."""
    with contextlib.suppress(Exception):
        on_line(line.strip())


async def _kill(process: subprocess.Popen[bytes] | asyncio.subprocess.Process) -> None:
    """Kill a tool and reap it, tolerating one that has already exited; `_release` ends its tree.
    One still there a while after holds the storage it was reading (`lanes.outlasting`)."""
    # Here, not at the top: this module is loaded by bare interpreters with no logging installed.
    from sift.kernel import lanes

    with contextlib.suppress(ProcessLookupError):
        process.kill()
    await lanes.outlasting(asyncio.ensure_future(_reaped(process)))


async def _reaped(process: subprocess.Popen[bytes] | asyncio.subprocess.Process) -> None:
    if isinstance(process, subprocess.Popen):
        await asyncio.to_thread(process.wait)
        return
    with contextlib.suppress(ProcessLookupError):
        await process.wait()


async def keep(
    argv: list[str], *, priority: Priority = Priority.BACKGROUND
) -> subprocess.Popen[bytes]:
    """Start a tool that is fed on its input and read on its output for as long as it is wanted,
    confined and in its own job like any other; `SubprocessError` if it cannot start."""
    return await _spawn(argv, priority, stdin=True, stdout=True)


async def end(process: subprocess.Popen[bytes]) -> None:
    """Kill a tool started by `keep`, reap it, and close its job. Its pipes are the caller's."""
    try:
        await _kill(process)
    finally:
        await _given_back(process)


def _popen_of(process: asyncio.subprocess.Process) -> subprocess.Popen[bytes] | None:
    """The `Popen` behind a loop-launched tool, which a job is made from, or None."""
    transport = getattr(process, "_transport", None)
    found = None if transport is None else transport.get_extra_info("subprocess")
    return found if isinstance(found, subprocess.Popen) else None


def _close_transport(process: asyncio.subprocess.Process) -> None:
    """Let go of a loop-launched tool's pipes. The loop closes one only at its end, which it never
    reads once a reader fell behind and the tool was killed."""
    process._transport.close()  # type: ignore[attr-defined]


async def _launch_streaming(
    argv: list[str], priority: Priority, *, stdin: bytes | None
) -> tuple[asyncio.subprocess.Process, subprocess.Popen[bytes] | None]:
    """Start a streamed tool on the loop, contained like the others, and the `Popen` behind it."""
    paused = _paused_start()
    chosen, confining, opened = await asyncio.to_thread(_prepared, argv)
    try:
        with confine.launching(opened), confine.confining(confining):
            process = await asyncio.create_subprocess_exec(
                *launch_prefix(priority),
                *chosen.argv,
                stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                creationflags=creation_flags(priority) | paused,
                env=chosen.variables,
            )
    except OSError as exc:
        raise SubprocessError(f"couldn't run {argv[0]!r}") from exc
    held = _popen_of(process)
    if held is not None:
        confine.launched(held, chosen, opened)
        try:
            await asyncio.to_thread(_hold_then_start, held, priority, paused)
        except BaseException:
            await _kill(process)
            _close_transport(process)
            await _given_back(held)
            raise
    elif paused and not _let_go_by_id(process.pid):
        await _kill(process)
        _close_transport(process)
        raise SubprocessError(f"couldn't run {argv[0]!r}")
    return process, held


async def _pump(process: asyncio.subprocess.Process, stdin: bytes | None) -> None:
    """Hand a streamed tool its input and close it; a tool that stops reading early is no fault."""
    if stdin is None or process.stdin is None:
        return
    process.stdin.write(stdin)
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        await process.stdin.drain()
    process.stdin.close()


@contextlib.asynccontextmanager
async def _time_limit(patience: Patience, seconds: float) -> AsyncGenerator[None]:
    """`asyncio.timeout(seconds)`, put off by what `patience` gives each time it passes."""
    loop = asyncio.get_running_loop()
    looking: asyncio.TimerHandle
    async with asyncio.timeout(None) as limit:

        def passed() -> None:
            nonlocal looking
            more = patience.longer()
            if more is None:
                limit.reschedule(loop.time())
            else:
                looking = loop.call_later(more, passed)

        looking = loop.call_later(seconds, passed)
        try:
            yield
        finally:
            looking.cancel()


async def stream(
    argv: list[str],
    *,
    frame_bytes: int,
    time_limit: float,
    priority: Priority = Priority.NORMAL,
    stdin: bytes | None = None,
) -> AsyncGenerator[bytes]:
    """Run a tool and hand back its output in fixed-size pieces; closing the generator kills it."""
    started = time.perf_counter()
    process, held = await _launch_streaming(argv, priority, stdin=stdin)
    feeding = asyncio.ensure_future(_pump(process, stdin))
    output = process.stdout
    if output is None:  # pragma: no cover - stdout is always a pipe above
        raise SubprocessError(f"{argv[0]!r} produced no output stream")
    finished = False
    try:
        async with _time_limit(patience_with(held, time_limit), time_limit):
            while True:
                piece = await output.readexactly(frame_bytes)
                yield piece
    except asyncio.IncompleteReadError:
        finished = True
        await process.wait()
    except TimeoutError:
        raise TookTooLong(f"{argv[0]!r} took too long and was stopped") from None
    finally:
        feeding.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await feeding
        # Never reaped twice: the loop would report a made-up status.
        if process.returncode is None:
            await _kill(process)
        _close_transport(process)
        _ran(held, started)
        if held is not None:
            await _given_back(held)

    if held is not None and held in _OVER_MEMORY:
        raise SubprocessError(_over_memory(argv))
    # Only for a stream that ran out on its own: a killed tool's status says nothing.
    if finished and process.returncode:
        raise SubprocessError(f"{argv[0]!r} failed with status {process.returncode}")


__all__ = [
    "LongLivedChild",
    "OutputTooLong",
    "Priority",
    "SubprocessError",
    "SubprocessResult",
    "TookTooLong",
    "ToolFailed",
    "ToolIsALauncher",
    "_capture_once",
    "_job_api",
    "background_memory_limit",
    "background_rate",
    "creation_flags",
    "end",
    "hold_background",
    "keep",
    "launch_prefix",
    "lower_disk_and_memory",
    "memory_limit_for",
    "planned_memory",
    "read_disk_and_memory",
    "read_peak",
    "refuse_launchers",
    "run",
    "said_tail",
    "set_machine_memory",
    "start_long_lived",
    "step_aside",
    "stream",
]
