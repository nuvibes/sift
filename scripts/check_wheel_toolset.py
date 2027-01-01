#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from importlib import metadata
from pathlib import Path

from release_common import MANIFEST, ROOT
from release_cpp import linked_newer_than

EXPORT = (
    "uv",
    "export",
    "--frozen",
    "--no-emit-project",
    "--no-hashes",
    "--format",
    "requirements-txt",
)


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def runtime_names(exported: str) -> set[str]:
    names = set()
    for line in exported.splitlines():
        found = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", line.strip())
        if found:
            names.add(_normal(found.group(1)))
    return names


def _export() -> str:
    return subprocess.run(
        EXPORT, cwd=ROOT, capture_output=True, encoding="utf-8", check=True
    ).stdout


def runtime_files(
    names: set[str], installed: Iterable[metadata.Distribution] | None = None
) -> list[Path]:
    files: list[Path] = []
    for dist in metadata.distributions() if installed is None else installed:
        if _normal(dist.metadata["Name"] or "") in names:
            files += [Path(str(dist.locate_file(one))) for one in dist.files or []]
    return files


def main(
    export: Callable[[], str] = _export,
    installed: Iterable[metadata.Distribution] | None = None,
    manifest: Path = MANIFEST,
) -> int:
    pinned = str(json.loads(manifest.read_text(encoding="utf-8"))["cpp_runtime"]["version"])
    try:
        names = runtime_names(export())
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"the lock's run-time set could not be read: {error}")
        return 2
    if not names:
        print("the lock's run-time set is empty, so there is nothing to read")
        return 2
    found = linked_newer_than(runtime_files(names, installed), pinned)
    if found is not None:
        (major, minor), library = found
        print(
            f"{library} was linked with toolset {major}.{minor}, newer than the pinned C++ "
            f"runtime {pinned}: move the pin first, or hold the package back"
        )
        return 1
    print(f"every run-time package fits the pinned C++ runtime {pinned} ({len(names)} read)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
