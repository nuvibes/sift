# SPDX-License-Identifier: AGPL-3.0-or-later
"""A child that runs for as long as Sift does, contained so it cannot outlive it."""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
from collections.abc import Callable
from typing import IO


def _contain(process: subprocess.Popen[bytes], *, background: bool) -> None:
    """The tool runner's containment, asked at the call so a stand-in for it is the one used."""
    from sift.kernel import subprocess as tools

    tools._contain(process, background=background)


def _release(process: subprocess.Popen[bytes]) -> None:
    from sift.kernel import subprocess as tools

    tools._release(process)


def started_contained(
    start: Callable[[int], subprocess.Popen[bytes]], *, background: bool
) -> subprocess.Popen[bytes]:
    """`start(flags)` a child held still, put it in a kill-on-close job of its own, then let it go,
    so a launcher's real program starts inside the job. One the job refuses still runs. A
    `background` child also goes in the group held to the share (`kernel.background_group`)."""
    from sift.kernel import subprocess as tools

    paused = tools._paused_start()
    child = start(paused)
    try:
        _contain(child, background=background)
    finally:
        if paused:
            tools._let_go(child)
    return child


def in_a_job(process: subprocess.Popen[bytes]) -> bool:
    """Whether the child's job is open: its processor time is then counted with the tools'."""
    from sift.kernel import subprocess as tools

    return tools._job_of(process) is not None


def let_go(process: subprocess.Popen[bytes]) -> int | None:
    """Close an ended child's job: the most memory it committed, in bytes, or None if unread."""
    from sift.kernel import subprocess as tools

    peak = tools.read_peak(process)
    _release(process)
    return peak


class LongLivedChild:
    """A child that runs until told to stop; on Windows, dropping this ends it with its job."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    @property
    def pid(self) -> int:
        return self._process.pid

    @property
    def returncode(self) -> int | None:
        """The exit status, or None while it runs. Asked of the process each time, never cached."""
        return self._process.poll()

    def terminate(self) -> None:
        """Ask it to stop. On Windows there is no asking: this ends it, the same as `kill`."""
        self._process.terminate()

    def kill(self) -> None:
        self._process.kill()

    async def wait(self, *, time_limit: float | None = None) -> int:
        """Wait for it to exit on a thread and release its job; `TimeoutError` past `time_limit`."""
        try:
            code = await asyncio.to_thread(self._process.wait, time_limit)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"process {self.pid} did not exit in {time_limit} s") from None
        _release(self._process)
        return code


#: The ends of tools whose start was cancelled: a task nobody holds can be collected unfinished.
_ENDING: set[asyncio.Task[None]] = set()


async def started_or_ended(
    launch: Callable[[], subprocess.Popen[bytes]],
) -> subprocess.Popen[bytes]:
    """`launch()` on a thread. A cancel meanwhile ends what it started, in a task of its own, so a
    second cancel can't leave a tool nobody holds."""
    starting = asyncio.ensure_future(asyncio.to_thread(launch))
    try:
        return await asyncio.shield(starting)
    except asyncio.CancelledError:
        ending = asyncio.create_task(_end_unwanted(starting))
        _ENDING.add(ending)
        ending.add_done_callback(_ENDING.discard)
        await asyncio.shield(ending)
        raise


async def _end_unwanted(starting: asyncio.Future[subprocess.Popen[bytes]]) -> None:
    from sift.kernel import subprocess as tools

    # One that could not start, or is already gone, is nobody's failure any more.
    with contextlib.suppress(Exception):
        await asyncio.to_thread(tools._abandon, await starting)


async def start_long_lived(
    argv: list[str],
    *,
    stdout: IO[bytes] | int = subprocess.DEVNULL,
    stderr: IO[bytes] | int = subprocess.DEVNULL,
) -> LongLivedChild:
    """Start a child that runs until told to stop, contained so it cannot outlive Sift.

    Its input is closed: the desktop shell uses this process's input to ask it to stop.
    """
    # Here, not at the top: the tool runner re-exports this module.
    from sift.kernel.subprocess import SubprocessError
    from sift.kernel.subprocess_policy import tool_environment

    def start(paused: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 (a list, never a shell; see the module header)
            argv,
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            # The launcher's kept few: nothing of Sift's own, its desktop bridge's token included.
            env=tool_environment(),
            creationflags=paused,
        )

    def launch() -> subprocess.Popen[bytes]:
        # The tunnel: a person's downloads and visits go through it.
        return started_contained(start, background=False)

    try:
        started = await started_or_ended(launch)
    except OSError as exc:
        raise SubprocessError(f"couldn't run {argv[0]!r}") from exc
    return LongLivedChild(started)
