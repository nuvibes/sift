# SPDX-License-Identifier: AGPL-3.0-or-later
"""The saved cookies as a file: closed to every other account, gone when the run ends, and gone
at the next start where a run was cut short."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift import main as sift_main
from sift.kernel.config import get_settings
from sift.slices.download import jar
from sift.slices.download.router import _workspaces

on_windows = pytest.mark.skipif(os.name != "nt", reason="an access list is Windows'")
off_windows = pytest.mark.skipif(os.name == "nt", reason="a mode says nothing on Windows")


def _may_open(path: Path) -> list[str]:
    """Each account the file's access list names, with what it grants, as `icacls` prints it."""
    listed = subprocess.run(
        [r"C:\Windows\System32\icacls.exe", str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout
    entries = listed.replace(str(path), "", 1).splitlines()
    return [entry.strip() for entry in entries if ":(" in entry]


@on_windows
def test_only_the_account_sift_runs_as_may_open_the_file(tmp_path: Path) -> None:
    """The attack: another account on the computer reads the file while a download runs."""
    beside = tmp_path / "beside.txt"
    beside.write_text("an ordinary file", encoding="utf-8")
    # The folder hands its rights down to an ordinary file, to more than one account.
    assert len(_may_open(beside)) > 1

    written = jar.write(tmp_path, "a saved sign-in")

    granted = _may_open(written)
    assert len(granted) == 1 and granted[0].endswith(":(F)")
    assert written.read_text(encoding="utf-8") == "a saved sign-in"


@off_windows
def test_the_files_mode_closes_it_to_other_accounts(tmp_path: Path) -> None:
    left = tmp_path / jar.FILENAME
    left.write_text("left by a run cut short", encoding="utf-8")
    left.chmod(0o644)

    written = jar.write(tmp_path, "a saved sign-in")

    assert stat.S_IMODE(written.stat().st_mode) == 0o600
    assert written.read_text(encoding="utf-8") == "a saved sign-in"


def test_a_volume_that_keeps_no_rights_still_gets_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jar, "only_this_account", lambda _path: False)
    assert jar.write(tmp_path, "a saved sign-in").read_text(encoding="utf-8") == "a saved sign-in"


def test_the_file_is_removed_and_a_missing_one_is_nothing(tmp_path: Path) -> None:
    written = jar.write(tmp_path, "a saved sign-in")

    assert jar.forget(tmp_path) is True
    assert not written.exists()
    assert jar.forget(tmp_path) is False


def test_a_start_removes_what_a_run_cut_short_left_and_nothing_else(tmp_path: Path) -> None:
    workspaces = tmp_path / jar.JOB_WORKSPACES
    for job in ("paused", "crashed", "clean"):
        (workspaces / job / "media").mkdir(parents=True)
        (workspaces / job / "media" / "part.mp4").write_bytes(b"kept")
    jar.write(workspaces / "paused", "a saved sign-in")
    jar.write(workspaces / "crashed", "a saved sign-in")
    (workspaces / "a-file").write_text("not a workspace", encoding="utf-8")

    assert jar.forget_left(workspaces) == 2

    assert not list(workspaces.rglob(jar.FILENAME))
    assert len(list(workspaces.rglob("part.mp4"))) == 3
    assert jar.forget_left(workspaces) == 0
    assert jar.forget_left(tmp_path / "never-made") == 0


@pytest.mark.integration
def test_the_start_sweeps_the_folder_the_jobs_really_work_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    try:
        with TestClient(sift_main.create_app()) as client:
            wired = _workspaces(client)
            assert wired is not None
            assert wired.root == get_settings().cache_dir / jar.JOB_WORKSPACES
    finally:
        get_settings.cache_clear()
