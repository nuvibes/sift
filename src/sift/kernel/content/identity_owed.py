# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace

from sift.kernel.content.backlog import Totals, by_length, one_snapshot
from sift.kernel.content.identity_counts import (
    _COUNT_COMING_OF,
    _COUNT_LACKING_BY_KIND,
    _MADE_FOR_READ,
    Counts,
    _kept_terms,
    _lacking_statement,
    _term_params,
    _within_statement,
)
from sift.kernel.content.identity_models import _EVERY_READ_FILE, Lack, VerdictProduct
from sift.kernel.db import Connection


@dataclass(frozen=True, slots=True)
class Owes:
    lack: Lack
    made: Lack
    coming: str | None = None


@dataclass(frozen=True, slots=True)
class Owed:
    left: Mapping[str, int] = field(default_factory=dict)
    under_way: Mapping[str, int] = field(default_factory=dict)
    coming: int = 0
    done: int = 0
    lengths: Mapping[int, int] = field(default_factory=dict)
    lengths_under_way: Mapping[int, int] = field(default_factory=dict)

    @property
    def waiting(self) -> int:
        return sum(self.left.values()) + self.coming

    @property
    def standing(self) -> int:
        return sum(self.left.values()) - sum(self.under_way.values())


BEING_READ = ""

UnderWay = Callable[[Connection], Awaitable[Mapping[str, Collection[str]]]]


def owes_product(lack: Lack, product: str) -> Owes:
    lacking = replace(lack, product=product)
    made_for = _MADE_FOR_READ.get(product, _EVERY_READ_FILE)
    made = replace(lacking, condition=f"{made_for} AND NOT ({lack.condition})")
    return Owes(lacking, made, coming=product)


def _added(one: Mapping[str, int], other: Mapping[str, int]) -> dict[str, int]:
    return {kind: one.get(kind, 0) + other.get(kind, 0) for kind in {**one, **other}}


class Owing(Counts):
    async def owed(self, asks: Mapping[str, Owes], under_way: UnderWay) -> dict[str, Owed]:
        if not asks:
            return {}
        async with one_snapshot(self._db) as connection:
            live = await under_way(connection)
            read = live.get(BEING_READ, ())
            lacks = [one.lack for one in asks.values()]
            totals = await self._each(connection, [*lacks, *(one.made for one in asks.values())])
            found: dict[str, Owed] = {}
            for n, (key, one) in enumerate(asks.items()):
                making = live.get(key, ())
                lacking = await self._among(connection, one.lack, {*making, *read})
                again = await self._among(connection, one.made, making)
                left, lengths = by_length(_added(totals[n], again))
                going, lengths_going = by_length(_added(lacking, again))
                found[key] = Owed(
                    left=left,
                    under_way=going,
                    lengths=lengths,
                    lengths_under_way=lengths_going,
                    coming=0 if one.coming is None else await self._coming(connection, one),
                    done=max(0, sum(totals[len(lacks) + n].values()) - sum(again.values())),
                )
            return found

    async def _each(self, connection: Connection, lacks: Sequence[Lack]) -> list[Totals]:
        flags = [False] * len(lacks)
        kept = await self._kept.totals(_kept_terms(lacks, flags, None), snapshot=connection)
        if kept is not None:
            return kept
        statement = _lacking_statement(lacks, flags, statement=_COUNT_LACKING_BY_KIND)
        rows = list(await connection.execute_fetchall(statement, _term_params(lacks)))
        return [
            {str(row["kind"]): int(row[f"n{n}"]) for row in rows if row[f"n{n}"]}
            for n in range(len(lacks))
        ]

    async def _among(
        self, connection: Connection, lack: Lack, files: Collection[str]
    ) -> dict[str, int]:
        if not files:
            return {}
        among = sorted(set(files))
        statement = _lacking_statement(
            [lack], [True], statement=_COUNT_LACKING_BY_KIND, among=among
        )
        rows = await connection.execute_fetchall(
            statement, (*_term_params([lack]), json.dumps(among))
        )
        return {str(row["kind"]): int(row["files"]) for row in rows if row["files"]}

    async def _coming(self, connection: Connection, one: Owes) -> int:
        product = str(one.coming)
        statement = _COUNT_COMING_OF.get(product, _COUNT_COMING_OF[None])
        params: tuple[object, ...] = (VerdictProduct.PROBE.value, product)
        if one.lack.within is not None:
            statement = _within_statement(statement, one.lack.within)
            params = (*params, *one.lack.within.params)
        (row,) = await connection.execute_fetchall(statement, params)
        return int(row["total"])
