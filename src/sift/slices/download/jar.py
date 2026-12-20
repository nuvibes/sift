# SPDX-License-Identifier: AGPL-3.0-or-later
"""The saved cookies as the file a download tool reads, for as long as one run needs it.

Written into the job's own workspace so only the account Sift runs as may open it, removed
whichever way the run ends, and removed at the next start where a run was cut short."""

from __future__ import annotations

import os
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.subprocess_confine import only_this_account

log = get_logger(__name__)

FILENAME = "cookies.txt"

#: The folder under the cache that holds each job's workspace.
JOB_WORKSPACES = "jobs"


def write(workspace: Path, cookies: str) -> Path:
    """Write the cookies where the tool will read them, closed to other accounts before a byte
    of them is in the file. Blocking."""
    path = workspace / FILENAME
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        # The mode says it everywhere but Windows, and for a file a cut-short run left.
        os.chmod(path, 0o600)
        if os.name == "nt" and not only_this_account(path):
            log.warning("download.cookies.rights_not_set", job=workspace.name)
        handle.write(cookies)
    return path


def forget(workspace: Path) -> bool:
    """Remove the file from one workspace; whether there was one. Missing is the ordinary case."""
    try:
        # Sift's own file, which nobody put there and nothing indexes: not the deleter's.
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        (workspace / FILENAME).unlink()
    except FileNotFoundError:
        return False
    return True


def forget_left(workspaces: Path) -> int:
    """At start, remove the file from every job's workspace: a run that ended without its last
    step left one, and a kept workspace would keep it. Returns how many went."""
    try:
        kept = [entry for entry in os.scandir(workspaces) if entry.is_dir(follow_symlinks=False)]
    except FileNotFoundError:
        return 0
    removed = sum(forget(Path(entry.path)) for entry in kept)
    if removed:
        log.warning("download.cookies.left_over_removed", files=removed)
    return removed


__all__ = ["FILENAME", "JOB_WORKSPACES", "forget", "forget_left", "write"]
