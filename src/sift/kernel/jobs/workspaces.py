# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.threads import waits_on_storage

log = get_logger(__name__)


class Workspaces:
    def __init__(self, root: Path) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        return self._root

    def of(self, job_id: str) -> Path:
        path = self._confine(job_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @waits_on_storage
    def size_of(self, job_id: str) -> int | None:
        try:
            path = self._confine(job_id)
        except ValueError:
            return None
        if not path.is_dir():
            return None
        total = 0
        for folder, _folders, names in os.walk(path, followlinks=False):
            for name in names:
                try:
                    total += os.lstat(os.path.join(folder, name)).st_size
                except OSError:
                    continue
        return total

    def sweep(self, job_id: str) -> None:
        path = self._confine(job_id)
        if not path.exists():
            return
        # nosemgrep: sift-no-file-removal-outside-delete-trash
        shutil.rmtree(path, ignore_errors=True)
        log.info("job.workspace.swept", job_id=job_id)

    async def sweep_left_over(
        self, unfinished: Callable[[list[str]], Awaitable[Iterable[str]]]
    ) -> None:
        try:
            named = await asyncio.to_thread(self.job_ids)
            if named:
                await asyncio.to_thread(self.sweep_all_but, await unfinished(named))
        except FileNotFoundError:
            return
        except Exception:
            log.exception("jobs.workspaces.sweep_failed")

    @waits_on_storage
    def job_ids(self) -> list[str]:
        return [entry.name for entry in self._root.iterdir() if entry.is_dir()]

    @waits_on_storage
    def sweep_all_but(self, keep: Iterable[str]) -> int:
        if not self._root.exists():
            return 0
        living = set(keep)
        gone = 0
        for entry in sorted(self._root.iterdir()):
            if entry.is_dir() and entry.name not in living:
                # nosemgrep: sift-no-file-removal-outside-delete-trash
                shutil.rmtree(entry, ignore_errors=True)
                gone += 1
        if gone:
            log.info("job.workspaces.swept", removed=gone)
        return gone

    def _confine(self, job_id: str) -> Path:
        path = self._root / job_id
        parent = os.path.abspath(self._root)
        here = os.path.abspath(path)
        if os.path.dirname(here) != parent or not job_id or job_id in (".", ".."):
            raise ValueError(f"{job_id!r} is not a job id a workspace can be named after")
        return path
