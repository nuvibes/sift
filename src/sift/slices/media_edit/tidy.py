# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from sift.kernel.log import get_logger
from sift.kernel.long_paths import listed, system_path
from sift.kernel.tidy import Leftovers, Resources, existing_job_ids, register_tidying
from sift.slices.media_edit.jobs import samples_directory

log = get_logger(__name__)


class StrandedSamples:
    name = "stranded-samples"
    costly = False
    title = "Leftover compression previews"
    noun = "sample"
    nouns = "samples"
    detail = "Delete the samples Sift created while you previewed how much to compress a file."
    lost = "This doesn't change your files."

    def __init__(self, resources: Resources) -> None:
        self._resources = resources
        self._directory = samples_directory(resources.settings)

    def _listed(self) -> dict[str, Path]:
        try:
            entries = listed(self._directory)
        except OSError:
            return {}
        found: dict[str, Path] = {}
        for path, entry in entries:
            if entry.is_file(follow_symlinks=False):
                found[Path(entry.name).stem] = path
        return found

    async def _stranded(self) -> list[Path]:
        listed = await asyncio.to_thread(self._listed)
        if not listed:
            return []
        alive = await existing_job_ids(self._resources, list(listed))
        return [path for job_id, path in listed.items() if job_id not in alive]

    async def survey(self) -> Leftovers:
        stranded = await self._stranded()
        sizes = await asyncio.to_thread(lambda: [_size(path) for path in stranded])
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=len(stranded),
            frees_bytes=sum(sizes),
        )

    async def run(self) -> int:
        stranded = await self._stranded()
        removed = await asyncio.to_thread(_remove_all, stranded)
        if removed:
            log.info("media_edit.samples_tidied", removed=removed)
        return removed


def _size(path: Path) -> int:
    try:
        return os.stat(system_path(path)).st_size
    except OSError:
        return 0


def _remove_all(paths: list[Path]) -> int:
    removed = 0
    for path in paths:
        try:
            os.unlink(system_path(path))  # nosemgrep: sift-no-file-removal-outside-delete-trash
            removed += 1
        except OSError:
            continue
    return removed


def register() -> None:
    register_tidying(StrandedSamples.name, StrandedSamples)
