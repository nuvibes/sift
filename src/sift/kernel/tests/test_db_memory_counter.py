# SPDX-License-Identifier: AGPL-3.0-or-later
"""A process runs SQLite without its memory counter, or says why it could not."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import subprocess
import sys
from types import SimpleNamespace

import pytest

from sift.kernel import db_memory_counter

_LOAD = "from sift.kernel import db_memory_counter as c; print(repr(c.LEFT_ALONE))"


def _in_a_fresh_interpreter(*lines: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-c", "\n".join(lines)]
    return subprocess.run(command, capture_output=True, text=True, check=True)


def test_every_test_run_loads_the_switch(pytestconfig: pytest.Config) -> None:
    assert pytestconfig.pluginmanager.hasplugin("sift.kernel.db_memory_counter")


@pytest.mark.skipif(sys.platform != "win32", reason="Sift's tests run on Windows")
def test_this_test_process_does_not_count() -> None:
    assert db_memory_counter.LEFT_ALONE == ""
    connection = sqlite3.connect(":memory:")
    try:
        assert db_memory_counter.loaded_library().sqlite3_memory_used() == 0
    finally:
        connection.close()


def test_a_fresh_interpreter_switches_it_off_or_says_why() -> None:
    ran = _in_a_fresh_interpreter(_LOAD)
    assert ran.stdout.strip() == "''" or sys.platform != "win32", ran.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="Sift's tests run on Windows")
def test_the_application_starts_without_it() -> None:
    ran = _in_a_fresh_interpreter(
        "import sys",
        "import sift.main",
        "print(repr(sys.modules['sift.kernel.db_memory_counter'].LEFT_ALONE))",
    )
    assert ran.stdout.strip().endswith("''"), ran.stdout


def test_an_open_connection_is_never_shut_down_under() -> None:
    ran = _in_a_fresh_interpreter(
        "import sqlite3",
        "held = sqlite3.connect(':memory:')",
        "held.execute('CREATE TABLE kept (id INTEGER)')",
        _LOAD,
        "held.execute('SELECT id FROM kept')",
    )
    assert "already holds memory" in ran.stdout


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
    assert "not the one Python runs on" in db_memory_counter.switch_off(other)
    assert "cannot be reached" in db_memory_counter.switch_off(SimpleNamespace())


def _a_library_holding(*held: int, says: int = 0) -> SimpleNamespace:
    """A stand-in answering `held` for the memory it holds, one figure an asking."""
    figures = iter(held)

    def used() -> int:
        return next(figures)

    def answered(*_: object) -> int:
        return says

    # A plain function carries the attributes `switch_off` sets on the library's own.
    return SimpleNamespace(
        sqlite3_memory_used=used,
        sqlite3_config=answered,
        sqlite3_shutdown=answered,
        sqlite3_initialize=answered,
    )


def test_memory_kept_after_the_last_connection_stops_it() -> None:
    assert "kept memory" in db_memory_counter.switch_off(_a_library_holding(0, 9, 9))


@pytest.mark.parametrize(("after", "says"), [(0, 21), (9, 0)])
def test_a_setting_not_taken_is_said(after: int, says: int) -> None:
    library = _a_library_holding(0, 9, 0, after, says=says)
    assert "did not take the setting" in db_memory_counter.switch_off(library)


def test_a_library_that_cannot_be_loaded_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> None:
        raise OSError("no such library")

    monkeypatch.setattr(db_memory_counter, "loaded_library", missing)
    assert "no such library" in db_memory_counter._switched_off()
