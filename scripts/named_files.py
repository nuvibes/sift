#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path

SHARED = (".pre-commit-config.yaml", "scripts/named_files.py")


def named(args: list[str], own: tuple[str, ...], root: Path) -> frozenset[str] | None:
    files = frozenset(
        Path(os.path.relpath(arg, root)).as_posix() for arg in args if not arg.startswith("--")
    )
    own = (*SHARED, *own)
    folders = tuple(one for one in own if one.endswith("/"))
    if (
        not files
        or not files.isdisjoint(own)
        or any(file.startswith(folders) for file in files)
        or not all((root / one).exists() for one in own)
    ):
        return None
    return files
