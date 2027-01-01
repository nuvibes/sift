# SPDX-License-Identifier: AGPL-3.0-or-later
# /// script
# requires-python = ">=3.13"
# dependencies = ["semgrep==1.190.0"]
# ///

from __future__ import annotations

import functools
import importlib
import multiprocessing
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# quirk: Semgrep's test run prints a message for a rule file it could not run and then exits 0
UNRUN = "config files produced errors"

SETTINGS = "SEMGREP_SETTINGS_FILE"

SELF_TEST = "--self-test-here"


def verdict(code: int, said: str) -> int:
    return code or int(UNRUN in said)


def settings_of_its_own() -> None:
    # quirk: Semgrep replaces its settings file as it starts, and Windows opens no file while it is being replaced
    shared = Path(os.environ[SETTINGS])
    os.environ[SETTINGS] = str(shared.with_name(f"settings-{os.getpid()}.yml"))


def self_test(argv: list[str]) -> None:
    pool = functools.partial(multiprocessing.Pool, initializer=settings_of_its_own)
    setattr(multiprocessing, "Pool", pool)  # noqa: B010
    sys.argv = ["pysemgrep", *argv]
    importlib.import_module("semgrep.console_scripts.pysemgrep").main()


def main(argv: list[str]) -> int:
    command = Path(sys.executable).with_name(
        "semgrep.exe" if sys.platform == "win32" else "semgrep"
    )
    with tempfile.TemporaryDirectory(prefix="sift-semgrep-") as own:
        settings = {**os.environ, SETTINGS: str(Path(own) / "settings.yml")}
        if "--test" not in argv:
            return subprocess.run([str(command), *argv], env=settings, check=False).returncode
        tested = subprocess.run(
            [sys.executable, __file__, SELF_TEST, *argv],
            env=settings,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    sys.stdout.buffer.write(tested.stdout)
    sys.stdout.flush()
    return verdict(tested.returncode, tested.stdout.decode("utf-8", "replace"))


if __name__ == "__main__":
    if sys.argv[1:2] == [SELF_TEST]:
        self_test(sys.argv[2:])
    raise SystemExit(main(sys.argv[1:]))
