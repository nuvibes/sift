# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import IO, Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database

if sys.platform == "win32":
    import msvcrt

    def _lock(file: IO[bytes]) -> None:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)

else:  # pragma: no cover
    import fcntl

    def _lock(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


_ROOTS: list[Path] = []

_HELD: list[IO[bytes]] = []

EVERY_RUNS = Path(tempfile.gettempdir())

_NAMED = "sift-tests-"

_CUT_AFTER_SECONDS = 24 * 60 * 60


def default_folders() -> dict[str, Path]:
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
    for name, folder in default_folders().items():
        if inside(Path(path), folder):
            raise RuntimeError(
                f"A test opened {path}, inside the folder Sift uses when {name} is not set. "
                "Give the test a temporary folder."
            )


def let_go_of_cut_runs(folder: Path, now: float) -> None:
    for left in folder.glob(f"{_NAMED}*"):
        with contextlib.suppress(OSError):
            if now - left.stat().st_mtime > _CUT_AFTER_SECONDS:
                shutil.rmtree(left, ignore_errors=True)


def hold(folder: Path) -> IO[bytes]:
    # quirk: pytest empties the folder it is given as it starts, even under another run
    folder.parent.mkdir(parents=True, exist_ok=True)
    beside = folder.with_name(f"{folder.name}.in-use").open("ab")
    try:
        _lock(beside)
    except OSError:
        beside.close()
        raise pytest.UsageError(
            f"Another test run is using {folder}. Give this one a --basetemp of its own."
        ) from None
    return beside


def pytest_configure(config: pytest.Config) -> None:
    if not hasattr(config, "workerinput"):
        let_go_of_cut_runs(EVERY_RUNS, time.time())
        given = config.getoption("basetemp", None)
        if given:
            _HELD.append(hold(Path(given).absolute()))
    root = Path(tempfile.mkdtemp(prefix=_NAMED))
    _ROOTS.append(root)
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
    while _HELD:
        held = _HELD.pop()
        held.close()
        with contextlib.suppress(OSError):
            Path(held.name).unlink()
    while _ROOTS:
        shutil.rmtree(_ROOTS.pop(), ignore_errors=True)
