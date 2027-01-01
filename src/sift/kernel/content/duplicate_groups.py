# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, NamedTuple, Protocol

from sift.kernel.db import Database
from sift.kernel.threads import in_turn

KEPT_SETS = 4


class KeptGroup(NamedTuple):
    ids: tuple[str, ...]
    method: str
    distance: int
    pairs: tuple[str, ...]
    keeper: str | None
    too_big: bool


_HELD = "SELECT groups FROM duplicate_groups_kept WHERE dials = ?"

_KEEP = (
    "INSERT INTO duplicate_groups_kept (dials, groups, kept_at) VALUES (?, ?, ?)"
    " ON CONFLICT(dials) DO UPDATE SET groups = excluded.groups, kept_at = excluded.kept_at"
)

_TRIM = (
    "DELETE FROM duplicate_groups_kept WHERE dials != :dials AND dials NOT IN"
    " (SELECT dials FROM duplicate_groups_kept WHERE dials != :dials"
    "  ORDER BY kept_at DESC, dials LIMIT :others)"
)


class Grouped(Protocol):
    @property
    def ids(self) -> tuple[str, ...]: ...
    @property
    def method(self) -> str: ...
    @property
    def distance(self) -> int: ...
    @property
    def pairs(self) -> tuple[str, ...]: ...
    @property
    def keeper(self) -> str | None: ...
    @property
    def too_big(self) -> bool: ...


_PAIRS = 3


Changed = Callable[[int], Awaitable[Mapping[str, bool] | None]]


def _encoded(groups: Sequence[Grouped], mark: int) -> str:
    return json.dumps(
        {
            "mark": mark,
            "groups": [
                [list(one.ids), one.method, one.distance, list(one.pairs), one.keeper, one.too_big]
                for one in groups
            ],
        },
        separators=(",", ":"),
    )


def _decoded(text: str) -> tuple[int, list[Any]] | None:
    kept = json.loads(text)
    if not isinstance(kept, dict):
        return None
    return int(kept["mark"]), list(kept["groups"])


def shown_now(kept: Sequence[Sequence[Any]], changed: Mapping[str, bool]) -> set[str]:
    held = {pair for one in kept for pair in one[_PAIRS]}
    return (held - {pair for pair, shown in changed.items() if not shown}) | {
        pair for pair, shown in changed.items() if shown
    }


def pruned[G: Sequence[Any]](kept: Sequence[G], shown: set[str]) -> list[G] | None:
    held = {pair for one in kept for pair in one[_PAIRS]}
    if not shown <= held:
        return None
    gone = held - shown
    if not gone:
        return list(kept)
    out: list[G] = []
    for one in kept:
        left = sum(1 for pair in one[_PAIRS] if pair not in gone)
        if left == len(one[_PAIRS]):
            out.append(one)
        elif left:
            return None
    return out


def _built[T](kept: Sequence[list[Any]], build: Callable[..., T]) -> list[T]:
    return [
        build(tuple(ids), str(method), int(distance), tuple(pairs), keeper, bool(too_big))
        for ids, method, distance, pairs, keeper, too_big in kept
    ]


class KeptGroupings:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def held[T](
        self, dials: str, build: Callable[..., T], changed: Changed
    ) -> list[T] | None:
        row = await self._db.fetch_one(_HELD, (dials,))
        if row is None:
            return None
        decoded = await in_turn(_decoded, str(row["groups"]))
        if decoded is None:
            return None
        mark, kept = decoded
        moved = await changed(mark)
        if moved is None:
            return None
        found = pruned(kept, shown_now(kept, moved))
        return None if found is None else await in_turn(_built, found, build)

    async def keep(self, dials: str, groups: Sequence[Grouped], mark: int) -> None:
        text = await in_turn(_encoded, groups, mark)
        async with self._db.write() as connection:
            await connection.execute(_KEEP, (dials, text, int(time.time() * 1000)))
            await connection.execute(_TRIM, {"dials": dials, "others": KEPT_SETS - 1})
