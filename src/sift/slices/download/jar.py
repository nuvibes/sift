# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.subprocess_confine import only_this_account

log = get_logger(__name__)

FILENAME = "cookies.txt"

JOB_WORKSPACES = "jobs"


def write(workspace: Path, cookies: str) -> Path:
    path = workspace / FILENAME
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        os.chmod(path, 0o600)
        if os.name == "nt" and not only_this_account(path):
            log.warning("download.cookies.rights_not_set", job=workspace.name)
        handle.write(cookies)
    return path


def forget(workspace: Path) -> bool:
    try:
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        (workspace / FILENAME).unlink()
    except FileNotFoundError:
        return False
    return True


def forget_left(workspaces: Path) -> int:
    try:
        kept = [entry for entry in os.scandir(workspaces) if entry.is_dir(follow_symlinks=False)]
    except FileNotFoundError:
        return 0
    removed = sum(forget(Path(entry.path)) for entry in kept)
    if removed:
        log.warning("download.cookies.left_over_removed", files=removed)
    return removed


__all__ = ["FILENAME", "JOB_WORKSPACES", "forget", "forget_left", "write"]
