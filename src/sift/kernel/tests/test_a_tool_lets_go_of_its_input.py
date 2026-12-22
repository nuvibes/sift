# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tool stopped any way at all lets go of the file it was reading at once.

On Windows a file another process has open cannot be renamed (ffmpeg opens its input without
letting others delete it), so a rename straight after the stop says whether anything still holds
it."""

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess as std
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import subprocess
from sift.kernel.config import vendored_tool
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS

pytestmark = pytest.mark.integration

FFMPEG = vendored_tool("ffmpeg")
_SAMPLE = Path(__file__).parent / "fixtures" / "ingress" / "accepted.mp4"

on_windows_with_ffmpeg = pytest.mark.skipif(
    sys.platform != "win32" or not Path(FFMPEG).is_absolute(),
    reason="a held file refuses a rename on Windows; needs the shipped ffmpeg",
)


def _reading_for_ever(source: Path) -> list[str]:
    """ffmpeg reading `source` at its own pace, over and over, for far longer than a test."""
    return [
        FFMPEG,
        "-hide_banner",
        "-nostdin",
        "-re",
        "-stream_loop",
        "100",
        "-i",
        str(source),
        "-f",
        "null",
        "-",
    ]


def _renames(source: Path) -> bool:
    try:
        os.rename(source, source.with_suffix(".moved"))
    except PermissionError:
        return False
    os.rename(source.with_suffix(".moved"), source)
    return True


def _held_within(source: Path, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _renames(source):
            return True
        time.sleep(0.1)
    return False


@pytest.fixture
def source(tmp_path: Path) -> Path:
    copy = tmp_path / "clip.mp4"
    copy.write_bytes(_SAMPLE.read_bytes())
    return copy


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[weakref.ref[std.Popen[bytes]]]]:
    """Every tool started, held weakly so nothing here keeps one alive, and ended here by its own
    handle where the test left one."""
    seen: list[weakref.ref[std.Popen[bytes]]] = []
    real = subprocess._start

    def recording(*args: Any) -> std.Popen[bytes]:
        process = real(*args)
        seen.append(weakref.ref(process))
        return process

    monkeypatch.setattr(subprocess, "_start", recording)
    yield seen
    for one in seen:
        process = one()
        if process is not None:
            with contextlib.suppress(OSError):
                process.kill()
            process.wait(timeout=30)


@on_windows_with_ffmpeg
async def test_a_cancelled_decode_lets_go_of_its_input(
    source: Path, started: list[weakref.ref[std.Popen[bytes]]]
) -> None:
    running = asyncio.create_task(
        subprocess.run(_reading_for_ever(source), time_limit=60, capture_stdout=False)
    )
    assert await asyncio.to_thread(_held_within, source, 10), "the tool never opened the file"

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert _renames(source)


@on_windows_with_ffmpeg
async def test_a_decode_past_its_limit_lets_go_of_its_input(
    source: Path, started: list[weakref.ref[std.Popen[bytes]]]
) -> None:
    with pytest.raises(subprocess.TookTooLong):
        await subprocess.run(_reading_for_ever(source), time_limit=2.0, capture_stdout=False)

    assert _renames(source)


@on_windows_with_ffmpeg
async def test_a_tool_that_fails_to_settle_after_starting_is_ended(
    source: Path, started: list[weakref.ref[std.Popen[bytes]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    kept: list[std.Popen[bytes]] = []

    def refusing(process: std.Popen[bytes], *_: Any) -> None:
        kept.append(process)
        raise RuntimeError("refused")

    monkeypatch.setattr(subprocess, "step_aside", refusing)

    try:
        with pytest.raises(RuntimeError):
            await subprocess.run(
                _reading_for_ever(source),
                time_limit=60,
                capture_stdout=False,
                priority=subprocess.Priority.BACKGROUND,
            )

        assert kept, "the tool was started before it was refused"
        assert not await asyncio.to_thread(_held_within, source, 3), "nobody waits for the tool"
        assert kept[0].poll() is not None, "ended, not left waiting to start"
    finally:
        for process in kept:
            with contextlib.suppress(OSError):
                process.kill()
            process.wait(timeout=30)


@on_windows_with_ffmpeg
async def test_a_decode_cancelled_while_it_starts_lets_go_of_its_input(
    source: Path, started: list[weakref.ref[std.Popen[bytes]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ended by the cancel itself, not by the collector: here something else still holds the
    tool's object, as a reference cycle or a kept traceback would."""
    reached, let_go = threading.Event(), threading.Event()
    real = subprocess.step_aside
    kept: list[std.Popen[bytes]] = []

    def held(process: std.Popen[bytes], *args: Any) -> None:
        kept.append(process)
        reached.set()
        let_go.wait(HELD_SECONDS)
        real(process, *args)

    monkeypatch.setattr(subprocess, "step_aside", held)
    running = asyncio.create_task(
        subprocess.run(
            _reading_for_ever(source),
            time_limit=60,
            capture_stdout=False,
            priority=subprocess.Priority.BACKGROUND,
        )
    )
    assert await asyncio.to_thread(reached.wait, EVENTUALLY_SECONDS)
    running.cancel()
    await asyncio.sleep(0.1)
    let_go.set()
    with pytest.raises(asyncio.CancelledError):
        await running

    try:
        assert not await asyncio.to_thread(_held_within, source, 3), "nobody waits for the tool"
    finally:
        for process in kept:
            with contextlib.suppress(OSError):
                process.kill()
            process.wait(timeout=30)


@on_windows_with_ffmpeg
async def test_a_streamed_tool_that_fails_to_settle_after_starting_is_ended(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refusing(*_: Any) -> None:
        raise RuntimeError("refused")

    seen: list[std.Popen[bytes]] = []
    real = subprocess._popen_of

    def recording(process: asyncio.subprocess.Process) -> std.Popen[bytes] | None:
        found = real(process)
        if found is not None:
            seen.append(found)
        return found

    monkeypatch.setattr(subprocess, "step_aside", refusing)
    monkeypatch.setattr(subprocess, "_popen_of", recording)
    try:
        with pytest.raises(RuntimeError):
            async for _ in subprocess.stream(
                _reading_for_ever(source),
                frame_bytes=1024,
                time_limit=60,
                priority=subprocess.Priority.BACKGROUND,
            ):
                pass

        assert seen, "the tool was started before it was refused"
        assert not await asyncio.to_thread(_held_within, source, 3), "nobody waits for the tool"
        assert seen[0].poll() is not None
    finally:
        for process in seen:
            with contextlib.suppress(OSError):
                process.kill()
            process.wait(timeout=30)
