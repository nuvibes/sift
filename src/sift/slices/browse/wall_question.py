# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from typing import Any, Final, Self

from starlette.datastructures import QueryParams

from sift.kernel.access import SIMILARITY, AllOf, AssetFilter, Viewer, Where
from sift.kernel.seams import FilterEngine, Narrowed

EVERY_ROW = 1_000_000_000


NAMED: Final = "wall"


def to_username(asset_filter: AssetFilter, username: str | None) -> AssetFilter:
    if not username:
        return asset_filter
    return replace(asset_filter, where=AllOf((asset_filter.where, Where("usernames", (username,)))))


def searches_by_meaning(meaning: bool | None, sort: str | None) -> bool:
    return meaning if meaning is not None else sort == SIMILARITY


async def narrowed(
    engine: FilterEngine,
    viewer: Viewer,
    asked: Mapping[str, str],
    *,
    by_meaning: bool,
    username: str | None,
    need: int,
) -> tuple[Narrowed, AssetFilter]:
    found = await engine.narrow(viewer, asked, by_meaning=by_meaning, need=need)
    return found, to_username(found.asset_filter, username)


@dataclass(frozen=True, slots=True)
class WallQuestion:
    query: str
    hidden: bool
    username: str | None
    by_meaning: bool

    @classmethod
    def kept(cls, question: Mapping[str, Any]) -> Self:
        return cls(**question)

    def as_kept(self) -> dict[str, Any]:
        return asdict(self)

    async def filter_for(self, engine: FilterEngine, viewer: Viewer) -> AssetFilter:
        _, asset_filter = await narrowed(
            engine,
            viewer,
            QueryParams([one for one in QueryParams(self.query).multi_items() if one[0] != NAMED]),
            by_meaning=self.by_meaning,
            username=self.username,
            need=EVERY_ROW,
        )
        return asset_filter
