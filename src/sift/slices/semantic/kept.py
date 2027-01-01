# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextvars
import json
import math
import threading
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar

import numpy as np
import numpy.typing as npt

from sift.kernel.db import Database
from sift.kernel.db import Row as Read
from sift.kernel.log import JobCost, costing, get_logger
from sift.kernel.sizes import megabytes
from sift.kernel.threads import in_turn

log = get_logger(__name__)

LOAD_BATCH = 5000

DEFAULT_BUDGET = 1 << 30

MEMORY_SHARE = 8

NEARLY_WHOLE = 0.6

PENDING_LIMIT = 20000

SLACK = 1e-3

ROW_EXTRA = 4 + 8 + 8

SMALL_OWNER = 250

PRIORITY = ("frames", "files")

_COUNTED = "SELECT files, frames FROM semantic_counts WHERE revision = ?"

Among = Callable[[list[str] | None], Awaitable[set[str]]]

Row = tuple[int, int, npt.NDArray[np.float32]]

Ranked = tuple[str, int, float]


def small_row_bytes(width: int) -> int:
    return width + ROW_EXTRA + SMALL_OWNER


def distances(
    vectors: npt.NDArray[np.float32], query: npt.NDArray[np.float32]
) -> npt.NDArray[np.float32]:
    difference = vectors - query
    summed: npt.NDArray[np.float32] = np.sqrt(
        np.cumsum(difference * difference, axis=1, dtype=np.float32)[:, -1]
    )
    return summed


@dataclass(frozen=True, slots=True)
class Ranking:
    near: list[Ranked]
    keys: list[int] | None = None

    def among(self, seen: set[str]) -> Ranking:
        if self.keys is None:
            return Ranking([one for one in self.near if one[0] in seen])
        both = [(one, key) for one, key in zip(self.near, self.keys, strict=True) if one[0] in seen]
        return Ranking([one for one, _ in both], [key for _, key in both])


@dataclass(slots=True)
class Rows:
    number: ClassVar[type[np.generic]] = np.float32

    revision: str
    generation: int
    width: int
    owners: list[str] = field(default_factory=list)
    rows_of: dict[str, list[int]] = field(default_factory=dict)
    vectors: npt.NDArray[Any] = field(default_factory=lambda: np.empty((0, 0), np.float32))
    squares: npt.NDArray[np.float32] = field(default_factory=lambda: np.empty(0, np.float32))
    keys: npt.NDArray[np.int64] = field(default_factory=lambda: np.empty(0, np.int64))
    moments: npt.NDArray[np.int64] = field(default_factory=lambda: np.empty(0, np.int64))

    @property
    def size(self) -> int:
        return len(self.owners)

    def stored(self, vectors: npt.NDArray[np.float32]) -> npt.NDArray[Any]:
        return vectors

    def reserve(self, rows: int) -> None:
        held = len(self.vectors)
        if rows <= held:
            return
        capacity = max(rows, held + held // 4, 1024)
        vectors = np.empty((capacity, self.width), self.number)
        squares = np.empty(capacity, np.float32)
        keys = np.empty(capacity, np.int64)
        moments = np.empty(capacity, np.int64)
        size = self.size
        if size:
            vectors[:size] = self.vectors[:size]
            squares[:size] = self.squares[:size]
            keys[:size] = self.keys[:size]
            moments[:size] = self.moments[:size]
        self.vectors, self.squares, self.keys, self.moments = vectors, squares, keys, moments

    def add(self, owner: str, key: int, moment: int, vector: npt.NDArray[np.float32]) -> None:
        if self.width == 0:
            self.width = len(vector)
            self.vectors = np.empty((0, self.width), self.number)
        row = self.size
        self.reserve(row + 1)
        self.owners.append(owner)
        self.rows_of.setdefault(owner, []).append(row)
        self.vectors[row] = self.stored(vector)
        self.squares[row] = float(vector @ vector)
        self.keys[row] = key
        self.moments[row] = moment

    def add_many(
        self,
        owners: Sequence[str],
        keys: npt.NDArray[np.int64],
        moments: npt.NDArray[np.int64],
        vectors: npt.NDArray[np.float32],
    ) -> None:
        start = self.size
        end = start + len(owners)
        self.reserve(end)
        for row, owner in enumerate(owners, start):
            self.rows_of.setdefault(owner, []).append(row)
        self.owners.extend(owners)
        self.vectors[start:end] = self.stored(vectors)
        self.squares[start:end] = np.einsum("ij,ij->i", vectors, vectors)
        self.keys[start:end] = keys
        self.moments[start:end] = moments

    def replace(self, owner: str, rows: Sequence[Row]) -> None:
        self.drop(owner)
        for key, moment, vector in rows:
            self.add(owner, key, moment, vector)

    def drop(self, owner: str) -> None:
        for row in sorted(self.rows_of.pop(owner, ()), reverse=True):
            last = self.size - 1
            moved = self.owners.pop()
            if row == last:
                continue
            self.owners[row] = moved
            held = self.rows_of[moved]
            held[held.index(last)] = row
            self.vectors[row] = self.vectors[last]
            self.squares[row] = self.squares[last]
            self.keys[row] = self.keys[last]
            self.moments[row] = self.moments[last]

    def rows_among(self, owners: set[str]) -> npt.NDArray[np.bool_]:
        keep = np.zeros(self.size, dtype=np.bool_)
        keep[[row for owner in owners for row in self.rows_of.get(owner, ())]] = True
        return keep

    def rank(
        self,
        query: npt.NDArray[np.float32],
        want: int,
        keep: npt.NDArray[np.bool_] | None = None,
    ) -> list[Ranked]:
        size = self.size
        want = min(want, size if keep is None else int(keep.sum()))
        if want <= 0:
            return []
        vectors, squares = self.vectors[:size], self.squares[:size]
        asked = float(query @ query)
        apart = squares + asked - 2.0 * (vectors @ query)
        if keep is not None:
            apart[~keep] = np.inf
        cut = float(np.partition(apart, want - 1)[want - 1])
        slack = SLACK * (asked + float(squares.max()))
        candidates = np.nonzero(apart <= cut + slack)[0]
        exact = distances(vectors[candidates], query)
        order = np.lexsort((self.keys[candidates], exact))[:want]
        rows = candidates[order]
        return [
            (self.owners[row], int(self.moments[row]), float(far))
            for row, far in zip(rows, exact[order], strict=True)
        ]

    def depth(self, want: int) -> int:
        return want

    def ranking(
        self,
        query: npt.NDArray[np.float32],
        want: int,
        keep: npt.NDArray[np.bool_] | None = None,
    ) -> Ranking:
        return Ranking(self.rank(query, want, keep))


class Allowance:
    def __init__(self) -> None:
        self.budget = DEFAULT_BUDGET
        self.aside = 0

    def keep_within(self, total_ram_bytes: int | None) -> None:
        self.budget = total_ram_bytes // MEMORY_SHARE if total_ram_bytes else DEFAULT_BUDGET

    def room(
        self, kind: str, counted: Mapping[str, int], row_bytes: int, small_bytes: int | None = None
    ) -> int:
        if kind not in PRIORITY:
            return self.budget
        left = self.budget - self.aside
        for one in PRIORITY[: PRIORITY.index(kind)]:
            rows = counted.get(one, 0)
            for each in (row_bytes, small_bytes):
                if each is not None and rows * each <= left:
                    left -= rows * each
                    break
        return left


def _add_batch(held: Rows, rows: Sequence[Read]) -> None:
    names: dict[str, str] = {}
    held.add_many(
        [names.setdefault(owner, owner) for owner in (str(row["owner"]) for row in rows)],
        np.fromiter((row["key"] for row in rows), np.int64, len(rows)),
        np.fromiter((row["moment"] for row in rows), np.int64, len(rows)),
        np.frombuffer(b"".join(row["vector"] for row in rows), np.float32).reshape(
            len(rows), held.width
        ),
    )


def _exactly(
    query: npt.NDArray[np.float32], near: Mapping[int, Ranked], rows: Sequence[Read], want: int
) -> list[Ranked]:
    held = [row for row in rows if near[int(row["key"])][0] == str(row["owner"])]
    if not held:
        return []
    keys = np.fromiter((row["key"] for row in held), np.int64, len(held))
    raw = b"".join(row["vector"] for row in held)
    far = distances(np.frombuffer(raw, np.float32).reshape(len(held), -1), query)
    order = np.lexsort((keys, far))[:want]
    return [(*near[int(keys[one])][:2], float(far[one])) for one in order]


Change = tuple[str, str | None, tuple[Row, ...]]

MARGIN = 1.5

NARROW = 1 / 16


class Kept:
    kind: ClassVar[str]

    batch: ClassVar[str]

    again: ClassVar[str]

    def __init__(self, allowance: Allowance) -> None:
        self.allowance = allowance
        self._state = threading.Lock()
        self._ranking = threading.Lock()
        self._held: Rows | None = None
        self._generation = 0
        self._pending: deque[Change] = deque()
        self._loading: asyncio.Task[None] | None = None
        self._read_so_far: tuple[str, float] | None = None
        self._refused: tuple[int, str] | None = None

    def _rows_now(self, owner: str, revision: str | None, rows: tuple[Row, ...]) -> None:
        with self._state:
            if self._held is None and self._loading is None:
                return
            self._pending.append((owner, revision, rows))
            over = len(self._pending) > PENDING_LIMIT
        if over:
            log.info("semantic.kept.dropped", kind=self.kind, pending=PENDING_LIMIT)
            self.reset()

    def forgotten(self, asset_id: str) -> None:
        self._rows_now(asset_id, None, ())

    def reset(self) -> None:
        with self._state:
            self._generation += 1
            self._held = None
            self._refused = None
            self._pending.clear()

    async def _nearest_rows(
        self,
        database: Database,
        vector: Sequence[float],
        *,
        revision: str,
        want: int,
        among: Among | None,
        shown: int | None = None,
        scoped: bool = False,
    ) -> list[Ranked] | None:
        query = np.asarray(vector, dtype=np.float32)
        await self._nearly_whole(revision)
        held = self._held
        files = 0 if held is None else len(held.rows_of)
        deep = want if held is None else held.depth(want)
        share = 1.0 if shown is None else min(1.0, shown / max(files, 1))
        if among is None or (share >= NARROW and not scoped):
            asked = deep if among is None else math.ceil(deep * MARGIN / share)
            ranked = await in_turn(self._rank, query, revision, asked, None)
            if ranked is None:
                self._load(database, revision)
                return None
            if among is None:
                return await self._settled(database, query, revision, ranked, want, deep)
            seen = await among(list(dict.fromkeys(owner for owner, _, _ in ranked.near)))
            found = ranked.among(seen)
            if len(found.near) >= deep or len(ranked.near) < asked:
                return await self._settled(database, query, revision, found, want, deep)
        within = await among(None)
        ranked = await in_turn(self._rank, query, revision, deep, within)
        if ranked is None:
            self._load(database, revision)
            return None
        return await self._settled(database, query, revision, ranked, want, deep)

    async def _settled(
        self,
        database: Database,
        query: npt.NDArray[np.float32],
        revision: str,
        ranked: Ranking,
        want: int,
        deep: int,
    ) -> list[Ranked]:
        if ranked.keys is None:
            return ranked.near[:want]
        near = dict(zip(ranked.keys[:deep], ranked.near, strict=False))
        if not near:
            return []
        rows = await database.fetch_all(self.again, (json.dumps(sorted(near)), revision))
        return await in_turn(_exactly, query, near, rows, want)

    def _rank(
        self, query: npt.NDArray[np.float32], revision: str, want: int, within: set[str] | None
    ) -> Ranking | None:
        with self._ranking:
            with self._state:
                held = self._held
                if held is None or held.revision != revision or held.generation != self._generation:
                    return None
                changes = list(self._pending)
                self._pending.clear()
            self._apply(held, changes)
            return held.ranking(query, want, None if within is None else held.rows_among(within))

    @staticmethod
    def _apply(held: Rows, changes: Sequence[Change]) -> None:
        for owner, revision, rows in changes:
            if revision is None:
                held.drop(owner)
            elif revision == held.revision:
                held.replace(owner, rows)

    def start(self, database: Database, revision: str) -> None:
        held = self._held
        if held is None or held.revision != revision:
            self._load(database, revision)

    async def _nearly_whole(self, revision: str) -> None:
        loading, so_far = self._loading, self._read_so_far
        if loading is None or so_far is None:
            return
        reading, share = so_far
        if reading == revision and share >= NEARLY_WHOLE:
            await asyncio.wait({loading})

    async def read_through(self) -> None:
        loading = self._loading
        if loading is not None:
            await loading

    def _load(self, database: Database, revision: str) -> None:
        with self._state:
            if self._loading is not None or self._refused == (self._generation, revision):
                return
            self._held = None
            self._pending.clear()
            self._loading = asyncio.get_running_loop().create_task(
                self._read(database, revision, self._generation),
                name=f"semantic.kept.{self.kind}",
                context=contextvars.Context(),
            )
        self._loading.add_done_callback(self._ended)
        database.stop_on_close(self._loading)

    async def _read(self, database: Database, revision: str, generation: int) -> None:
        try:
            with costing(JobCost()):
                held = await self._gather(database, revision, generation)
            if held is not None:
                await in_turn(self._install, held)
        except Exception as failure:
            log.warning("semantic.kept.unreadable", kind=self.kind, error=str(failure))
            self._refused = (generation, revision)

    def _ended(self, _read: asyncio.Task[None]) -> None:
        self._loading = None
        self._read_so_far = None

    async def _ready_to_read(self, database: Database) -> bool:
        return True

    async def _batch(self, database: Database, revision: str, after: int, limit: int) -> list[Read]:
        return await database.fetch_all(self.batch, (after, revision, limit))

    def _form(self, counted: Mapping[str, int], width: int) -> tuple[type[Rows], int]:
        whole, small = width * 4 + ROW_EXTRA, small_row_bytes(width)
        room = self.allowance.room(self.kind, counted, whole, small)
        if int(counted[self.kind]) * whole <= room:
            return Rows, room // whole
        from sift.slices.semantic.kept_small import SmallRows

        return SmallRows, room // small

    async def _gather(self, database: Database, revision: str, generation: int) -> Rows | None:
        if not await self._ready_to_read(database):
            self._refused = (generation, revision)
            return None
        found = await database.fetch_one(_COUNTED, (revision,))
        counted = {"files": 0, "frames": 0} if found is None else dict(found)
        wanted = int(counted[self.kind])
        held: Rows | None = None
        room = 0
        after = 0
        while rows := await self._batch(database, revision, after, LOAD_BATCH):
            if generation != self._generation:
                return None
            if held is None:
                width = len(rows[0]["vector"]) // 4
                form, room = self._form(counted, width)
                held = form(revision=revision, generation=generation, width=width)
                if wanted > room:
                    log.info("semantic.kept.over_budget", kind=self.kind, rows=wanted, room=room)
                    self._refused = (generation, revision)
                    return None
                held.reserve(wanted)
            if held.size + len(rows) > room:
                log.info("semantic.kept.over_budget", kind=self.kind, rows=held.size, room=room)
                self._refused = (generation, revision)
                return None
            await in_turn(_add_batch, held, rows)
            after = int(rows[-1]["key"])
            if wanted:
                self._read_so_far = (revision, held.size / wanted)
        return held or Rows(revision=revision, generation=generation, width=0)

    def _install(self, held: Rows) -> None:
        with self._ranking, self._state:
            if held.generation != self._generation:
                return
            self._apply(held, list(self._pending))
            self._pending.clear()
            self._held = held
        log.info(
            "semantic.kept.ready",
            kind=self.kind,
            rows=held.size,
            megabytes=megabytes(held.vectors.nbytes + held.size * ROW_EXTRA),
            small=held.number is not np.float32,
        )
