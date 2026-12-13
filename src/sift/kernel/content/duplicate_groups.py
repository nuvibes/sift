# SPDX-License-Identifier: AGPL-3.0-or-later
"""The near-duplicate groups kept between reads, restarts and decisions.

A grouping is a property of the whole pair graph and costs a second or more to make, so it is kept
per set of dials in `duplicate_groups_kept`, with the mark of the pairs' change list it was made
at. A kept grouping is never answered on trust: every read takes the pairs changed since that mark,
each with whether these dials show it now, so a read costs what changed rather than every pair.
Pairs gone as whole groups (a decision, a file removed) take those groups out, and put back they
bring them back; anything else (a pair never kept, a group losing only some of its pairs, a change
list that cannot say) answers None, and the caller groups again.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, NamedTuple, Protocol

from sift.kernel.db import Database

#: How many sets of dials keep a grouping; the screen has one set at a time.
KEPT_SETS = 4


class KeptGroup(NamedTuple):
    """One kept group, its fields in the order the grouping's own record takes them."""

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

#: Only the newest few sets of dials stay, the one just kept always among them; ties fall to the
#: key, so two runs keep the same ones.
_TRIM = (
    "DELETE FROM duplicate_groups_kept WHERE dials != :dials AND dials NOT IN"
    " (SELECT dials FROM duplicate_groups_kept WHERE dials != :dials"
    "  ORDER BY kept_at DESC, dials LIMIT :others)"
)


class Grouped(Protocol):
    """What a group offers to be kept: the fields of `KeptGroup`, by name."""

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


#: Where a stored group keeps its pairs: `[ids, method, distance, pairs, keeper, too_big]`.
_PAIRS = 3


#: Which pairs changed since a mark, each with whether the dials show it now; None when only
#: grouping again can say.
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
    """The mark and the groups kept, or None for a grouping kept with no mark."""
    kept = json.loads(text)
    if not isinstance(kept, dict):
        return None
    return int(kept["mark"]), list(kept["groups"])


def shown_now(kept: Sequence[Sequence[Any]], changed: Mapping[str, bool]) -> set[str]:
    """The pairs the dials show now: those kept, less the changed ones gone, with the changed ones
    shown."""
    held = {pair for one in kept for pair in one[_PAIRS]}
    return (held - {pair for pair, shown in changed.items() if not shown}) | {
        pair for pair, shown in changed.items() if shown
    }


def pruned[G: Sequence[Any]](kept: Sequence[G], shown: set[str]) -> list[G] | None:
    """The kept groups as the pairs shown now make them, or None where only grouping again can say.

    A group is a connected part of the pair graph, so losing all of its pairs takes it out and
    leaves the rest as they were; a pair not kept, or a group losing some of its pairs, may join or
    split groups, and answers None.
    """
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
    """The groupings kept per set of dials. One per database."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def held[T](
        self, dials: str, build: Callable[..., T], changed: Changed
    ) -> list[T] | None:
        """The grouping kept for `dials` as the pairs shown now make it, or None to group again.

        `changed` names the pairs changed since a mark (`Changed`); `build` makes one group from a
        `KeptGroup`'s fields, in order. Nothing is written: what is kept stays the grouping as
        made, so pairs put back as whole groups find it again.
        """
        row = await self._db.fetch_one(_HELD, (dials,))
        if row is None:
            return None
        decoded = await asyncio.to_thread(_decoded, str(row["groups"]))
        if decoded is None:
            return None
        mark, kept = decoded
        moved = await changed(mark)
        if moved is None:
            return None
        found = pruned(kept, shown_now(kept, moved))
        return None if found is None else await asyncio.to_thread(_built, found, build)

    async def keep(self, dials: str, groups: Sequence[Grouped], mark: int) -> None:
        """Keep the grouping these dials made from the pairs as they stood at `mark`, in place of
        any kept before."""
        text = await asyncio.to_thread(_encoded, groups, mark)
        async with self._db.write() as connection:
            await connection.execute(_KEEP, (dials, text, int(time.time() * 1000)))
            await connection.execute(_TRIM, {"dials": dials, "others": KEPT_SETS - 1})
