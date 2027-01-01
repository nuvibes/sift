# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.content import ContentStore
from sift.kernel.jobs import MAX_PAGE_SIZE, Job, JobQueue, JobState
from sift.slices.importing.jobs import ARRIVED, IDENTIFY_FILE
from sift.slices.importing.products import Product, ProductRegistry, Wanted, lacking_on_page


@dataclass(frozen=True, slots=True)
class ParkedFiles:
    products: ProductRegistry
    policy: Wanted
    content: ContentStore

    async def can_make_more(self, queue: JobQueue) -> bool:
        ready = [
            one
            for one in self.products
            if one.cannot_run is not None and await one.cannot_run() is None
        ]
        offset = 0
        while ready:
            page = await queue.list(
                state=JobState.BLOCKED,
                job_type=IDENTIFY_FILE,
                limit=MAX_PAGE_SIZE,
                offset=offset,
                counted=False,
            )
            if await self._lack_any(page.jobs, ready):
                return True
            if len(page.jobs) < MAX_PAGE_SIZE:
                break
            offset += MAX_PAGE_SIZE
        return False

    async def _lack_any(self, jobs: Sequence[Job], ready: Sequence[Product]) -> bool:
        files = {str(job.payload["asset_id"]): job.payload for job in jobs}
        if not files:
            return False
        lacking = await lacking_on_page(
            self.products, [one.key for one in ready], list(files), self.content
        )
        landed: dict[str, list[str]] = {}
        for asset_id, keys in lacking.by_file.items():
            if files[asset_id].get(ARRIVED):
                for key in keys:
                    landed.setdefault(key, []).append(asset_id)
            elif set(keys) & {*(files[asset_id].get("products") or ())}:
                return True
        for one in ready:
            some = landed.get(one.key)
            if some and (
                one.governed_by is None or await self.policy.allowed_among(one.governed_by, some)
            ):
                return True
        return False
