#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CANDIDATES = (
    ("Scripts", ".exe") if sys.platform == "win32" else ("bin", ""),
    ("bin", "") if sys.platform == "win32" else ("Scripts", ".exe"),
)


def resolve(name: str) -> Path:
    for folder, suffix in CANDIDATES:
        candidate = ROOT / ".venv" / folder / f"{name}{suffix}"
        if candidate.is_file():
            return candidate
    looked = ", ".join(str(ROOT / ".venv" / folder) for folder, _ in CANDIDATES)
    raise SystemExit(
        f"\n  {name} is not in this project's environment.\n"
        f"  Looked in: {looked}\n"
        f"  Create it first (uv sync), so the hook runs the same version everything else does.\n"
    )


PINNED_TOOLS = {"semgrep": ROOT / "scripts" / "tools" / "semgrep_pinned.py"}


def find_uv() -> str:
    home = Path.home() / ".local" / "bin"
    for candidate in (
        os.environ.get("UV"),
        shutil.which("uv"),
        home / "uv.exe",
        home / "uv",
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise SystemExit(
        "\n  uv is not on PATH or in ~/.local/bin, and the pinned tools run through it.\n"
    )


def one_copy(script: Path, home: Path | None = None) -> Path:
    held = {one.name: one.read_bytes() for one in (Path(f"{script}.lock"), script)}
    named = hashlib.sha256(b"\0".join(held.values())).hexdigest()[:16]
    folder = (home or Path.home() / ".cache" / "sift-tools") / named
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in held.items():
        if (folder / name).exists():
            continue
        handle, half = tempfile.mkstemp(dir=folder)
        with os.fdopen(handle, "wb") as out:
            out.write(content)
        try:
            os.replace(half, folder / name)
        except PermissionError:
            Path(half).unlink()
    return folder / script.name


def pinned_command(name: str, args: list[str]) -> list[str]:
    script = one_copy(PINNED_TOOLS[name])
    return [find_uv(), "run", "--quiet", "--locked", "--script", str(script), *args]


def main(argv: list[str]) -> int:
    if not argv:
        raise SystemExit("usage: venv_tool.py TOOL [ARGS...]")
    if argv[0] in PINNED_TOOLS:
        command = pinned_command(argv[0], argv[1:])
        return subprocess.run(command, cwd=os.getcwd(), check=False).returncode
    tool = resolve(argv[0])
    # quirk: Windows has no exec that replaces a process, so a parent cannot wait on one for its exit code
    return subprocess.run([str(tool), *argv[1:]], cwd=os.getcwd(), check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
