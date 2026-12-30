# SPDX-License-Identifier: AGPL-3.0-or-later
# /// script
# requires-python = ">=3.13"
# dependencies = ["semgrep==1.190.0"]
# ///
"""Semgrep at the one version this repository scans with, in an environment of its own.

    python scripts/venv_tool.py semgrep scan --config semgrep/ --error

The version above is the only place it is named. Semgrep is a development tool, so its own
dependencies stay out of `uv.lock`: that lockfile is what Sift ships and what the audit reads, and
a scanner's pins (an old PyJWT among them) are not part of either. `uv run --locked --script` installs
this file's environment from `semgrep_pinned.py.lock` beside it, hash-checked like the project's
own, and reuses it from uv's cache afterwards, so a commit hook works without the network.

Below 1.179: that release ships no Windows core binary, and the commit hook runs on Windows.
After changing the version, run `uv lock --script scripts/tools/semgrep_pinned.py`.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

#: What `semgrep --test` prints above each rule file it could not run, and then exits 0.
UNRUN = "config files produced errors"


def verdict(code: int, said: str) -> int:
    """The exit code of a rule self-test: a rule file that never ran is a failure."""
    return code or int(UNRUN in said)


def main(argv: list[str]) -> int:
    # The console script beside this environment's interpreter: `Scripts/` with an `.exe` on
    # Windows, `bin/` elsewhere, which is where `sys.executable` already sits.
    command = Path(sys.executable).with_name(
        "semgrep.exe" if sys.platform == "win32" else "semgrep"
    )
    with tempfile.TemporaryDirectory(prefix="sift-semgrep-") as own:
        # Every run rewrites its settings file, so two sharing the one in the home folder collide.
        settings = {**os.environ, "SEMGREP_SETTINGS_FILE": str(Path(own) / "settings.yml")}
        if "--test" not in argv:
            return subprocess.run([str(command), *argv], env=settings, check=False).returncode
        tested = subprocess.run(
            [str(command), *argv],
            env=settings,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    sys.stdout.buffer.write(tested.stdout)
    sys.stdout.flush()
    return verdict(tested.returncode, tested.stdout.decode("utf-8", "replace"))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
