# SPDX-License-Identifier: AGPL-3.0-or-later
"""The staging folder swept at boot: what no manifest names goes.

Staging is this slice's own folder, never a library. A restart ends every session, so a file
there that no manifest names (a strip left mid-landing, chunks written after their manifest was
dropped, a copy stripped for sending) belongs to a session that cannot carry on.
"""

from __future__ import annotations

from pathlib import Path

from sift.kernel.log import get_logger

log = get_logger(__name__)


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:  # pragma: no cover (a path this system cannot read)
        return path


def sweep_named(staging: Path, named: set[str]) -> int:
    """`sweep`, keeping the files these paths name. Blocking: resolving a path reads the disk."""
    return sweep(staging, {_resolved(Path(one)) for one in named})


def sweep(staging: Path, kept: set[Path]) -> int:
    """Remove every file under `staging` not in `kept`, then the folders left empty. Blocking.

    Staging is this slice's own folder, never a library: nothing under it is anybody's file, and
    a link is removed as a link (the walk does not follow one), never what it points at."""
    if not staging.is_dir():
        return 0
    removed = 0
    for found in sorted(staging.rglob("*"), key=lambda one: len(one.parts), reverse=True):
        try:
            if found.is_symlink() or found.is_file():
                if _resolved(found) not in kept:
                    found.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash
                    removed += 1
            elif found.is_dir() and not any(found.iterdir()):
                found.rmdir()  # nosemgrep: sift-no-file-removal-outside-delete-trash
        except OSError:
            log.info("swap.staging_sweep_skipped")
    return removed
