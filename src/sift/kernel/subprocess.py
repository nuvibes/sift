# SPDX-License-Identifier: AGPL-3.0-or-later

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

_READ_CHUNK = 1 << 16

_MAX_OUTPUT_BYTES = 16 * 1024 * 1024


class SubprocessError(Exception):
    pass


class ToolFailed(SubprocessError):
    def __init__(self, message: str, *, returncode: int, said: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.said = said


SAID_TAIL_CHARS = 2000


class TookTooLong(SubprocessError):
    pass


class OutputTooLong(SubprocessError):
    pass


class ToolIsALauncher(SubprocessError):
    pass


_NAMED_TOOLS = frozenset({FFMPEG, FFPROBE, *LIBWEBP})


_A_LAUNCHER = "The program is a launcher that starts another app"


def says_launcher(error: BaseException) -> bool:
    return _A_LAUNCHER in str(error)


def _launcher(named: str) -> ToolIsALauncher:
    name = program([named])
    said = (
        f"Sift can't run the {name} you have installed. {_A_LAUNCHER}, and Sift doesn't let a "
        "media tool start other apps."
    )
    if name in _NAMED_TOOLS:
        place = (
            "in Sift's own vendor\\bin folder"
            if Path(named).parent == Path()
            else f"where SIFT_{name.upper()}_PATH says"
        )
        said += f" Put the real {name}.exe {place}, then restart Sift."
    return ToolIsALauncher(said)


async def refuse_launchers(*programs: str) -> None:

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
    try:
        return confine.prepare(argv, extra_env, confined, writes)
    except confine.StartsAnother as refused:
        raise _launcher(argv[0]) from refused


def said_tail(stderr: bytes | None) -> str:
    said = without_the_list(stderr or b"").decode("utf-8", "replace").strip()
    if len(said) <= SAID_TAIL_CHARS:
        return said
    first = said.splitlines()[0][: SAID_TAIL_CHARS // 4]
    return first + "\n" + said[-(SAID_TAIL_CHARS - len(first) - 1) :]


_NEVER_STARTED = frozenset({0xC0000043, 0xC0000135, 0xC000007B, 0xC0000142})

NEVER_STARTED = "it couldn't start because a file it needs is in use or missing"


def could_not_start(returncode: int) -> bool:
    return returncode & 0xFFFFFFFF in _NEVER_STARTED


def unsaid(returncode: int) -> str:
    return NEVER_STARTED if could_not_start(returncode) else "no detail"


@dataclass(frozen=True, slots=True)
class SubprocessResult:
    returncode: int
    stdout: bytes
    stderr: bytes


OnLine = Callable[[str], None]


_LINE_BREAK = re.compile(r"[\r\n]")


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
        await _kill(process)
        raise
    finally:
        collecting.add_done_callback(_nobody_waits)
        collecting.cancel()
        _ran(process, started)
        await _given_back(process)


def _nobody_waits(read: asyncio.Future[Any]) -> None:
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
    paused = _paused_start()

    def start() -> subprocess.Popen[bytes]:
        process = _start(argv, priority, paused, stdin, stdout, extra_env, confined, writes)
        try:
            _hold_then_start(process, priority, paused)
        except BaseException:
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
    chosen, confining, opened = _prepared(argv, extra_env, confined, writes)
    with confine.launching(opened), confine.confining(confining):
        process = subprocess.Popen(  # noqa: S603
            [*launch_prefix(priority), *chosen.argv],
            stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
            stdout=subprocess.PIPE if stdout else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=creation_flags(priority) | paused,
            env=chosen.variables,
        )
    confine.launched(process, chosen, opened)
    return process


# quirk: A kill on Windows ends one process, and a one-file launcher's real program is its child

_JOBS: weakref.WeakKeyDictionary[subprocess.Popen[bytes], weakref.finalize[Any, Any]] = (
    weakref.WeakKeyDictionary()
)


@cache
def _memory_watch() -> _MemoryWatch | None:
    api = _job_api()
    return None if api is None else _MemoryWatch(api)


def _close_job(api: Any, job: int, key: int | None) -> None:
    if key is not None:
        watch = _memory_watch()
        if watch is not None:
            watch.forget(key)
    global _tools_ended
    with _RATE_LOCK:
        if job in _LIVE_JOBS:
            _LIVE_JOBS.discard(job)
            _tools_ended += _job_time(api, job)
        api.CloseHandle(job)


_background_rate: int | None = None
_BACKGROUND: weakref.WeakSet[subprocess.Popen[bytes]] = weakref.WeakSet()
_RATE_LOCK = threading.Lock()
_TOGETHER: weakref.WeakSet[subprocess.Popen[bytes]] = weakref.WeakSet()


def hold_background(rate: int | None) -> None:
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
    with _RATE_LOCK:
        closes = [_JOBS.get(process) for process in list(_BACKGROUND)]
        apart = sum(close is not None and close.alive for close in closes)
        return apart * (_background_rate or 0) * (os.cpu_count() or 1) / 10_000


def background_rate() -> int | None:
    return _background_rate


def _contain(
    process: subprocess.Popen[bytes],
    memory_limit: int | None = None,
    *,
    background: bool = False,
) -> None:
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
            # quirk: A media decoder that is refused memory retries for ever instead of failing
            limits = _kill_on_close_limits(None, processes)
    handle = int(process._handle)  # type: ignore[attr-defined, unused-ignore]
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


_PAUSED = 0x00000004


def _paused_start() -> int:
    return _PAUSED if _job_api() is not None and _process_api() is not None else 0


def _hold_then_start(process: subprocess.Popen[bytes], priority: Priority, paused: int) -> None:
    step_aside(process, priority)
    _contain(process, memory_limit_for(priority), background=priority is Priority.BACKGROUND)
    if paused:
        _let_go(process)


def _abandon(process: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(OSError):
        process.kill()
    process.wait()
    _release(process)
    _close_pipes(process)


def _let_go(process: subprocess.Popen[bytes]) -> None:
    handle = int(process._handle)  # type: ignore[attr-defined, unused-ignore]
    if _process_api().NtResumeProcess(handle) != 0:
        process.kill()


_MAY_RESUME = 0x0800


def _let_go_by_id(pid: int) -> bool:
    api = _job_api()
    handle = api.OpenProcess(_MAY_RESUME, False, pid)
    if not handle:
        return False
    try:
        return bool(_process_api().NtResumeProcess(handle) == 0)
    finally:
        api.CloseHandle(handle)


_LIVE_JOBS: set[int] = set()
_tools_ended = 0


def tools_time() -> tuple[int, frozenset[int]]:
    api = _job_api()
    if api is None:
        return 0, frozenset()
    with _RATE_LOCK:
        jobs = list(_LIVE_JOBS)
        used = _tools_ended + sum(_job_time(api, job) for job in jobs)
        ids = frozenset(one for job in jobs for one in _job_ids(api, job))
    return used, ids


def _job_of(process: subprocess.Popen[bytes] | None) -> tuple[Any, int] | None:
    close = None if process is None else _JOBS.get(process)
    held = None if close is None else close.peek()
    return None if held is None else (held[2][0], held[2][1])


def processor_seconds(process: subprocess.Popen[bytes] | None) -> float | None:
    held = _job_of(process)
    return None if held is None else _job_time(*held) / 1e7


def patience_with(process: subprocess.Popen[bytes] | None, seconds: float) -> Patience:
    together = process is not None and process in _TOGETHER
    return Patience(seconds, lambda: processor_seconds(process) if together else None)


def _read_bytes(process: subprocess.Popen[bytes] | None) -> int:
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
    held = _job_of(process)
    return None if held is None else _job_peak(*held)


def _ran(process: subprocess.Popen[bytes] | None, started: float) -> None:
    from sift.kernel.log import job_cost

    cost = job_cost()
    if cost is not None:
        cost.launched(started, time.perf_counter(), _read_bytes(process), read_peak(process))


def _close_tree(process: subprocess.Popen[bytes]) -> None:
    close = _JOBS.pop(process, None)
    if close is not None:
        close()


def _release(process: subprocess.Popen[bytes]) -> None:
    _close_tree(process)
    confine.released(process)


async def _given_back(process: subprocess.Popen[bytes]) -> None:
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


Mender = Callable[[list[str], str], Awaitable[list[str] | None]]

_MENDERS: list[Mender] = []


def mends_refusals(mender: Mender) -> None:
    if mender not in _MENDERS:
        _MENDERS.append(mender)


async def _mended(argv: list[str], said: str) -> list[str] | None:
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
            asyncio.get_running_loop().run_in_executor(None, _close_when_read, own, process)
    return stdout, stderr, cut


def _close_pipes(process: subprocess.Popen[bytes]) -> None:
    for pipe in (process.stdin, process.stdout, process.stderr):
        if pipe is not None:
            with contextlib.suppress(OSError):
                pipe.close()


@waits_on_storage
def _close_when_read(threads: ThreadPoolExecutor, process: subprocess.Popen[bytes]) -> None:
    threads.shutdown(wait=True)
    _close_pipes(process)


async def _feed(
    process: subprocess.Popen[bytes], payload: ToolInput | None, threads: Executor
) -> None:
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
    return os.read(pipe.fileno(), _READ_CHUNK)


async def _capped_read(
    stream: IO[bytes] | None, threads: Executor, on_line: OnLine | None = None
) -> tuple[bytes, bool]:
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
    parts = _LINE_BREAK.split(text)
    tail = parts.pop()
    for part in parts:
        if part.strip():
            _tell(on_line, part)
    return tail


def _tell(on_line: OnLine, line: str) -> None:
    with contextlib.suppress(Exception):
        on_line(line.strip())


async def _kill(process: subprocess.Popen[bytes] | asyncio.subprocess.Process) -> None:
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
    return await _spawn(argv, priority, stdin=True, stdout=True)


async def end(process: subprocess.Popen[bytes]) -> None:
    try:
        await _kill(process)
    finally:
        await _given_back(process)


def _popen_of(process: asyncio.subprocess.Process) -> subprocess.Popen[bytes] | None:
    transport = getattr(process, "_transport", None)
    found = None if transport is None else transport.get_extra_info("subprocess")
    return found if isinstance(found, subprocess.Popen) else None


def _close_transport(process: asyncio.subprocess.Process) -> None:
    process._transport.close()  # type: ignore[attr-defined]


async def _launch_streaming(
    argv: list[str], priority: Priority, *, stdin: bytes | None
) -> tuple[asyncio.subprocess.Process, subprocess.Popen[bytes] | None]:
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
    if stdin is None or process.stdin is None:
        return
    process.stdin.write(stdin)
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        await process.stdin.drain()
    process.stdin.close()


@contextlib.asynccontextmanager
async def _time_limit(patience: Patience, seconds: float) -> AsyncGenerator[None]:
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
    started = time.perf_counter()
    process, held = await _launch_streaming(argv, priority, stdin=stdin)
    feeding = asyncio.ensure_future(_pump(process, stdin))
    output = process.stdout
    if output is None:  # pragma: no cover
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
        if process.returncode is None:
            await _kill(process)
        _close_transport(process)
        _ran(held, started)
        if held is not None:
            await _given_back(held)

    if held is not None and held in _OVER_MEMORY:
        raise SubprocessError(_over_memory(argv))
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
