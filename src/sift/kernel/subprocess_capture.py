# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel.background_group import Patience
from sift.kernel.media_buffers import read_into
from sift.kernel.media_frames import Pixels
from sift.kernel.subprocess_jobs import _OVER_MEMORY, _over_memory

if TYPE_CHECKING:
    from sift.kernel.subprocess import Priority


def _more(patience: Patience, process: subprocess.Popen[bytes], time_limit: float) -> float:
    more = patience.longer()
    if more is None:
        raise subprocess.TimeoutExpired(process.args, time_limit)
    return more


def _read_into(
    process: subprocess.Popen[bytes], wanted: int, time_limit: float
) -> tuple[Pixels, bytes]:
    from sift.kernel import subprocess as tools

    patience = tools.patience_with(process, time_limit)
    given = time_limit
    while not wanted:
        try:
            return process.communicate(timeout=given)
        except subprocess.TimeoutExpired:
            given = _more(patience, process, time_limit)
    output, words = process.stdout, process.stderr
    if output is None or words is None:  # pragma: no cover
        raise ValueError("a captured tool is started with its pipes")
    read: list[Pixels] = []
    said: list[bytes] = []

    def take() -> None:
        pixels, came = read_into(output, wanted)
        past = output.read() if came == wanted else b""
        read.append(b"".join((pixels, past)) if past else pixels)

    readers = [
        threading.Thread(target=work, name="sift-tool-pipes", daemon=True)
        for work in (take, lambda: said.append(words.read()))
    ]
    for one in readers:
        one.start()
    while True:
        ends = time.monotonic() + given
        for one in readers:
            one.join(max(0.0, ends - time.monotonic()))
        if not any(one.is_alive() for one in readers):
            break
        given = _more(patience, process, time_limit)
    process.wait(max(1.0, ends - time.monotonic()))
    output.close()
    words.close()
    return read[0] if read else b"", said[0] if said else b""


async def capture_once(
    argv: list[str],
    *,
    time_limit: float,
    priority: Priority,
    confined: bool | None = None,
    writes: Sequence[Path] = (),
    wanted: int = 0,
) -> Pixels:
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

    def talk(process: subprocess.Popen[bytes]) -> tuple[Pixels, bytes]:
        try:
            return _read_into(process, wanted, time_limit)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            raise tools.TookTooLong(f"{argv[0]!r} took too long and was stopped") from exc

    process = await tools.started_or_ended(launch)
    talking = asyncio.ensure_future(asyncio.to_thread(talk, process))
    filed = False
    try:
        output, errors = await asyncio.shield(talking)
    except asyncio.CancelledError:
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
    process: subprocess.Popen[bytes], argv: list[str], output: Pixels | None, errors: bytes | None
) -> Pixels:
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
