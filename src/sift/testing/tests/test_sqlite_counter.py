# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test process runs SQLite without its memory counter, or says why it could not."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import subprocess
import sys
from types import SimpleNamespace

import pytest

from sift.testing import sqlite_counter

_LOAD = "from sift.testing import sqlite_counter; print(repr(sqlite_counter.LEFT_ALONE))"


def _in_a_fresh_interpreter(*lines: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-c", "\n".join(lines)]
    return subprocess.run(command, capture_output=True, text=True, check=True)


def test_every_test_run_loads_the_switch(pytestconfig: pytest.Config) -> None:
    assert pytestconfig.pluginmanager.hasplugin("sift.testing.sqlite_counter")


@pytest.mark.skipif(sys.platform != "win32", reason="Sift's tests run on Windows")
def test_this_test_process_does_not_count() -> None:
    assert sqlite_counter.LEFT_ALONE == ""
    connection = sqlite3.connect(":memory:")
    try:
        assert sqlite_counter.loaded_library().sqlite3_memory_used() == 0
    finally:
        connection.close()


def test_a_fresh_interpreter_switches_it_off_or_says_why() -> None:
    ran = _in_a_fresh_interpreter(_LOAD)
    left_alone = ran.stdout.strip() != "''"
    assert left_alone == ("memory counter stays on" in ran.stderr)
    assert not (left_alone and sys.platform == "win32"), ran.stdout


def test_an_open_connection_is_never_shut_down_under() -> None:
    ran = _in_a_fresh_interpreter(
        "import sqlite3",
        "held = sqlite3.connect(':memory:')",
        "held.execute('CREATE TABLE kept (id INTEGER)')",
        _LOAD,
        "held.execute('SELECT id FROM kept')",
    )
    assert ran.stdout.strip() != "''"
    assert "memory counter stays on" in ran.stderr


def test_a_library_that_is_not_the_one_in_use_is_left_alone() -> None:
    def never(*_: object) -> int:
        raise AssertionError("another library was reconfigured")

    def nothing_in_use() -> int:
        return 0

    other = SimpleNamespace(
        sqlite3_memory_used=nothing_in_use,
        sqlite3_config=never,
        sqlite3_shutdown=never,
        sqlite3_initialize=never,
    )
    assert "not the one Python runs on" in sqlite_counter.switch_off(other)
    assert "cannot be reached" in sqlite_counter.switch_off(SimpleNamespace())
