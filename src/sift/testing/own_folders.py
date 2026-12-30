# SPDX-License-Identifier: AGPL-3.0-or-later
"""No test session opens the folders Sift uses when none is given: it gets folders of its own.

A test that starts the app without naming a data folder would otherwise open the installed
Sift's database, apply schema steps to it and run its tasks. A temporary folder made without
saying where goes into the session's own as well, and leaves with it.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database

_ROOTS: list[Path] = []

#: The temporary folder every run on this machine shares, for what one run says to another.
EVERY_RUNS = Path(tempfile.gettempdir())

_NAMED = "sift-tests-"

#: No run lasts this long, so a run's folder this old is one a cut run never removed.
_CUT_AFTER_SECONDS = 24 * 60 * 60


def default_folders() -> dict[str, Path]:
    """Every folder setting with a default, by its environment name."""
    prefix = str(Settings.model_config.get("env_prefix", ""))
    return {
        f"{prefix}{name}".upper(): field.default
        for name, field in Settings.model_fields.items()
        if isinstance(field.default, Path)
    }


def inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def refuse_default(path: Path) -> None:
    """Raise where `path` is in a folder Sift uses by default."""
    for name, folder in default_folders().items():
        if inside(Path(path), folder):
            raise RuntimeError(
                f"A test opened {path}, inside the folder Sift uses when {name} is not set. "
                "Give the test a temporary folder."
            )


def let_go_of_cut_runs(folder: Path, now: float) -> None:
    """Remove the folders of runs that were ended before they could remove their own."""
    for left in folder.glob(f"{_NAMED}*"):
        with contextlib.suppress(OSError):  # another run may be removing the same one
            if now - left.stat().st_mtime > _CUT_AFTER_SECONDS:
                shutil.rmtree(left, ignore_errors=True)


def pytest_configure(config: pytest.Config) -> None:
    if not hasattr(config, "workerinput"):
        let_go_of_cut_runs(EVERY_RUNS, time.time())
    root = Path(tempfile.mkdtemp(prefix=_NAMED))
    _ROOTS.append(root)
    # pytest's own folder stays where it was: it keeps the last few runs to be looked at.
    os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", str(EVERY_RUNS))
    tempfile.tempdir = str(root / "temp")
    (root / "temp").mkdir()
    for name in default_folders():
        os.environ[name] = str(root / name.lower())
    opened = Database.__init__

    def guarded(self: Database, path: Path, *args: Any, **kwargs: Any) -> None:
        refuse_default(path)
        opened(self, path, *args, **kwargs)

    Database.__init__ = guarded  # type: ignore[method-assign]


def pytest_unconfigure(config: pytest.Config) -> None:
    tempfile.tempdir = None
    while _ROOTS:
        shutil.rmtree(_ROOTS.pop(), ignore_errors=True)
