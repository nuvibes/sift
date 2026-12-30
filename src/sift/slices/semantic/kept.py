# SPDX-License-Identifier: AGPL-3.0-or-later
"""Descriptions held in memory as rows of a matrix, in step with the index, ranked exactly.

The vector tables answer by reading every stored description through SQLite on each ask; the same
exact ranking over a matrix held here is one matrix product. The store tells a copy of every write
after it commits, and a copy is read in the background on first use: an ask before it is whole
goes to the table, or, once most of it is read, waits for the rest (`NEARLY_WHOLE`). `kept_files` holds one row per file, `kept_frames` one per frame.
Where the numbers do not fit the machine a copy holds them a quarter the size (`kept_small`), and
the nearest rows are read again from the database to be ranked exactly.
"""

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

log = get_logger(__name__)

#: Read in batches by key, so no one read holds a connection for long.
LOAD_BATCH = 5000

#: Where nothing says how much memory the machine has, what the copies may take together.
DEFAULT_BUDGET = 1 << 30

#: The share of the machine's memory the copies may take together; past it the tables answer.
MEMORY_SHARE = 8

#: The share of its rows a copy under way must hold for an ask to wait for the rest. The table is
#: scanned whole however few rows are asked for, and a row costs a copy two to three times what it
#: costs that scan, so from here on the rest is the quicker answer.
NEARLY_WHOLE = 0.6

#: Writes noted with nobody asking; past this a copy is dropped and read again when next asked.
PENDING_LIMIT = 20000

#: A share of the largest squared length, wide enough for the float32 product's rounding, so no
#: row the exact distance ranks inside the page is left outside the candidates.
SLACK = 1e-3

#: Held beside each row's numbers: its squared length, its key and its moment.
ROW_EXTRA = 4 + 8 + 8

#: Counted for each small row beside its numbers and `ROW_EXTRA`: about what its file's name and
#: place among the rows take, which are no longer small next to the numbers.
SMALL_OWNER = 250

#: The copies in the order they are given room: the frames first, as their table is the slower
#: answer by far (every frame of every file, where the files' table has one row a file).
PRIORITY = ("frames", "files")

#: How many files and frames one model has described; both copies size themselves from it.
_COUNTED = "SELECT files, frames FROM semantic_counts WHERE revision = ?"

#: Which of these files a viewer may see, given as ids; with None, every file they may see.
Among = Callable[[list[str] | None], Awaitable[set[str]]]

#: One row as written: its key in the index, its moment and its numbers.
Row = tuple[int, int, npt.NDArray[np.float32]]

#: One ranked row: its file, its moment and its distance.
Ranked = tuple[str, int, float]


def small_row_bytes(width: int) -> int:
    """What one row of a small copy takes."""
    return width + ROW_EXTRA + SMALL_OWNER


def distances(
    vectors: npt.NDArray[np.float32], query: npt.NDArray[np.float32]
) -> npt.NDArray[np.float32]:
    """The distance as the table computes it: squares summed in order, one at a time in float32,
    so near ties fall the same way to the last digit."""
    difference = vectors - query
    summed: npt.NDArray[np.float32] = np.sqrt(
        np.cumsum(difference * difference, axis=1, dtype=np.float32)[:, -1]
    )
    return summed


@dataclass(frozen=True, slots=True)
class Ranking:
    """Rows nearest first. With `keys`, their distances are rough and each row's numbers are to be
    read again by its key."""

    near: list[Ranked]
    keys: list[int] | None = None

    def among(self, seen: set[str]) -> Ranking:
        """The rows whose file is in `seen`, in the same order."""
        if self.keys is None:
            return Ranking([one for one in self.near if one[0] in seen])
        both = [(one, key) for one, key in zip(self.near, self.keys, strict=True) if one[0] in seen]
        return Ranking([one for one, _ in both], [key for _, key in both])


@dataclass(slots=True)
class Rows:
    """One revision's descriptions as rows of a matrix, each row owned by one file."""

    #: How one number of a row is held.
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
        """These numbers as the rows hold them."""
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
            # Read while the index was empty: the first description sets the width.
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
        """Rows appended in one step, as `add` would one at a time."""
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
        """Everything held for one file becomes these rows; none is the file gone."""
        self.drop(owner)
        for key, moment, vector in rows:
            self.add(owner, key, moment, vector)

    def drop(self, owner: str) -> None:
        # Highest first: the last row moves into each gap, so the rows stay one block, and the
        # last row is never one of this file's still to go.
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
        """Which rows belong to these files."""
        keep = np.zeros(self.size, dtype=np.bool_)
        keep[[row for owner in owners for row in self.rows_of.get(owner, ())]] = True
        return keep

    def rank(
        self,
        query: npt.NDArray[np.float32],
        want: int,
        keep: npt.NDArray[np.bool_] | None = None,
    ) -> list[Ranked]:
        """The `want` rows nearest `query` by straight-line distance, ties by key, nearest first;
        among the rows `keep` marks, when given."""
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
        """How many rows to rank so that the nearest `want` are among them."""
        return want

    def ranking(
        self,
        query: npt.NDArray[np.float32],
        want: int,
        keep: npt.NDArray[np.bool_] | None = None,
    ) -> Ranking:
        """`rank`'s rows, saying whether their distances are the exact ones."""
        return Ranking(self.rank(query, want, keep))


class Allowance:
    """What the copies of one database may hold together, and which is given room first."""

    def __init__(self) -> None:
        self.budget = DEFAULT_BUDGET
        #: What a copy outside `PRIORITY` holds, given room before them all (`kept_prints`).
        self.aside = 0

    def keep_within(self, total_ram_bytes: int | None) -> None:
        """Size the allowance to the machine."""
        self.budget = total_ram_bytes // MEMORY_SHARE if total_ram_bytes else DEFAULT_BUDGET

    def room(
        self, kind: str, counted: Mapping[str, int], row_bytes: int, small_bytes: int | None = None
    ) -> int:
        """The bytes `kind` may hold: what is left once every copy before it that fits is held,
        whole or else small. Judged from the counts, so the answer is the same whichever copy is
        read first."""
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
    """One batch of `Kept.batch`'s rows appended to `held`; run off the event loop."""
    # One string for all of a file's rows: a string each would outweigh a small row's numbers.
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
    """Rows read again, by exact distance, ties by key. A key written since for another file, or
    gone, is left out."""
    held = [row for row in rows if near[int(row["key"])][0] == str(row["owner"])]
    if not held:
        return []
    keys = np.fromiter((row["key"] for row in held), np.int64, len(held))
    raw = b"".join(row["vector"] for row in held)
    far = distances(np.frombuffer(raw, np.float32).reshape(len(held), -1), query)
    order = np.lexsort((keys, far))[:want]
    return [(*near[int(keys[one])][:2], float(far[one])) for one in order]


#: One file's rows now, under the revision written; no revision and no rows is the file gone.
Change = tuple[str, str | None, tuple[Row, ...]]

#: How much wider than the page the first ask is, over the share of the index the viewer may see.
MARGIN = 1.5

#: Below this share of the index a viewer's files are ranked by themselves from the start.
NARROW = 1 / 16


class Kept:
    """One copy over one database's index; the subclasses say what a row is and how it is read.

    `_state` guards what the event loop and a ranking thread share (the copy, its generation and
    the queue) and is only ever held for a moment; `_ranking` lets one thread at a time apply the
    queue to a copy and rank it, so a slow ranking never holds the event loop."""

    #: Which copy this is, in `PRIORITY`'s words, the counts' and the logs'.
    kind: ClassVar[str]

    #: Up to a number of rows keyed after one, in key order, of one revision: `key`, `owner`,
    #: `moment` and `vector`.
    batch: ClassVar[str]

    #: The rows of these keys (a JSON list) under one revision: `key`, `owner` and `vector`.
    again: ClassVar[str]

    def __init__(self, allowance: Allowance) -> None:
        self.allowance = allowance
        self._state = threading.Lock()
        self._ranking = threading.Lock()
        self._held: Rows | None = None
        self._generation = 0
        self._pending: deque[Change] = deque()
        self._loading: asyncio.Task[None] | None = None
        #: The revision a read under way is of, and the share of its rows it holds so far.
        self._read_so_far: tuple[str, float] | None = None
        self._refused: tuple[int, str] | None = None

    # --- told by the store, after each write commits ---------------------------------------------

    def _rows_now(self, owner: str, revision: str | None, rows: tuple[Row, ...]) -> None:
        """Everything one file has now under `revision`. Kept for the next ask to apply."""
        with self._state:
            if self._held is None and self._loading is None:
                return
            self._pending.append((owner, revision, rows))
            over = len(self._pending) > PENDING_LIMIT
        if over:
            log.info("semantic.kept.dropped", kind=self.kind, pending=PENDING_LIMIT)
            self.reset()

    def forgotten(self, asset_id: str) -> None:
        """One file gone from the index."""
        self._rows_now(asset_id, None, ())

    def reset(self) -> None:
        """Whole revisions gone in one go: the copy is dropped and read again when next asked. A
        ranking already under way answers from the copy it began with; the next finds none."""
        with self._state:
            self._generation += 1
            self._held = None
            self._refused = None
            self._pending.clear()

    # --- asked -----------------------------------------------------------------------------------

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
        """The `want` rows nearest `vector` whose file `among` lets through; None until whole.

        `shown`, about how many files `among` lets through, sizes one ask over every row so that
        it nearly always fills the page. When it does not, or the viewer sees only a few files,
        the viewer's files are ranked by themselves: never more than two asks. `scoped` ranks
        them by themselves from the start, so a second ask never says hidden files were nearer.
        A small copy ranks more than the page roughly, and `_settled` orders those exactly."""
        query = np.asarray(vector, dtype=np.float32)
        await self._nearly_whole(revision)
        held = self._held
        files = 0 if held is None else len(held.rows_of)
        deep = want if held is None else held.depth(want)
        share = 1.0 if shown is None else min(1.0, shown / max(files, 1))
        if among is None or (share >= NARROW and not scoped):
            asked = deep if among is None else math.ceil(deep * MARGIN / share)
            ranked = await asyncio.to_thread(self._rank, query, revision, asked, None)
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
        ranked = await asyncio.to_thread(self._rank, query, revision, deep, within)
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
        """The nearest `want` of a ranking, in exact order: a rough one's first `deep` rows are
        read again from the database, in key order."""
        if ranked.keys is None:
            return ranked.near[:want]
        near = dict(zip(ranked.keys[:deep], ranked.near, strict=False))
        if not near:
            return []
        rows = await database.fetch_all(self.again, (json.dumps(sorted(near)), revision))
        return await asyncio.to_thread(_exactly, query, near, rows, want)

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
            # A file gone leaves every set; a write under another set leaves this one's rows.
            if revision is None:
                held.drop(owner)
            elif revision == held.revision:
                held.replace(owner, rows)

    # --- reading the copy ------------------------------------------------------------------------

    def start(self, database: Database, revision: str) -> None:
        """Begin reading the copy now, behind the start, so the first ask finds it whole."""
        held = self._held
        if held is None or held.revision != revision:
            self._load(database, revision)

    async def _nearly_whole(self, revision: str) -> None:
        """Wait for a read of `revision` that holds most of its rows already."""
        loading, so_far = self._loading, self._read_so_far
        if loading is None or so_far is None:
            return
        reading, share = so_far
        if reading == revision and share >= NEARLY_WHOLE:
            # Never cancelled with the ask, nor raising what ends it: the table answers then.
            await asyncio.wait({loading})

    async def read_through(self) -> None:
        """Wait for a read under way, if one is."""
        loading = self._loading
        if loading is not None:
            await loading

    def _load(self, database: Database, revision: str) -> None:
        with self._state:
            if self._loading is not None or self._refused == (self._generation, revision):
                return
            self._held = None
            self._pending.clear()
            # A fresh context: the read belongs to no request, and is timed as its own work.
            self._loading = asyncio.get_running_loop().create_task(
                self._read(database, revision, self._generation),
                name=f"semantic.kept.{self.kind}",
                context=contextvars.Context(),
            )
        # Not in the read itself: one stopped before its first step never runs.
        self._loading.add_done_callback(self._ended)
        database.stop_on_close(self._loading)

    async def _read(self, database: Database, revision: str, generation: int) -> None:
        try:
            # As background work: each statement stands aside while a screen's own runs.
            with costing(JobCost()):
                held = await self._gather(database, revision, generation)
            if held is not None:
                await asyncio.to_thread(self._install, held)
        except Exception as failure:
            # The table answers instead, as before the copy.
            log.warning("semantic.kept.unreadable", kind=self.kind, error=str(failure))
            self._refused = (generation, revision)

    def _ended(self, _read: asyncio.Task[None]) -> None:
        self._loading = None
        self._read_so_far = None

    async def _ready_to_read(self, database: Database) -> bool:
        """Whether every row is where `batch` reads it; a subclass may first finish a fill."""
        return True

    async def _batch(self, database: Database, revision: str, after: int, limit: int) -> list[Read]:
        return await database.fetch_all(self.batch, (after, revision, limit))

    def _form(self, counted: Mapping[str, int], width: int) -> tuple[type[Rows], int]:
        """Which rows the copy holds, whole where every one fits and else small, and how many of
        those there is room for."""
        whole, small = width * 4 + ROW_EXTRA, small_row_bytes(width)
        room = self.allowance.room(self.kind, counted, whole, small)
        if int(counted[self.kind]) * whole <= room:
            return Rows, room // whole
        # Lazy: a library whose numbers fit never needs it.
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
                    # Refused before the read, so a machine without the room never pays for it.
                    log.info("semantic.kept.over_budget", kind=self.kind, rows=wanted, room=room)
                    self._refused = (generation, revision)
                    return None
                held.reserve(wanted)
            if held.size + len(rows) > room:
                log.info("semantic.kept.over_budget", kind=self.kind, rows=held.size, room=room)
                self._refused = (generation, revision)
                return None
            await asyncio.to_thread(_add_batch, held, rows)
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
