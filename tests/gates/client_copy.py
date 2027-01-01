# SPDX-License-Identifier: AGPL-3.0-or-later
"""A copy of the browser client for the tests that plant a fault and ask a gate about it. Never the
tree itself: another gate may be reading it, and a run that is stopped would leave the fault there."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sift.testing.tools import junction

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
#: What the gates read beside the client: the word lists, and the desktop app's own sentences.
_BESIDE = ("tests/gates/data", "desktop/src", "desktop/installer")
_LEFT_OUT = shutil.ignore_patterns("node_modules", ".svelte-kit", "e2e", "*.jpg")


@dataclass(frozen=True)
class ClientCopy:
    """A gate run from here reads this copy: each finds the client from where its own file lies."""

    at: Path

    def run(self, gate: str) -> subprocess.CompletedProcess[str]:
        script = self.at / "scripts" / gate
        assert script.is_file(), f"{gate} is not where this test expects it"
        answer = subprocess.run(
            ["node", str(script)],
            cwd=self.at,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=600,
            check=False,
        )
        # A gate that broke leaves with 1 as well, and has said nothing about the plant.
        assert "\nNode.js v" not in answer.stderr, answer.stderr
        return answer

    @contextmanager
    def planted(self, where: Path, body: str) -> Iterator[None]:
        """`body` at `where`, a path from the client's folder, for the block."""
        plant = self.at / where
        before = plant.read_bytes() if plant.exists() else None
        plant.parent.mkdir(parents=True, exist_ok=True)
        plant.write_text(body, encoding="utf-8")
        try:
            yield
        finally:
            if before is None:
                plant.unlink()
            else:
                plant.write_bytes(before)


@contextmanager
def copied(into: Path, *, sources: bool = True) -> Iterator[ClientCopy]:
    """The client in `into`, its packages a link to the real ones; without `sources`, the folders and
    settings alone."""
    at = into / "frontend"
    if sources:
        shutil.copytree(FRONTEND, at, ignore=_LEFT_OUT)
    else:
        shutil.copytree(FRONTEND, at, ignore=lambda *of: {*_LEFT_OUT(*of), "src"} & set(of[1]))
        (at / "src").mkdir()
        for name in ("app.html", "app.d.ts"):
            shutil.copy(FRONTEND / "src" / name, at / "src" / name)
    for folder in _BESIDE:
        shutil.copytree(FRONTEND.parent / folder, into / folder)
    shutil.copy(FRONTEND.parent / "desktop/package.json", into / "desktop/package.json")
    packages = at / "node_modules"
    if sys.platform == "win32":
        junction(packages, FRONTEND / "node_modules")
    else:
        packages.symlink_to(FRONTEND / "node_modules", target_is_directory=True)
    try:
        yield ClientCopy(at)
    finally:
        # The link and not what it points at, before anything removes the folder.
        packages.rmdir() if sys.platform == "win32" else packages.unlink()
