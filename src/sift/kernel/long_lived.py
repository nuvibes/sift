# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import subprocess
from collections.abc import Callable
from typing import IO


def _contain(process: subprocess.Popen[bytes], *, background: bool) -> None:
    from sift.kernel import subprocess as tools

    tools._contain(process, background=background)


def _release(process: subprocess.Popen[bytes]) -> None:
    from sift.kernel import subprocess as tools

    tools._release(process)


def started_contained(
    start: Callable[[int], subprocess.Popen[bytes]], *, background: bool
) -> subprocess.Popen[bytes]:
    # quirk: Windows puts only what a process starts after it joined a job into that job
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
    from sift.kernel import subprocess as tools

    return tools._job_of(process) is not None


def let_go(process: subprocess.Popen[bytes]) -> int | None:
    from sift.kernel import subprocess as tools

    peak = tools.read_peak(process)
    _release(process)
    return peak


class LongLivedChild:
    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    @property
    def pid(self) -> int:
        return self._process.pid

    @property
    def returncode(self) -> int | None:
        return self._process.poll()

    def terminate(self) -> None:
        self._process.terminate()

    def kill(self) -> None:
        self._process.kill()

    async def wait(self, *, time_limit: float | None = None) -> int:
        try:
            code = await asyncio.to_thread(self._process.wait, time_limit)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"process {self.pid} did not exit in {time_limit} s") from None
        _release(self._process)
        return code


# quirk: Python's event loop holds a task only weakly, so one nobody keeps can be collected unfinished
_ENDING: set[asyncio.Task[None]] = set()


async def started_or_ended(
    launch: Callable[[], subprocess.Popen[bytes]],
) -> subprocess.Popen[bytes]:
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

    with contextlib.suppress(Exception):
        await asyncio.to_thread(tools._abandon, await starting)


async def start_long_lived(
    argv: list[str],
    *,
    stdout: IO[bytes] | int = subprocess.DEVNULL,
    stderr: IO[bytes] | int = subprocess.DEVNULL,
) -> LongLivedChild:
    from sift.kernel.subprocess import SubprocessError
    from sift.kernel.subprocess_policy import tool_environment

    def start(paused: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603
            argv,
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            env=tool_environment(),
            creationflags=paused,
        )

    def launch() -> subprocess.Popen[bytes]:
        return started_contained(start, background=False)

    try:
        started = await started_or_ended(launch)
    except OSError as exc:
        raise SubprocessError(f"couldn't run {argv[0]!r}") from exc
    return LongLivedChild(started)
