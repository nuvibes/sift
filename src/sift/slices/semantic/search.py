# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence

from sift.kernel.access import Viewer
from sift.kernel.changes import About, mark_for, mark_of
from sift.kernel.log import get_logger
from sift.kernel.memo import MarkedMemo
from sift.slices.semantic.service import SemanticService
from sift.slices.semantic.store import index_writes, index_writes_for

log = get_logger(__name__)

CANDIDATES = 200

REMEMBERED = 16

ASKERS = 16


def _settled() -> str | None:
    return mark_of((About.SETTINGS,))


def _index_mark(asker: Viewer) -> str | None:
    settled = _settled()
    if settled is None:
        return None
    if asker.is_admin:
        return f"{settled}:{index_writes()}"
    return f"{settled}:{index_writes_for(asker.id)}:{mark_for(asker.id, admin=False)}"


class _NothingToRankBy(Exception):
    pass


class _Kept:
    __slots__ = ("ranked", "vectors")

    def __init__(self) -> None:
        self.vectors: OrderedDict[tuple[str, str | None], list[float]] = OrderedDict()
        self.ranked: MarkedMemo[tuple[tuple[str, float], ...]] = MarkedMemo(kept=REMEMBERED)


class SemanticSearch:
    def __init__(self, service: SemanticService) -> None:
        self._service = service
        self._kept: OrderedDict[str, _Kept] = OrderedDict()

    async def neighbours(
        self, text: str, *, limit: int = CANDIDATES, asker: Viewer | None
    ) -> tuple[tuple[str, float], ...] | None:
        kept = self._kept_for(asker)
        try:
            if asker is None or kept is None:
                return await self._rank(text, limit, None, None)
            scope = (asker.role, asker.show_hidden, asker.cache_stamp)
            return await kept.ranked.get(
                (text, limit, scope),
                _index_mark(asker),
                lambda: self._rank(text, limit, kept, asker),
            )
        except _NothingToRankBy:
            return None

    def _kept_for(self, asker: Viewer | None) -> _Kept | None:
        if asker is None:
            return None
        kept = self._kept.get(asker.id)
        if kept is None:
            kept = self._kept[asker.id] = _Kept()
            while len(self._kept) > ASKERS:
                self._kept.popitem(last=False)
        else:
            self._kept.move_to_end(asker.id)
        return kept

    async def _rank(
        self, text: str, limit: int, kept: _Kept | None, asker: Viewer | None
    ) -> tuple[tuple[str, float], ...]:
        vector = await self._vector(text, kept)
        found = await self._service.nearest(vector, limit=limit, asker=asker)
        return tuple((neighbour.asset_id, neighbour.distance) for neighbour in found)

    async def _vector(self, text: str, kept: _Kept | None) -> list[float]:
        words = (text, _settled())
        if kept is not None:
            held = kept.vectors.get(words)
            if held is not None:
                kept.vectors.move_to_end(words)
                return held
        vector = await self._service.describe_query(text)
        if vector is None:
            raise _NothingToRankBy
        if kept is not None:
            kept.vectors[words] = vector
            while len(kept.vectors) > REMEMBERED:
                kept.vectors.popitem(last=False)
        return vector

    async def can_answer(self) -> bool:
        readiness = await self._service.readiness()
        if not readiness.supported:
            return False
        return await self._service.describes_anything()

    async def describe_many(self, asset_ids: Sequence[str]) -> dict[str, list[float]] | None:
        readiness = await self._service.readiness()
        if not readiness.supported:
            return None
        return await self._service.describes_many(asset_ids)

    async def lookalikes(
        self, asset_id: str, *, limit: int = CANDIDATES, asker: Viewer | None
    ) -> tuple[tuple[str, float], ...]:
        return (await self._service.similar_to(asset_id, limit=limit, asker=asker)).neighbours

    async def like_asset(
        self, asset_id: str, *, limit: int = CANDIDATES
    ) -> tuple[tuple[str, float], ...] | None:
        readiness = await self._service.readiness()
        if not readiness.supported:
            return None
        vector = await self._service.describes(asset_id)
        if not vector:
            return None
        found = await self._service.nearest(vector, limit=limit)
        return tuple(
            (neighbour.asset_id, neighbour.distance)
            for neighbour in found
            if neighbour.asset_id != asset_id
        )
