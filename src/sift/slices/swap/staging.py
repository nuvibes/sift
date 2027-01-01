# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

from sift.kernel.log import get_logger

log = get_logger(__name__)


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:  # pragma: no cover
        return path


def sweep_named(staging: Path, named: set[str]) -> int:
    return sweep(staging, {_resolved(Path(one)) for one in named})


def sweep(staging: Path, kept: set[Path]) -> int:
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
