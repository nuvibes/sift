#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files a commit hook reads: the ones named on its command line, or the whole tree.

Only for a check whose verdict on a file depends on that file alone. A check's OWN files (its
script, its record, its rules) can change its verdict on every other file, so naming one of them
reads the whole tree, and so does one that is missing: a commit never names what it deletes.
"""

from __future__ import annotations

import os
from pathlib import Path

#: Own files of every check that is handed names: what hands them over, and what reads them.
SHARED = (".pre-commit-config.yaml", "scripts/named_files.py")


def named(args: list[str], own: tuple[str, ...], root: Path) -> frozenset[str] | None:
    """The files named in `args`, from `root` with forward slashes, or None for the whole tree.

    An entry of `own` that ends in a slash is everything under that folder."""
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
