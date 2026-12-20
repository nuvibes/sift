#!/usr/bin/env python
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Say whether every run-time package's binaries fit the C++ runtime the release carries.

A binary linked with a newer toolset than the runtime carried beside it can fail as it loads, and
the release build refuses one only at the end. Run when the lock changes, over the synced
environment: it reads the files of each package the release installs (the lock's run-time set, the
development tools left out) against the runtime version scripts/vendor_manifest.json pins.

    python scripts/check_wheel_toolset.py

Exit 0 when every binary fits, 1 when one is newer than the pin, 2 when the set cannot be read.
"""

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

#: The lock's run-time packages, as the release installs them.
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
    """The package names in a requirements export, normalised."""
    names = set()
    for line in exported.splitlines():
        found = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", line.strip())
        if found:
            names.add(_normal(found.group(1)))
    return names


def _export() -> str:
    return subprocess.run(EXPORT, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def runtime_files(
    names: set[str], installed: Iterable[metadata.Distribution] | None = None
) -> list[Path]:
    """Every installed file of the named distributions."""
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
