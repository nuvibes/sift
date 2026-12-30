# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hashes a file's Similar compares, held in memory and measured in one pass.

Read once in the background on first use, then caught up before each ask from the changes the
mirror's triggers number (`prints`): the files whose hashes moved since the copy last looked.
Each hash is held as 64-bit words in a matrix per hash and length, so the distance from one file
to every other is one XOR and bit count over the matrix. Where the copy does not fit the share
of memory the copies may take (`kept.Allowance`), the mirror's indexes answer instead."""

from __future__ import annotations

import asyncio
import contextvars
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from sift.kernel.content import perceptual
from sift.kernel.db import Database, Row
from sift.kernel.log import JobCost, costing, get_logger
from sift.kernel.sizes import megabytes
from sift.kernel.threads import in_turn
from sift.slices.semantic import prints
from sift.slices.semantic.kept import LOAD_BATCH, Allowance

log = get_logger(__name__)

_WORD_HEX = 16

_FIELDS = ("phash", "videohash")

#: Beside each held hash, the slot of its file.
_OWNER_BYTES = 8


def _words(value: str) -> list[int]:
    """A hex hash as 64-bit words, the first padded on the left, as `int(value, 16)` reads it."""
    padded = value.rjust(-(-len(value) // _WORD_HEX) * _WORD_HEX, "0")
    return [int(padded[at : at + _WORD_HEX], 16) for at in range(0, len(padded), _WORD_HEX)]


@dataclass(slots=True)
class _Group:
    """One hash of one length: a row per file holding it, its words, and the file's slot."""

    length: int
    words: npt.NDArray[np.uint64]
    owners: npt.NDArray[np.int64]
    size: int = 0
    free: list[int] = field(default_factory=list)

    @classmethod
    def of(cls, length: int) -> _Group:
        width = -(-length // _WORD_HEX)
        return cls(length, np.zeros((0, width), np.uint64), np.zeros(0, np.int64))

    def put(self, slot: int, value: str) -> int:
        row = self.free.pop() if self.free else self.size
        if row == self.size:
            if row == len(self.owners):
                capacity = max(1024, row + row // 4)
                words = np.zeros((capacity, self.words.shape[1]), np.uint64)
                owners = np.full(capacity, -1, np.int64)
                words[:row], owners[:row] = self.words[:row], self.owners[:row]
                self.words, self.owners = words, owners
            self.size += 1
        self.words[row] = _words(value)
        self.owners[row] = slot
        return row

    def take(self, row: int) -> None:
        self.owners[row] = -1
        self.free.append(row)

    def value(self, row: int) -> str:
        joined = "".join(f"{int(word):0{_WORD_HEX}x}" for word in self.words[row])
        return joined[-self.length :]

    def within(
        self, value: str, among: npt.NDArray[np.int64] | None = None
    ) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64]]:
        """The slots of the rows within the near edge of `value`, and their differing bits; only
        `among` slots where given, chosen before any is looked at one by one."""
        size = self.size
        query = np.array(_words(value), np.uint64)
        bits = np.bitwise_count(self.words[:size] ^ query).sum(axis=1, dtype=np.int64)
        edge = int(perceptual.NEAR_SHARE * self.length * 4)
        keep = (bits <= edge) & (self.owners[:size] >= 0)
        if among is not None:
            keep &= np.isin(self.owners[:size], among)
        return self.owners[:size][keep], bits[keep]

    @property
    def nbytes(self) -> int:
        return int(self.words.nbytes + self.owners.nbytes)


@dataclass(slots=True)
class Held:
    """Every fingerprinted file's two hashes; a slot per file, ids sorted as first read."""

    mark: int
    ids: npt.NDArray[np.bytes_]
    added: dict[str, int] = field(default_factory=dict)
    added_ids: list[str] = field(default_factory=list)
    #: (hash, length) to its rows; and each slot's row in each, or nothing.
    groups: dict[tuple[str, int], _Group] = field(default_factory=dict)
    rows: dict[str, dict[int, tuple[int, int]]] = field(default_factory=dict)
    #: Hashes that are not hex, compared one at a time as the comparison always has.
    odd: dict[str, dict[int, str]] = field(default_factory=dict)

    def slot(self, asset_id: str, *, make: bool = False) -> int | None:
        found = self.added.get(asset_id)
        if found is not None:
            return found
        key = asset_id.encode()
        at = int(np.searchsorted(self.ids, key))
        if at < len(self.ids) and self.ids[at] == key:
            return at
        if not make:
            return None
        slot = len(self.ids) + len(self.added_ids)
        self.added[asset_id] = slot
        self.added_ids.append(asset_id)
        return slot

    def asset(self, slot: int) -> str:
        if slot < len(self.ids):
            return bytes(self.ids[slot]).decode()
        return self.added_ids[slot - len(self.ids)]

    def put(self, slot: int, name: str, value: str | None) -> None:
        rows = self.rows.setdefault(name, {})
        odd = self.odd.setdefault(name, {})
        held = rows.pop(slot, None)
        if held is not None:
            self.groups[name, held[0]].take(held[1])
        odd.pop(slot, None)
        if not value:
            return
        if not prints.regular(value):
            odd[slot] = value
            return
        group = self.groups.get((name, len(value)))
        if group is None:
            group = self.groups[name, len(value)] = _Group.of(len(value))
        rows[slot] = (len(value), group.put(slot, value))

    def change(self, asset_id: str, phash: str | None, videohash: str | None) -> None:
        slot = self.slot(asset_id, make=bool(phash or videohash))
        if slot is None:
            return
        self.put(slot, "phash", phash)
        self.put(slot, "videohash", videohash)

    def value(self, slot: int, name: str) -> str | None:
        odd = self.odd.get(name, {}).get(slot)
        if odd is not None:
            return odd
        held = self.rows.get(name, {}).get(slot)
        return None if held is None else self.groups[name, held[0]].value(held[1])

    def near(self, asset_id: str, among: frozenset[str] | None = None) -> dict[str, float]:
        """Every file within the near edge of this one, by share, as `similar._apart` measures;
        only those `among` where given, so no other file costs anything."""
        slot = self.slot(asset_id)
        if slot is None:
            return {}
        slots = None
        if among is not None:
            held = (self.slot(one) for one in among)
            slots = np.fromiter((one for one in held if one is not None), np.int64)
        found: dict[str, float] = {}
        for name in _FIELDS:
            mine = self.value(slot, name)
            if mine:
                self._near_by(name, mine, found, slots)
        found.pop(asset_id, None)
        return found

    def _near_by(
        self,
        name: str,
        mine: str,
        found: dict[str, float],
        among: npt.NDArray[np.int64] | None,
    ) -> None:
        form = prints.comparable_form(mine)
        if form == "":
            return
        allowed = None if among is None else set(among.tolist())
        for other, value in self.odd.get(name, {}).items():
            if allowed is None or other in allowed:
                prints.closer(found, self.asset(other), perceptual.apart(mine, value))
        group = self.groups.get((name, len(mine)))
        if group is None:
            return
        if form is None:
            # A number that does not fit: each held value measured one at a time.
            for row in range(group.size):
                owner = int(group.owners[row])
                if owner >= 0 and (allowed is None or owner in allowed):
                    share = perceptual.apart(mine, group.value(row))
                    prints.closer(found, self.asset(int(group.owners[row])), share)
            return
        slots, bits = group.within(form, among)
        whole = len(mine) * 4
        for one, differing in zip(slots.tolist(), bits.tolist(), strict=True):
            prints.closer(found, self.asset(one), differing / whole)

    @property
    def nbytes(self) -> int:
        return int(self.ids.nbytes) + sum(group.nbytes for group in self.groups.values())


class KeptPrints:
    """The one copy over one database; None from `near` until it is whole, or where it does not
    fit, so the mirror answers."""

    kind = "prints"

    def __init__(self, allowance: Allowance) -> None:
        self.allowance = allowance
        self._lock = threading.Lock()
        self._held: Held | None = None
        self._loading: asyncio.Task[None] | None = None
        self._refused = False
        # Set when the read is stopped, so the build on its thread stops with it.
        self._stopping = threading.Event()

    def start(self, database: Database) -> None:
        """Begin reading the copy now, behind the start, so the first Similar finds it held."""
        self._load(database)

    async def read_through(self) -> None:
        """Wait for a read under way, if one is."""
        loading = self._loading
        if loading is not None:
            await loading

    def reset(self) -> None:
        """Drop the copy; the next ask reads it again."""
        with self._lock:
            self._held = None
            self._refused = False
            self.allowance.aside = 0

    async def near(
        self, database: Database, asset_id: str, among: frozenset[str] | None = None
    ) -> dict[str, float] | None:
        """See `Held.near`; None until the copy is whole."""
        held = self._held
        if held is None:
            self._load(database)
            return None
        top = await database.fetch_one(prints.TOP)
        changes: Sequence[Row] = ()
        if top is not None and top["top"] is not None and int(top["top"]) > held.mark:
            changes = await database.fetch_all(prints.SINCE, (held.mark, prints.CHANGES_LIMIT + 1))
            if len(changes) > prints.CHANGES_LIMIT:
                log.info("similar.kept.behind", changes=len(changes))
                self.reset()
                self._load(database)
                return None
        return await in_turn(self._near, held, changes, asset_id, among)

    def _near(
        self,
        held: Held,
        changes: Sequence[Row],
        asset_id: str,
        among: frozenset[str] | None = None,
    ) -> dict[str, float] | None:
        with self._lock:
            if held is not self._held:
                return None
            _apply(held, changes)
            return held.near(asset_id, among)

    def _load(self, database: Database) -> None:
        if self._loading is not None or self._refused:
            return
        self._stopping = threading.Event()
        # A fresh context: the read belongs to no request, and is timed as its own work.
        self._loading = asyncio.get_running_loop().create_task(
            self._read(database), name="similar.kept.read", context=contextvars.Context()
        )
        # Not in the read itself: one stopped before its first step never runs.
        self._loading.add_done_callback(self._ended)
        database.stop_on_close(self._loading)

    async def _read(self, database: Database) -> None:
        table = prints.PrintsTable(database)
        # As background work: each statement stands aside while a screen's own runs.
        cost = JobCost()
        try:
            with costing(cost):
                await self._read_as(database, table)
        except asyncio.CancelledError:
            self._stopping.set()
            raise

    def _ended(self, _read: asyncio.Task[None]) -> None:
        self._loading = None

    async def _read_as(self, database: Database, table: prints.PrintsTable) -> None:
        try:
            if not await table.triggers_present():
                log.warning("similar.kept.unreadable", reason="the mirror's triggers are missing")
                self._refused = True
                return
            held = await self._gather(database)
            if held is None:
                self._refused = True
            else:
                with self._lock:
                    self._held = held
                    self.allowance.aside = held.nbytes
                log.info(
                    "similar.kept.ready", files=len(held.ids), megabytes=megabytes(held.nbytes)
                )
                await database.execute(prints.FORGET_SEEN, (held.mark,))
            await table.fill()
        except Exception as failure:
            # The mirror, or the whole read, answers instead.
            log.warning("similar.kept.unreadable", error=str(failure))
            self._refused = True

    async def _gather(self, database: Database) -> Held | None:
        top = await database.fetch_one(prints.TOP)
        mark = 0 if top is None or top["top"] is None else int(top["top"])
        room = self.allowance.room(self.kind, {}, 1)
        # Counted as held: each id, and each hash's digits at half a byte each.
        names: list[bytes] = []
        values: list[tuple[str | None, str | None]] = []
        after = ""
        held_bytes = 0
        while rows := await database.fetch_all(prints.BATCH, (after, LOAD_BATCH)):
            for row in rows:
                names.append(str(row["id"]).encode())
                values.append((row["phash"], row["videohash"]))
                for value in (row["phash"], row["videohash"]):
                    held_bytes += len(value) // 2 + _OWNER_BYTES if value else 0
                held_bytes += len(names[-1])
            if held_bytes > room:
                log.info("similar.kept.over_budget", files=len(names), room=room)
                return None
            after = str(rows[-1]["id"])
        return await in_turn(_built, mark, names, values, self._stopping)


#: How many files the build places between looks at whether it was stopped.
BUILD_LOOKS_EVERY = 4096


class BuildStopped(Exception):
    """The build was stopped part way; the read that asked for it was stopped first."""


def _built(
    mark: int,
    names: list[bytes],
    values: list[tuple[str | None, str | None]],
    stopping: threading.Event | None = None,
) -> Held:
    """The copy from the rows read; it ends early once `stopping` is set, so a stop never waits
    on it."""
    width = max((len(one) for one in names), default=1)
    held = Held(mark=mark, ids=np.array(names, dtype=f"S{width}"))
    for slot, (phash, videohash) in enumerate(values):
        if stopping is not None and slot % BUILD_LOOKS_EVERY == 0 and stopping.is_set():
            raise BuildStopped
        held.put(slot, "phash", phash)
        held.put(slot, "videohash", videohash)
    return held


def _apply(held: Held, changes: Sequence[Row]) -> None:
    """The changes after the copy's mark, in mark order; one read twice is applied once."""
    for row in changes:
        mark = int(row["mark"])
        if mark <= held.mark:
            continue
        held.change(str(row["asset_id"]), row["phash"], row["videohash"])
        held.mark = mark
