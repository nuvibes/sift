# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a wall is asked, read one way: for the page it draws and for a selection of all of it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from typing import Any, Final, Self

from starlette.datastructures import QueryParams

from sift.kernel.access import SIMILARITY, AllOf, AssetFilter, Viewer, Where
from sift.kernel.seams import FilterEngine, Narrowed

#: More rows than any page asks for: a search by meaning is followed as far down as a wall goes.
EVERY_ROW = 1_000_000_000


#: The one parameter of a selection's own address: which wall it is of, for keeping one a wall.
NAMED: Final = "wall"


def to_username(asset_filter: AssetFilter, username: str | None) -> AssetFilter:
    """A wall's filter narrowed to the files of the Username `?username=` names, if any."""
    if not username:
        return asset_filter
    return replace(asset_filter, where=AllOf((asset_filter.where, Where("usernames", (username,)))))


def searches_by_meaning(meaning: bool | None, sort: str | None) -> bool:
    """How to SEARCH, which is not the same question as how to ARRANGE what is found."""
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
    """What a wall's address asks for: the narrowing, and its filter with `?username=` in it.
    `need` is the last row of the page being asked for."""
    found = await engine.narrow(viewer, asked, by_meaning=by_meaning, need=need)
    return found, to_username(found.asset_filter, username)


@dataclass(frozen=True, slots=True)
class WallQuestion:
    """Which files a wall shows, whatever order it draws them in, as a selection keeps it."""

    #: The wall's own query, as its address carries it.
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
        """Every file the wall's pages reach, for this viewer."""
        _, asset_filter = await narrowed(
            engine,
            viewer,
            QueryParams([one for one in QueryParams(self.query).multi_items() if one[0] != NAMED]),
            by_meaning=self.by_meaning,
            username=self.username,
            need=EVERY_ROW,
        )
        return asset_filter
