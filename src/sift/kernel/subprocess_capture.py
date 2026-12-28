# SPDX-License-Identifier: AGPL-3.0-or-later
"""One run of `kernel.subprocess.capture`: the tool started on a thread, read to the end, reaped.

The runner's own parts are asked for at the call, so a stand-in for one is the one used.
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel.subprocess_jobs import _OVER_MEMORY, _over_memory

if TYPE_CHECKING:
    from sift.kernel.subprocess import Priority


async def capture_once(
    argv: list[str],
    *,
    time_limit: float,
    priority: Priority,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
) -> bytes:
    """`kernel.subprocess.capture`, run once."""
    from sift.kernel import lanes
    from sift.kernel import subprocess as tools

    started = time.perf_counter()
    paused = tools._paused_start()

    def launch() -> subprocess.Popen[bytes]:
        try:
            process = tools._start(argv, priority, paused, False, True, None, confined, writes)
        except OSError as exc:
            raise tools.SubprocessError(f"couldn't run {argv[0]!r}") from exc
        try:
            tools._hold_then_start(process, priority, paused)
        except BaseException:
            process.kill()
            process.communicate()
            raise
        return process

    def talk(process: subprocess.Popen[bytes]) -> tuple[bytes, bytes]:
        try:
            return process.communicate(timeout=time_limit)
        except subprocess.TimeoutExpired as exc:
            # Reaped on the loop's side, bounded: a tool blocked in a read may outlive its kill.
            process.kill()
            raise tools.TookTooLong(f"{argv[0]!r} took too long and was stopped") from exc

    launching = asyncio.ensure_future(asyncio.to_thread(launch))
    try:
        process = await asyncio.shield(launching)
    except asyncio.CancelledError:
        with contextlib.suppress(Exception):
            abandoned = await launching
            abandoned.kill()
            await asyncio.to_thread(abandoned.communicate)
            await tools._given_back(abandoned)
        raise
    talking = asyncio.ensure_future(asyncio.to_thread(talk, process))
    filed = False
    try:
        output, errors = await asyncio.shield(talking)
    except asyncio.CancelledError:
        # The thread cannot be cancelled: ending the tool and all it started closes its pipes,
        # which ends the thread. Filed first: a closed job has no counters left to ask.
        with contextlib.suppress(OSError):
            process.kill()
        tools._ran(process, started)
        filed = True
        tools._close_tree(process)
        await lanes.outlasting(talking)
        raise
    except tools.TookTooLong:
        await lanes.outlasting(asyncio.ensure_future(asyncio.to_thread(process.communicate)))
        raise
    finally:
        if not filed:
            tools._ran(process, started)
        await tools._given_back(process)
    return captured(process, argv, output, errors)


def captured(
    process: subprocess.Popen[bytes], argv: list[str], output: bytes | None, errors: bytes | None
) -> bytes:
    """What `capture` hands back, or the failure its tool's exit says."""
    from sift.kernel import subprocess as tools

    if process in _OVER_MEMORY:
        raise tools.SubprocessError(_over_memory(argv))
    if process.returncode != 0:
        said = tools.said_tail(errors) or tools.unsaid(process.returncode)
        raise tools.ToolFailed(
            f"{argv[0]!r} failed with exit code {process.returncode}: {said}",
            returncode=process.returncode,
            said=said,
        )
    return output or b""
