# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stopping cleanly when whoever started Sift lets go of its stdin.

On Windows, Node turns every kill into TerminateProcess, so the desktop shell signals a stop by
closing the pipe instead, and the backend closes its database and folds the write-ahead log.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from contextlib import suppress

import pytest

from sift.kernel.config import Settings
from sift.main import stop_when_the_parent_lets_go
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.integration


class _Server:
    """Only the flag uvicorn actually reads. `should_exit` is what Ctrl-C sets."""

    def __init__(self) -> None:
        self.should_exit = False


class _Stdin:
    """A real operating-system pipe, which the watch reads by descriptor: only a real pipe can be
    open and empty, which is what "the parent still holds it" looks like."""

    def __init__(self, read_end: int) -> None:
        self._read_end = read_end

    def fileno(self) -> int:
        return self._read_end


def _wait_for_exit(server: _Server, seconds: float = EVENTUALLY_SECONDS) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if server.should_exit:
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def pipe() -> Iterator[tuple[int, int]]:
    read_end, write_end = os.pipe()
    try:
        yield read_end, write_end
    finally:
        for descriptor in (read_end, write_end):
            with suppress(OSError):
                os.close(descriptor)


def test_letting_go_of_stdin_asks_the_server_to_stop(
    monkeypatch: pytest.MonkeyPatch, pipe: tuple[int, int]
) -> None:
    read_end, write_end = pipe
    server = _Server()
    monkeypatch.setattr("sift.main.sys.stdin", _Stdin(read_end))

    stop_when_the_parent_lets_go(server)
    os.close(write_end)

    assert _wait_for_exit(server), "end of file on stdin did not ask the server to stop"


def test_a_pipe_THAT_IS_STILL_HELD_does_not_stop_anything(
    monkeypatch: pytest.MonkeyPatch, pipe: tuple[int, int]
) -> None:
    """While the parent holds the pipe nothing stops, bytes or no bytes: only its end lets go."""
    read_end, write_end = pipe
    monkeypatch.setattr("sift.main.sys.stdin", _Stdin(read_end))
    server = _Server()

    stop_when_the_parent_lets_go(server)
    os.write(write_end, b"still here")
    time.sleep(0.3)

    assert server.should_exit is False

    os.close(write_end)
    assert _wait_for_exit(server)


def test_a_descriptor_that_is_not_there_reads_as_the_parent_being_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A descriptor already closed reads as the parent gone. Closed before the watch starts, since
    closing it under a blocked `os.read` does not wake the thread on Windows."""
    read_end, write_end = os.pipe()
    os.close(read_end)
    os.close(write_end)
    monkeypatch.setattr("sift.main.sys.stdin", _Stdin(read_end))
    server = _Server()

    stop_when_the_parent_lets_go(server)

    assert _wait_for_exit(server)


def test_a_process_with_no_stdin_at_all_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """`sys.stdin` is None under pythonw and in some service hosts. Nothing to watch, and asking
    a None for its descriptor would be an exception at start-up rather than a missing convenience."""
    monkeypatch.setattr("sift.main.sys.stdin", None)
    server = _Server()

    stop_when_the_parent_lets_go(server)
    time.sleep(0.1)

    assert server.should_exit is False


def test_the_watch_does_not_make_the_interpreter_ABORT_ON_ITS_WAY_OUT() -> None:
    """The watch does not make the interpreter abort at shutdown, which a buffered stdin reader does
    ("could not acquire lock for <_io.BufferedReader name='<stdin>'>"). Only a child process can
    show it."""
    program = textwrap.dedent(
        """
        import sys, threading, time
        from sift.main import stop_when_the_parent_lets_go

        class Server:
            should_exit = False

        stop_when_the_parent_lets_go(Server())
        # Let the watch reach its blocking read before the interpreter starts to finalize.
        time.sleep(0.4)
        """
    )
    finished = subprocess.run(
        [sys.executable, "-c", program],
        stdin=subprocess.PIPE,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert "Fatal Python error" not in finished.stderr, finished.stderr
    assert finished.returncode == 0, f"exited {finished.returncode}: {finished.stderr}"


@pytest.fixture(autouse=True)
def _no_stop_left_asked() -> Iterator[None]:
    """The watch says a stop was asked process-wide; no later test may inherit it."""
    from sift.wiring.lifespan import STOP_ASKED

    yield
    STOP_ASKED.clear()


def test_a_thread_still_at_work_after_the_server_stopped_does_not_hold_the_exit() -> None:
    """The library is closed by then: a thread blocked in a slow read would otherwise hold the
    process until the shell kills it. The exit keeps its code and names what it did not wait for."""
    program = textwrap.dedent(
        """
        import threading, time
        from sift.kernel.log import configure_logging
        from sift.main import exit_within

        configure_logging(on_a_thread=True)
        threading.Thread(target=time.sleep, args=(600,), name="slow-read").start()
        exit_within(0.2, 86)
        raise SystemExit(86)
        """
    )
    finished = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, timeout=60, check=False
    )

    assert finished.returncode == 86, finished.stderr
    assert "boot.exit_cut_short" in finished.stdout and "slow-read" in finished.stdout


def test_an_exit_with_nothing_left_running_is_the_ordinary_one() -> None:
    program = textwrap.dedent(
        """
        from sift.kernel.log import configure_logging
        from sift.main import exit_within

        configure_logging(on_a_thread=True)
        exit_within(30, 0)
        """
    )
    finished = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, timeout=60, check=False
    )

    assert finished.returncode == 0, finished.stderr
    assert "boot.exit_cut_short" not in finished.stdout


def test_the_server_loop_ends_without_joining_threads_still_at_work() -> None:
    """The standard runner joins the loop's thread pool for up to five minutes at its close."""
    import asyncio
    import threading

    from sift.main import serve_to_the_end

    release = threading.Event()

    class _Server:
        config = type("Config", (), {"get_loop_factory": staticmethod(lambda: None)})()

        async def serve(self) -> None:
            loop = asyncio.get_running_loop()
            loop.run_in_executor(None, release.wait, 30)
            await asyncio.sleep(0)

    try:
        serve_to_the_end(_Server())
        assert not release.is_set()
        assert any(
            one.is_alive() for one in threading.enumerate() if one.name.startswith("asyncio")
        )
    finally:
        release.set()


def test_the_setting_is_off_unless_somebody_asks() -> None:
    """The watch is off unless asked for: a container started without `-i` has stdin at end of
    file."""
    assert Settings().stop_on_stdin_eof is False
