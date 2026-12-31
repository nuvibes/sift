# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each kind of work has done, has left and has coming, all of it at one moment."""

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
    """One kind of work to count: the read files that lack it, those that have it, and the
    product its unread files will want (None: no file still to be read is this work's)."""

    lack: Lack
    made: Lack
    coming: str | None = None


@dataclass(frozen=True, slots=True)
class Owed:
    """One kind of work at one moment. `done`, what is left and `coming` are apart, and together
    they are every file that wants it: a file given up on is in none of them."""

    left: Mapping[str, int] = field(default_factory=dict)
    """The read files that lack it, and those that have it and are having it made again, by media
    kind."""
    under_way: Mapping[str, int] = field(default_factory=dict)
    """Of those, the ones a live job makes it for, or reads."""
    coming: int = 0
    """The files not read yet that will want it."""
    done: int = 0
    lengths: Mapping[int, int] = field(default_factory=dict)
    """Of `left`, the videos of a known length by its seconds."""
    lengths_under_way: Mapping[int, int] = field(default_factory=dict)
    """The same of `under_way`."""

    @property
    def waiting(self) -> int:
        """Every file still to do."""
        return sum(self.left.values()) + self.coming

    @property
    def standing(self) -> int:
        """The read files left that nothing live is about."""
        return sum(self.left.values()) - sum(self.under_way.values())


#: The key of the files a live job reads: what their read ends in hands on every kind of work.
BEING_READ = ""

#: The files live jobs make each kind of work for, by its key, and those being read (`BEING_READ`),
#: read on the snapshot handed over.
UnderWay = Callable[[Connection], Awaitable[Mapping[str, Collection[str]]]]


def owes_product(lack: Lack, product: str) -> Owes:
    """A product's work: the files its `lack` is true of, and the others it is made for."""
    lacking = replace(lack, product=product)
    made_for = _MADE_FOR_READ.get(product, _EVERY_READ_FILE)
    made = replace(lacking, condition=f"{made_for} AND NOT ({lack.condition})")
    return Owes(lacking, made, coming=product)


def _added(one: Mapping[str, int], other: Mapping[str, int]) -> dict[str, int]:
    return {kind: one.get(kind, 0) + other.get(kind, 0) for kind in {**one, **other}}


class Owing(Counts):
    """What the passes have left, counted together."""

    async def owed(self, asks: Mapping[str, Owes], under_way: UnderWay) -> dict[str, Owed]:
        """Each of `asks` as it stands, from ONE snapshot of the library and the queue: counted
        one after another, a file read or finished between two of the counts stands in neither."""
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
                # Made again for a file that has it: left until its task ends, and not done.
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
        """The files each term is true of by kind: off the kept counts, else one walk for all."""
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
        """The term's files among these, by kind."""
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
        """The unread files that will want this product."""
        product = str(one.coming)
        statement = _COUNT_COMING_OF.get(product, _COUNT_COMING_OF[None])
        params: tuple[object, ...] = (VerdictProduct.PROBE.value, product)
        if one.lack.within is not None:
            statement = _within_statement(statement, one.lack.within)
            params = (*params, *one.lack.within.params)
        (row,) = await connection.execute_fetchall(statement, params)
        return int(row["total"])
