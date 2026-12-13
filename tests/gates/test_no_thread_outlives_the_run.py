# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test run that leaves a thread its exit would wait on fails, naming the thread.

The run's end looks for them (`sift.testing.fixtures.pytest_sessionfinish`); these plant each kind
and check it is named while it is held and not once its owner lets it go."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import aiosqlite  # nosemgrep: sift-no-database-driver-outside-kernel
import pytest

from sift.testing import fixtures
from sift.testing.threads_left import described, threads_holding_the_exit

pytestmark = pytest.mark.gate


def test_a_thread_left_waiting_is_named_until_it_ends() -> None:
    let_go = threading.Event()
    waiting = threading.Thread(target=let_go.wait, name="planted-wait")
    waiting.start()
    try:
        held = threads_holding_the_exit(let_go=0.0)
        assert waiting in held
        assert "planted-wait" in described(waiting)
        assert "wait" in described(waiting)
    finally:
        let_go.set()
        waiting.join()
    assert waiting not in threads_holding_the_exit(let_go=0.0)


def test_a_daemon_is_never_named() -> None:
    let_go = threading.Event()
    daemon = threading.Thread(target=let_go.wait, daemon=True)
    daemon.start()
    try:
        assert daemon not in threads_holding_the_exit(let_go=0.0)
    finally:
        let_go.set()
        daemon.join()


async def test_a_connection_left_open_is_named_until_it_closes(tmp_path: Path) -> None:
    sqlite3.connect(tmp_path / "planted.sqlite3").close()
    connection = await aiosqlite.connect(tmp_path / "planted.sqlite3")
    try:
        assert connection._thread in threads_holding_the_exit(let_go=0.0)
    finally:
        await connection.close()
    connection._thread.join()
    assert connection._thread not in threads_holding_the_exit(let_go=0.0)


def test_an_open_pools_idle_worker_is_not_named_and_a_let_go_pools_busy_one_is() -> None:
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="planted-pool")
    let_go = threading.Event()
    try:
        pool.submit(lambda: None).result()
        (worker,) = [one for one in threading.enumerate() if one.name.startswith("planted-pool")]
        assert worker not in threads_holding_the_exit(let_go=0.0)
        pool.submit(let_go.wait)
        pool.shutdown(wait=False)
        assert worker in threads_holding_the_exit(let_go=0.0)
    finally:
        let_go.set()
        pool.shutdown(wait=True)
    assert worker not in threads_holding_the_exit(let_go=0.0)


def test_the_runs_end_fails_it_and_names_the_thread_left(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        fixtures, "threads_holding_the_exit", lambda: threads_holding_the_exit(let_go=0.0)
    )
    session = SimpleNamespace(exitstatus=pytest.ExitCode.OK)
    let_go = threading.Event()
    waiting = threading.Thread(target=let_go.wait, name="planted-at-the-end")
    waiting.start()
    try:
        fixtures.pytest_sessionfinish(cast("pytest.Session", session))
    finally:
        let_go.set()
        waiting.join()
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    assert "planted-at-the-end" in capsys.readouterr().err


def test_a_thread_finishing_is_given_its_moment() -> None:
    finishing = threading.Thread(target=threading.Event().wait, args=(0.2,))
    finishing.start()
    assert finishing not in threads_holding_the_exit(let_go=5.0)
