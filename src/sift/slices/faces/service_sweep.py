# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from sift.kernel.access import AssetFilter, Viewer, Where
from sift.kernel.access.repository import MAX_PAGE_SIZE
from sift.kernel.content import Lack, VerdictProduct
from sift.kernel.sampling import face_frames
from sift.slices.faces.service_base import FaceServiceBase

_WORK_SAMPLE = MAX_PAGE_SIZE


class SweepMixin(FaceServiceBase):
    async def under_an_earlier_floor(
        self, *, after: str = "", limit: int = MAX_PAGE_SIZE
    ) -> list[str]:
        configured = await self.configuration()
        return await self._store.under_an_earlier_floor(
            configured.bar.min_pixels, after=after, limit=limit
        )

    async def floor_pass_owed(self) -> bool:
        return bool(await self.under_an_earlier_floor(limit=1))

    async def read_from_a_tile(
        self, *, after: str = "", limit: int = MAX_PAGE_SIZE
    ) -> tuple[list[str], str]:
        page = await self._content.heif_stills(after=after, limit=limit)
        if not page:
            return [], ""
        scanned = await self._store.scanned_at_of([asset_id for asset_id, _ in page])
        tiles = [
            asset_id
            for asset_id, copied_at in page
            if asset_id in scanned and (copied_at is None or scanned[asset_id] < copied_at * 1000)
        ]
        return tiles, page[-1][0]

    async def tile_pass_owed(self) -> bool:
        after = ""
        while True:
            tiles, after = await self.read_from_a_tile(after=after)
            if tiles:
                return True
            if not after:
                return False

    async def work_left(self, viewer: Viewer) -> tuple[int, int]:
        ids, waiting = await self._store.waiting_asset_ids(_WORK_SAMPLE)
        if waiting == 0 or not ids:
            return waiting, 0
        page = await self._repository.visible_assets(
            viewer,
            limit=len(ids),
            asset_filter=AssetFilter(where=Where("assets", tuple(sorted(set(ids))))),
        )
        durations = [item.asset.duration_ms or 0 for item in page.items]
        if not durations:
            return waiting, 0
        configured = await self.configuration()
        sampled = sum(len(face_frames(ms, density=configured.density)) for ms in durations)
        return waiting, round(sampled * waiting / len(durations))

    async def needs_scanning_page(
        self, viewer: Viewer, *, offset: int, limit: int, force: bool = False
    ) -> tuple[list[str], int, int]:
        if not await self.enabled():
            return [], 0, 0
        page = await self._repository.visible_assets(viewer, limit=limit, offset=offset)
        walked = len(page.items)
        if force:
            return [item.asset.id for item in page.items], page.total, walked
        ids = [item.asset.id for item in page.items]
        unsettled = await self.needs_scanning_among(ids)
        unsettled -= await self._content.verdicted_among(VerdictProduct.FACES, ids)
        return [one for one in ids if one in unsettled], page.total, walked

    async def needs_scanning_among(self, asset_ids: Sequence[str]) -> set[str]:
        if not await self.enabled():
            return set()
        configured = await self.configuration()
        return await self._store.unsettled_among(
            asset_ids, configured.digest, shape=configured.shape, density=configured.density
        )

    async def backlog(self) -> tuple[int, int]:
        if not await self.enabled():
            return 0, 0
        never, wanting = (await self._content.count_lacking(await self._backlog_lacks())).each
        return never, wanting - never

    async def backlog_kept(self) -> tuple[int, int] | None:
        if not await self.enabled():
            return 0, 0
        counted = await self._content.count_lacking_kept(await self._backlog_lacks())
        if counted is None:
            return None
        never, wanting = counted.each
        return never, wanting - never

    async def _backlog_lacks(self) -> list[Lack]:
        configured = await self.configuration()
        whole = replace(
            self._store.lack(configured.digest, shape=configured.shape, density=configured.density),
            product=VerdictProduct.FACES.value,
        )
        return [self._store.never_scanned(), whole]

    async def unread(self) -> int:
        return await self._unread.get() if await self.enabled() else 0

    def never_looked_at(self) -> Lack:
        return self._store.never_scanned()

    async def lack(self) -> Lack | None:
        if not await self.enabled():
            return None
        configured = await self.configuration()
        return self._store.lack(
            configured.digest, shape=configured.shape, density=configured.density
        )
