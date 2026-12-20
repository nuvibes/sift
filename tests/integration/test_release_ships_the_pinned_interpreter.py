# SPDX-License-Identifier: AGPL-3.0-or-later
"""One interpreter build, pinned in `.python-build`: the suite runs on it and the installer ships
it, so the SQLite the tests ran on is the SQLite a user gets."""

from __future__ import annotations

import importlib.util
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.integration

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load() -> ModuleType:
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "release_runtime", _SCRIPTS / "release_runtime.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


runtime = _load()


def test_the_suite_runs_on_the_pinned_build() -> None:
    marker = Path(sys.base_prefix) / "BUILD"
    if not marker.is_file():
        pytest.skip("not an interpreter uv installed, so it names no build")
    assert marker.read_text(encoding="utf-8").strip() == runtime.PYTHON_BUILD, (
        "this interpreter is not the build .python-build pins: set UV_PYTHON_CPYTHON_BUILD to it"
    )


@pytest.mark.parametrize("found", [None, "20000101"])
def test_an_interpreter_of_another_build_or_none_is_refused(
    tmp_path: Path, found: str | None
) -> None:
    if found is not None:
        (tmp_path / "BUILD").write_text(found + "\n", encoding="utf-8")
    with pytest.raises(runtime.ReleaseFailed, match="pins"):
        runtime.prove_the_interpreter_is_the_pinned_build(tmp_path)


def test_the_pinned_build_is_taken(tmp_path: Path) -> None:
    (tmp_path / "BUILD").write_text(runtime.PYTHON_BUILD + "\n", encoding="utf-8")
    runtime.prove_the_interpreter_is_the_pinned_build(tmp_path)


def test_the_runtime_states_its_sqlite_and_refuses_one_the_suite_did_not_run_on() -> None:
    here = Path(sys.executable)
    assert runtime.prove_the_runtime_ships_the_tested_sqlite(here) == sqlite3.sqlite_version
    with pytest.raises(runtime.ReleaseFailed, match=r"suite here ran on 0\.0\.0"):
        runtime.prove_the_runtime_ships_the_tested_sqlite(here, tested="0.0.0")


@pytest.mark.parametrize("written", ["", "3.13.18", "2026-12-01", "20261201 20261202"])
def test_a_pin_that_is_not_one_build_date_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, written: str
) -> None:
    common = sys.modules["release_common"]
    (tmp_path / ".python-build").write_text(written + "\n", encoding="utf-8")
    monkeypatch.setattr(common, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match="one build date"):
        common._declared_build()
