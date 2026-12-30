# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where frame vectors are kept and the nearest found, behind a narrow seam."""

from __future__ import annotations

import asyncio
import json
import struct
import time
import weakref
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

import numpy as np
import numpy.typing as npt

from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.ranked import VIEWER_FILES, ranked_among
from sift.kernel.access.viewer import Viewer
from sift.kernel.audience import EVERY_ADMIN, NOBODY, Audience
from sift.kernel.changes import About, announce_now, who_may_see_these_files
from sift.kernel.db import Connection, Database, in_clause
from sift.kernel.db_judged import Run, in_one_trip
from sift.kernel.forgetting import register_forgetting
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice
from sift.kernel.wiring import Part
from sift.slices.semantic.kept_files import frames_kept_for, kept_for

log = get_logger(__name__)

#: Read back off the database to learn whether the extension loaded here.
EXTENSION = "vec"

#: Baked into the table, so a model of another width is a rebuild, forced by the schema version.
DIMENSION = 768

# Every vector here has unit length: only then does straight-line distance order by angle.

#: Several frames of one file collapse into one result, so a page of frames is short of files.
OVERSAMPLE = 8

#: The index refuses a larger `k` outright, mid-search, so the ask is clamped here.
K_LIMIT = 4096

#: Beyond this the clamp would give the same answer for a bigger number.
MAX_NEIGHBOURS = K_LIMIT // OVERSAMPLE

# Written out in full, never formatted; a test holds the width to `DIMENSION`.
_CREATE = """
CREATE VIRTUAL TABLE IF NOT EXISTS semantic_frames USING vec0(
  revision  TEXT partition key,
  asset_id  TEXT,
  at_ms     INTEGER,
  embedding float[768]
)
"""

_INSERT = "INSERT INTO semantic_frames(revision, asset_id, at_ms, embedding) VALUES (?, ?, ?, ?)"

# `asset_id` in the vector table is read row by row, so a file's frames are found by their keys.
_FRAMES_KEYED = "SELECT frame FROM semantic_frame_keys WHERE asset_id = ?"
# One set's frames of a file: a write under one set leaves the other set's numbers as they are.
_FRAMES_KEYED_OF = "SELECT frame FROM semantic_frame_keys WHERE asset_id = ? AND revision = ?"

# One pooled vector per file, ranked first for "like this file"; its rowid is the file's key.
_CREATE_FILES = """
CREATE VIRTUAL TABLE IF NOT EXISTS semantic_files USING vec0(
  revision  TEXT partition key,
  embedding float[768]
)
"""
_KEY_GIVEN = "SELECT last_insert_rowid()"
_INSERT_FILE = "INSERT INTO semantic_files(revision, embedding) VALUES (?, ?)"
_FORGET_FILE = "DELETE FROM semantic_files WHERE rowid = ?"

# Each vector's file by key in an ordinary table, so a viewer's scope is an index join.
_KEEP_FRAME_KEY = "INSERT INTO semantic_frame_keys (frame, asset_id, revision) VALUES (?, ?, ?)"
_FORGET_FRAME_KEY = "DELETE FROM semantic_frame_keys WHERE frame = ?"

# Each frame's numbers in an ordinary table beside the vector table, written in the same
# transaction, so a whole revision is read in key order (`kept_files.KeptFrames`).
_KEEP_FRAME_VECTOR = (
    "INSERT INTO semantic_frame_vectors (frame, asset_id, revision, at_ms, vector)"
    " VALUES (?, ?, ?, ?, ?)"
)
_FORGET_FRAME_VECTOR = "DELETE FROM semantic_frame_vectors WHERE frame = ?"
_KEEP_FILE_KEY = "INSERT INTO semantic_file_keys (file, asset_id, revision) VALUES (?, ?, ?)"
_FILE_KEY_OF = "SELECT file FROM semantic_file_keys WHERE asset_id = ?"
_FILE_KEY_OF_SET = "SELECT file FROM semantic_file_keys WHERE asset_id = ? AND revision = ?"
_FORGET_FILE_KEY = "DELETE FROM semantic_file_keys WHERE file = ?"

# One file's whole description beside its frames, written with them, read by primary key.
_KEEP_POOLED = (
    "INSERT INTO semantic_pooled (asset_id, revision, pooled) VALUES (?, ?, ?) "
    "ON CONFLICT(asset_id, revision) DO UPDATE SET pooled = excluded.pooled"
)
_READ_POOLED = "SELECT pooled FROM semantic_pooled WHERE asset_id = ? AND revision = ?"
# Many files' pooled rows in one read, only where the record says the model in use did them.
_READ_POOLED_MANY = (
    "SELECT p.asset_id AS asset_id, p.pooled AS pooled FROM semantic_pooled p"
    " JOIN semantic_indexed i ON i.asset_id = p.asset_id AND i.revision = p.revision"
    " WHERE p.revision = ? AND p.asset_id IN (?*)"
)
_DESCRIBED_MANY = "SELECT asset_id FROM semantic_indexed WHERE revision = ? AND asset_id IN (?*)"
_FORGET_POOLED = "DELETE FROM semantic_pooled WHERE asset_id = ?"
_FORGET_POOLED_OF_SET = "DELETE FROM semantic_pooled WHERE asset_id = ? AND revision = ?"

# Every revision the frames hold, with its row count, for the purge's survey.
_REVISIONS_HELD = "SELECT revision, COUNT(*) AS total FROM semantic_frames GROUP BY revision"

# One set's numbers cleared a batch a write, found by the keys' revision indexes, so a batch
# costs its own rows and never a walk of the other set's.
_SOME_FRAMES_OF = "SELECT frame FROM semantic_frame_keys WHERE revision = ? LIMIT ?"
_SOME_FILES_OF = "SELECT file, asset_id FROM semantic_file_keys WHERE revision = ? LIMIT ?"
_ANY_POOLED_OF = "SELECT 1 AS found FROM semantic_pooled WHERE revision = ? LIMIT 1"
_SOME_POOLED_OF = (
    "DELETE FROM semantic_pooled WHERE rowid IN"
    " (SELECT rowid FROM semantic_pooled WHERE revision = ? LIMIT ?)"
)
#: Rows of one set cleared per write.
CLEAR_SET_BATCH = 200

#: Files with vectors and no record; the kernel says which of them are gone.
_UNRECORDED_IDS = "SELECT asset_id FROM semantic_unrecorded"
_COUNT = "SELECT COALESCE(SUM(frames), 0) AS total FROM semantic_counts"
_COUNTED_FRAMES = "SELECT frames FROM semantic_counts WHERE revision = ?"
_COUNTED_BOTH = "SELECT frames, files FROM semantic_counts WHERE revision = ?"
_FRAMES_OF = "SELECT embedding FROM semantic_frames WHERE asset_id = ? AND revision = ?"
# Made after the frames' table in the same write: holding it means holding both.
_EXISTS = "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'semantic_files'"
# A batch per write; frames by rowid one at a time, since a vec0 IN over a scan would not use it.
_SOME_FRAMES = "SELECT rowid FROM semantic_frames LIMIT ?"
_CLEAR_FRAME = "DELETE FROM semantic_frames WHERE rowid = ?"
_CLEAR_FRAME_VECTORS = (
    "DELETE FROM semantic_frame_vectors"
    " WHERE frame IN (SELECT frame FROM semantic_frame_vectors LIMIT ?)"
)
_CLEAR_POOLED = (
    "DELETE FROM semantic_pooled WHERE rowid IN (SELECT rowid FROM semantic_pooled LIMIT ?)"
)
_SOME_FILES = "SELECT rowid FROM semantic_files LIMIT ?"
# Last, after the vectors they name: a key left by a stop names nothing and is harmless.
_CLEAR_KEYS = (
    "DELETE FROM semantic_file_keys WHERE file IN (SELECT file FROM semantic_file_keys LIMIT ?)",
    "DELETE FROM semantic_frame_keys WHERE frame IN (SELECT frame FROM semantic_frame_keys LIMIT ?)",
)
CLEAR_BATCH = 500
#: How long one write of a prune may run before it gives the writer back, every other write waiting.
PRUNE_SECONDS = 0.1
_NEAREST = (
    "SELECT asset_id, at_ms, distance FROM semantic_frames "
    "WHERE embedding MATCH ? AND k = ? AND revision = ? ORDER BY distance"
)
# Only the asker's own files are ranked, so a hidden file can neither fill nor shorten the page.
_NEAREST_AMONG = splice(
    "SELECT asset_id, at_ms, distance FROM semantic_frames"
    " WHERE embedding MATCH :vector AND k = :k AND revision = :revision"
    " AND rowid IN (SELECT fk.frame FROM semantic_frame_keys fk"
    " WHERE fk.asset_id IN ({{VIEWER_FILES}})) ORDER BY distance",
    VIEWER_FILES=VIEWER_FILES,
)
# Which of a ranking's files the viewer may see, for the copies `kept_files` ranks: one seek of
# the viewer's own key per ranked file, never a walk of what the viewer may see.
_SEEN_AMONG = splice(
    "SELECT j.value AS asset_id FROM json_each(:ids) j"
    " WHERE EXISTS ({{VIEWER_FILES}} AND va.asset_id = j.value)",
    VIEWER_FILES=VIEWER_FILES,
)
# How many files the viewer may see, from the count kept for them, so the copies' first ask is
# wide enough to fill the page from the viewer's files alone.
_SHOWN = splice(
    "SELECT s.permitted - CASE WHEN :open = 1 THEN 0 ELSE s.concealed END AS shown"
    " FROM {{KEPT}} s WHERE s.user_id = :viewer",
    KEPT=kept_counts(CountsOf.LIBRARY, *FILES, reader=":viewer"),
)
_NEAREST_FILES = (
    "WITH near AS (SELECT rowid, distance FROM semantic_files"
    " WHERE embedding MATCH :vector AND k = :k AND revision = :revision)"
    " SELECT fk.asset_id AS asset_id, near.distance AS distance FROM near"
    " JOIN semantic_file_keys fk ON fk.file = near.rowid ORDER BY near.distance"
)
_NEAREST_FILES_AMONG = splice(
    "WITH near AS (SELECT rowid, distance FROM semantic_files"
    " WHERE embedding MATCH :vector AND k = :k AND revision = :revision"
    " AND rowid IN (SELECT fk.file FROM semantic_file_keys fk"
    " WHERE fk.asset_id IN ({{VIEWER_FILES}})))"
    " SELECT fk.asset_id AS asset_id, near.distance AS distance FROM near"
    " JOIN semantic_file_keys fk ON fk.file = near.rowid ORDER BY near.distance",
    VIEWER_FILES=VIEWER_FILES,
)

#: Told the seconds each write of a long clearing held the writer, for its longest hold.
Written = Callable[[float], None]

_WRITES = [0]

#: The writes to files each user is shown, and those that named no file, which count for everyone.
_THEIR_WRITES: dict[str, int] = {}
_WRITES_OF_ALL = [0]


def index_writes() -> int:
    """How many times this process has written to the index; moves on every write, and only then."""
    return _WRITES[0]


def index_writes_for(user_id: str) -> str:
    """Where the index stands for one user who is not an admin: it moves with a write to a file
    they are shown and with one that named no file, never with a write to another's file."""
    return f"{_THEIR_WRITES.get(user_id, 0)}.{_WRITES_OF_ALL[0]}"


def _moved(shown: Audience | None = None) -> None:
    """One write landed: counted for the users `shown` its file, for everyone where none is named."""
    _WRITES[0] += 1
    if shown is None or shown.every_view:
        _WRITES_OF_ALL[0] += 1
        return
    for user_id in shown.users:
        _THEIR_WRITES[user_id] = _THEIR_WRITES.get(user_id, 0) + 1


def _scoped(asker: Viewer | None) -> bool:
    """Anybody but an admin, whose ranking may cost nothing more for files they may not see."""
    return asker is not None and not asker.is_admin


class VectorStoreUnavailable(RuntimeError):
    """The vector store cannot be used on this machine. The message says why, in words."""


@dataclass(frozen=True, slots=True)
class Neighbour:
    """One file the numbers point at, and the moment in it that matched."""

    asset_id: str
    at_ms: int
    distance: float


@dataclass(frozen=True, slots=True)
class Description:
    """What one set of models says of one file, as the index stores it."""

    asset_id: str
    revision: str
    #: Each frame's moment in milliseconds and its numbers.
    frames: tuple[tuple[int, bytes], ...]
    #: The whole file's numbers, empty where it has none.
    pooled: bytes


def description(
    asset_id: str, frames: Sequence[tuple[int, Sequence[float]]], *, revision: str
) -> Description:
    """One file's numbers made ready before the write, which then holds the writer for its rows
    alone."""
    for _, vector in frames:
        if len(vector) != DIMENSION:
            raise ValueError(
                f"a frame description has {len(vector)} numbers, and this index holds {DIMENSION}"
            )
    whole = _pooled([vector for _, vector in frames])
    return Description(
        asset_id=asset_id,
        revision=revision,
        frames=tuple((at_ms, _pack(vector)) for at_ms, vector in frames),
        pooled=_pack(whole) if whole else b"",
    )


@dataclass(frozen=True, slots=True)
class Keyed:
    """One description as written: its key in the files' index, 0 for none, and its frames'."""

    of: Description
    file: int
    frames: tuple[int, ...]


def _unpack(raw: bytes) -> tuple[float, ...]:
    """The numbers read back for one file, so things like it can be found."""
    return struct.unpack(f"{len(raw) // 4}f", raw)


def _pooled(vectors: Sequence[Sequence[float]] | npt.NDArray[np.float32]) -> list[float]:
    """A whole file's numbers: its frames averaged back to unit length, the one copy of the rule."""
    if len(vectors) == 0:
        return []
    total = np.asarray(vectors, dtype=np.float64).sum(axis=0)
    length = float(np.linalg.norm(total))
    if length == 0.0:
        return []
    pooled: list[float] = (total / length).tolist()
    return pooled


def _pack(vector: Sequence[float]) -> bytes:
    """A vector as the store wants it: plain little-endian floats, no framing."""
    return struct.pack(f"{len(vector)}f", *vector)


def _forget_file(run: Run, asset_id: str, revision: str | None) -> None:
    """Take one file out of the files' index, by its key: under one set, or every set."""
    if revision is None:
        keys = run(_FILE_KEY_OF, (asset_id,))
    else:
        keys = run(_FILE_KEY_OF_SET, (asset_id, revision))
    for row in keys:
        run(_FORGET_FILE, (int(row[0]),))
        run(_FORGET_FILE_KEY, (int(row[0]),))


def _forget_in(run: Run, asset_id: str, revision: str | None = None) -> None:
    """Everything held about one file, inside the caller's write: under one set's revision, or
    with None under every set, as for a file that has left the library."""
    if revision is None:
        rows = run(_FRAMES_KEYED, (asset_id,))
    else:
        rows = run(_FRAMES_KEYED_OF, (asset_id, revision))
    for row in rows:
        for forget in (_CLEAR_FRAME, _FORGET_FRAME_VECTOR, _FORGET_FRAME_KEY):
            run(forget, (int(row[0]),))
    if revision is None:
        run(_FORGET_POOLED, (asset_id,))
    else:
        run(_FORGET_POOLED_OF_SET, (asset_id, revision))
    _forget_file(run, asset_id, revision)


def _keep_file(run: Run, asset_id: str, revision: str, pooled: bytes) -> int:
    """One file's pooled description, kept and put in the files' index in the caller's write;
    returns its key there."""
    run(_KEEP_POOLED, (asset_id, revision, pooled))
    _forget_file(run, asset_id, revision)
    run(_INSERT_FILE, (revision, pooled))
    file = _key_given(run)
    run(_KEEP_FILE_KEY, (file, asset_id, revision))
    return file


def _key_given(run: Run) -> int:
    """The key the insert just before was given."""
    return int(run(_KEY_GIVEN, ())[0][0])


def replace_in(run: Run, one: Description) -> Keyed:
    """One file's rows under its revision, in place of what was held, inside the caller's write;
    `VectorStore.landed` is told once it has committed."""
    _forget_in(run, one.asset_id, one.revision)
    keys: list[int] = []
    for at_ms, packed in one.frames:
        run(_INSERT, (one.revision, one.asset_id, at_ms, packed))
        frame = _key_given(run)
        run(_KEEP_FRAME_KEY, (frame, one.asset_id, one.revision))
        run(_KEEP_FRAME_VECTOR, (frame, one.asset_id, one.revision, at_ms, packed))
        keys.append(frame)
    file = _keep_file(run, one.asset_id, one.revision, one.pooled) if one.pooled else 0
    return Keyed(one, file, tuple(keys))


class VectorStore:
    """The nearest-neighbour index over frame descriptions, safe without the extension."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self._ready = False
        self._kept = kept_for(database)
        self._frames = frames_kept_for(database)
        self._frames.filled = frame_vectors_filled

    @property
    def database(self) -> Database:
        """Where the index is, for the pass's own writes (`writing`)."""
        return self._database

    def keep_within(self, total_ram_bytes: int | None) -> None:
        """How much memory this machine has, which sizes the copies searches rank in memory."""
        self._kept.allowance.keep_within(total_ram_bytes)

    async def start_copies(self, revision: str) -> None:
        """Begin reading the copies searches rank in memory, where `revision` described anything."""
        if not self.available or not await self.built():
            return
        found = await self._database.fetch_one(_COUNTED_FRAMES, (revision,))
        if found is None or not found["frames"]:
            return
        # The frames first: theirs is the slower table, and the allowance gives them room first.
        self._frames.start(self._database, revision)
        self._kept.start(self._database, revision)

    def stop_on_close(self, task: asyncio.Task[None]) -> None:
        """Hold `task` until it ends or the database closes, which stops it."""
        self._database.stop_on_close(task)

    @property
    def available(self) -> bool:
        """Whether the extension loaded when the database was opened; settled at boot."""
        return EXTENSION in self._database.extensions

    def require(self) -> None:
        """Raise unless the store can be used, with the reason a person needs to act on it."""
        if not self.available:
            raise VectorStoreUnavailable(
                "Smart Search can't run on the computer running Sift, because the SQLite there "
                "can't load an add-on Smart Search needs. Everything else in Sift works without "
                "it."
            )

    async def ensure_ready(self) -> None:
        """Make the table before the first write, never from a read, so a search never builds it."""
        self.require()
        if self._ready or await self.built():
            return
        async with self._database.write() as connection:
            await connection.execute(_CREATE)
            await connection.execute(_CREATE_FILES)
        self._ready = True

    async def built(self) -> bool:
        """Whether the table exists yet, asked without making one; cached once true."""
        if self._ready:
            return True
        if await self._database.fetch_one(_EXISTS) is None:
            return False
        self._ready = True
        return True

    async def put(
        self, asset_id: str, frames: Sequence[tuple[int, Sequence[float]]], *, revision: str
    ) -> None:
        """Replace what one file holds under `revision` with these frames, in one transaction;
        what another set holds for it stays. A pass hands its files to `writing` instead."""
        await self.ensure_ready()
        one = description(asset_id, frames, revision=revision)
        async with self._database.write() as connection:
            shown = await who_may_see_these_files(connection, [asset_id])
            keyed = await in_one_trip(connection, lambda run: replace_in(run, one))
        self.landed(shown, [keyed])

    def landed(self, shown: Audience, written: Sequence[Keyed]) -> None:
        """Told after the commit: a ranking taken while the write was open is kept under the old
        count. `shown` is everybody shown any of the files."""
        _moved(shown)
        for one in written:
            asset_id, revision = one.of.asset_id, one.of.revision
            held = [
                (key, at_ms, packed)
                for key, (at_ms, packed) in zip(one.frames, one.of.frames, strict=True)
            ]
            self._frames.noted(asset_id, revision, held)
            self._kept.noted(asset_id, revision, one.file, one.of.pooled)

    async def forget(self, asset_id: str) -> None:
        """Drop everything held about one file. Safe when there is nothing."""
        if not self.available or not await self.built():
            return
        async with self._database.write() as connection:
            shown = await who_may_see_these_files(connection, [asset_id])
            await in_one_trip(connection, lambda run: _forget_in(run, asset_id))
        _moved(shown)
        self._kept.forgotten(asset_id)
        self._frames.forgotten(asset_id)

    async def nearest(
        self,
        vector: Sequence[float],
        *,
        revision: str,
        limit: int,
        asker: Viewer | None = None,
    ) -> list[Neighbour]:
        """The closest frames, one per file, among `revision`'s and `asker`'s only."""
        self.require()
        if not await self.built():
            # Nothing has been described yet, so there is nothing near anything. An empty answer,
            # not a table brought into existence by somebody searching.
            return []
        wanted = min(limit * OVERSAMPLE, K_LIMIT)
        among = None if asker is None else await ranked_among(self._database, asker)
        rows = await self._frames.nearest(
            self._database,
            vector,
            revision=revision,
            frames=wanted,
            among=None if among is None else partial(self._seen_by, among),
            shown=await self._shown(among),
            scoped=_scoped(asker),
        )
        if rows is None:
            rows = await self._nearest_frames_by_table(vector, revision, wanted, among)

        best: dict[str, Neighbour] = {}
        for asset_id, at_ms, distance in rows:
            if asset_id in best:
                # Rows arrive nearest first, so the first sighting of a file is its closest frame.
                continue
            best[asset_id] = Neighbour(asset_id=asset_id, at_ms=at_ms, distance=distance)
            if len(best) == limit:
                break
        return list(best.values())

    async def _nearest_frames_by_table(
        self,
        vector: Sequence[float],
        revision: str,
        wanted: int,
        among: Mapping[str, object] | None,
    ) -> list[tuple[str, int, float]]:
        """The same ranking read through the vector table, while the copy is not whole."""
        if among is None:
            rows = await self._database.fetch_all(_NEAREST, (_pack(vector), wanted, revision))
        else:
            asked = {"vector": _pack(vector), "k": wanted, "revision": revision, **among}
            rows = await self._database.fetch_all(_NEAREST_AMONG, asked)
        return [(str(row["asset_id"]), int(row["at_ms"]), float(row["distance"])) for row in rows]

    async def nearest_files(
        self,
        vector: Sequence[float],
        *,
        revision: str,
        limit: int,
        asker: Viewer | None = None,
    ) -> tuple[tuple[str, float], ...]:
        """The files whose whole description sits nearest these numbers, among `asker`'s files."""
        self.require()
        if not await self.built():
            return ()
        asked = {"vector": _pack(vector), "k": min(limit, K_LIMIT), "revision": revision}
        among = None if asker is None else await ranked_among(self._database, asker)
        kept = await self._kept.nearest(
            self._database,
            vector,
            revision=revision,
            limit=min(limit, K_LIMIT),
            among=None if among is None else partial(self._seen_by, among),
            shown=await self._shown(among),
            scoped=_scoped(asker),
        )
        if kept is not None:
            return kept
        if among is None:
            rows = await self._database.fetch_all(_NEAREST_FILES, asked)
        else:
            rows = await self._database.fetch_all(_NEAREST_FILES_AMONG, {**asked, **among})
        return tuple((str(row["asset_id"]), float(row["distance"])) for row in rows)

    async def _shown(self, among: Mapping[str, object] | None) -> int | None:
        """How many files the viewer `among` binds may see; None where every file may be, or
        where none are counted yet (a share just given is counted a moment after)."""
        if among is None:
            return None
        row = await self._database.fetch_one(_SHOWN, among)
        shown = 0 if row is None else int(row["shown"])
        return shown or None

    async def _seen_by(self, among: Mapping[str, object], asset_ids: list[str] | None) -> set[str]:
        """Which of these files the viewer `among` binds may see; with None, all of them."""
        if asset_ids is None:
            rows = await self._database.fetch_all(VIEWER_FILES, among)
        else:
            asked = {**among, "ids": json.dumps(asset_ids)}
            rows = await self._database.fetch_all(_SEEN_AMONG, asked)
        return {str(row["asset_id"]) for row in rows}

    async def describes(self, asset_id: str, *, revision: str) -> list[float]:
        """One set of numbers for a whole file, or empty; pooled, else from its frames once."""
        if not self.available or not await self.built():
            return []
        held = await self._database.fetch_one(_READ_POOLED, (asset_id, revision))
        if held is not None:
            return list(_unpack(held["pooled"]))
        rows = await self._database.fetch_all(_FRAMES_OF, (asset_id, revision))
        if not rows:
            return []
        pooled = _pooled([_unpack(row["embedding"]) for row in rows])
        if pooled:
            packed = _pack(pooled)
            async with self._database.write() as connection:
                shown = await who_may_see_these_files(connection, [asset_id])
                file = await in_one_trip(
                    connection, lambda run: _keep_file(run, asset_id, revision, packed)
                )
            _moved(shown)
            self._kept.noted(asset_id, revision, file, packed)
        return pooled

    async def describes_many(
        self, asset_ids: Sequence[str], *, revision: str
    ) -> dict[str, list[float]]:
        """Many files' descriptions in one read, keyed by file; a file with none is absent."""
        if not asset_ids or not self.available or not await self.built():
            return {}
        wanted = sorted(set(asset_ids))
        asked, values = in_clause(_READ_POOLED_MANY, wanted)
        found = {
            str(row["asset_id"]): list(_unpack(row["pooled"]))
            for row in await self._database.fetch_all(asked, [revision, *values])
        }
        asked, values = in_clause(_DESCRIBED_MANY, wanted)
        for row in await self._database.fetch_all(asked, [revision, *values]):
            asset_id = str(row["asset_id"])
            if asset_id not in found:
                pooled = await self.describes(asset_id, revision=revision)
                if pooled:
                    found[asset_id] = pooled
        return found

    async def count(self) -> int:
        """How many frames are described. Zero when the store cannot be used at all."""
        if not self.available:
            return 0
        row = await self._database.fetch_one(_COUNT)
        return int(row["total"]) if row is not None else 0

    async def counted(self, revision: str) -> tuple[int, int]:
        """How many frames and files one set holds, from the kept counts."""
        row = await self._database.fetch_one(_COUNTED_BOTH, (revision,))
        return (0, 0) if row is None else (int(row["frames"]), int(row["files"]))

    async def held_ids(self) -> list[str]:
        """The files held with no record, among them every file that has left. See
        `_UNRECORDED_IDS`."""
        if not self.available:
            return []
        rows = await self._database.fetch_all(_UNRECORDED_IDS)
        return [str(row["asset_id"]) for row in rows]

    async def prune(self, gone: Sequence[str]) -> int:
        """Drop the vectors of these files, which the caller found gone; returns how many files."""
        if not gone or not self.available or not await self.built():
            return 0
        left = list(gone)

        def some(run: Run) -> None:
            began = time.monotonic()
            # The frames, pooled reading and keys go together: no foreign key reaches any.
            _forget_in(run, left.pop())
            while left and time.monotonic() - began < PRUNE_SECONDS:
                _forget_in(run, left.pop())

        while left:
            async with self._database.write() as connection:
                await in_one_trip(connection, some)
            await asyncio.sleep(0)
        # Files already gone: whoever was shown one was told as it went.
        _moved(NOBODY)
        for asset_id in gone:
            self._kept.forgotten(asset_id)
            self._frames.forgotten(asset_id)
        log.info("semantic.index.pruned", files=len(gone))
        return len(gone)

    async def clear(self) -> None:
        """Throw the whole index away, pooled rows included; switching off does not do this."""
        if not self.available or not await self.built():
            return
        async with self._database.write() as connection:
            # Nothing is left to copy into the plain table, and a fill under way stops here.
            await connection.execute(_PAID)
        await self._delete_in_batches(_CLEAR_POOLED)
        await self._forget_in_batches(_SOME_FILES, _FORGET_FILE)
        await self._forget_in_batches(_SOME_FRAMES, _CLEAR_FRAME)
        await self._delete_in_batches(_CLEAR_FRAME_VECTORS)
        # Settings > Smart Search draws the index's size; told now, every batch committed.
        announce_now(EVERY_ADMIN, About.SETTINGS)
        for clear_keys in _CLEAR_KEYS:
            await self._delete_in_batches(clear_keys)
        _moved()
        self._kept.reset()
        self._frames.reset()
        log.info("semantic.index.cleared")

    async def _delete_in_batches(self, statement: str) -> None:
        """A bounded delete at a time, the loop between each, until none is left."""
        while True:
            async with self._database.write() as connection:
                cursor = await connection.execute(statement, (CLEAR_BATCH,))
            if not cursor.rowcount:
                return
            await asyncio.sleep(0)

    async def _forget_in_batches(self, some: str, forget: str) -> None:
        """A batch of rowids read, then forgotten one by one, until none is left."""
        while True:
            async with self._database.write() as connection:
                rows = list(await connection.execute_fetchall(some, (CLEAR_BATCH,)))
                await connection.executemany(forget, [(int(row[0]),) for row in rows])
            if not rows:
                return
            await asyncio.sleep(0)

    async def revisions_held(self) -> dict[str, int]:
        """Which models' numbers are in the index, and how many frames each has."""
        if not self.available or not await self.built():
            return {}
        # A whole-table read, so it goes through the sweep block rather than the ordinary pool.
        async with self._database.sweep("revisions held") as connection:
            rows = await connection.execute_fetchall(_REVISIONS_HELD, ())
        return {str(row["revision"]): int(row["total"]) for row in rows}

    async def clear_revision(self, revision: str, *, written: Written | None = None) -> int:
        """Drop every number one set holds, a batch a write, the other set's never read; returns
        how many frames. A search reads one set only, so none sees the set half gone. `written`
        is told how long each write held the writer."""
        if not self.available or not await self.built():
            return 0
        frames = 0
        while True:
            async with self._database.write() as connection:
                began = time.monotonic()
                keyed = [
                    (int(row[0]),)
                    for row in await connection.execute_fetchall(
                        _SOME_FRAMES_OF, (revision, CLEAR_SET_BATCH)
                    )
                ]
                await connection.executemany(_CLEAR_FRAME, keyed)
                await connection.executemany(_FORGET_FRAME_VECTOR, keyed)
                await connection.executemany(_FORGET_FRAME_KEY, keyed)
                held = time.monotonic() - began
            if written is not None:
                written(held)
            frames += len(keyed)
            if not keyed:
                break
            await asyncio.sleep(0)
        while True:
            async with self._database.write() as connection:
                began = time.monotonic()
                files = list(
                    await connection.execute_fetchall(_SOME_FILES_OF, (revision, CLEAR_SET_BATCH))
                )
                await connection.executemany(_FORGET_FILE, [(int(row[0]),) for row in files])
                await connection.executemany(
                    _FORGET_POOLED_OF_SET, [(str(row[1]), revision) for row in files]
                )
                await connection.executemany(_FORGET_FILE_KEY, [(int(row[0]),) for row in files])
                held = time.monotonic() - began
            if written is not None:
                written(held)
            if not files:
                break
            await asyncio.sleep(0)
        # Pooled rows with no file key (a file whose frames pooled to nothing) are rare: looked
        # for by a read, removed a batch a write only where there are any.
        while await self._database.fetch_one(_ANY_POOLED_OF, (revision,)) is not None:
            async with self._database.write() as connection:
                await connection.execute(_SOME_POOLED_OF, (revision, CLEAR_SET_BATCH))
            await asyncio.sleep(0)
        _moved()
        log.info("semantic.index.cleared_set", revision=revision, frames=frames)
        return frames


# --- bringing an index made before the keys forward ---------------------------------------------

_HOLDS_FRAMES = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'semantic_frames'"
_ADD_ON_HERE = "SELECT 1 FROM pragma_function_list WHERE name = 'vec_version'"
_DESCRIBE_AGAIN = "DELETE FROM semantic_indexed"
_KEY_EVERY_FRAME = (
    "INSERT INTO semantic_frame_keys (frame, asset_id, revision)"
    " SELECT rowid, asset_id, revision FROM semantic_frames"
)
# In frame order, so one file's frames arrive together.
_KEYS_AFTER = (
    "SELECT frame, asset_id, revision FROM semantic_frame_keys"
    " WHERE frame > ? ORDER BY frame LIMIT ?"
)
_ONE_FRAME = "SELECT embedding FROM semantic_frames WHERE rowid = ?"

# The add-on's own storage, read by chunk where the layout is known and agrees with the table.
_LAYOUT = (
    "SELECT"
    " (SELECT COUNT(*) FROM pragma_table_info('semantic_frames_rowids')"
    "  WHERE name IN ('chunk_id', 'chunk_offset')) = 2"
    " AND (SELECT COUNT(*) FROM pragma_table_info('semantic_frames_vector_chunks00')"
    "  WHERE name = 'vectors') = 1"
)
_SLOTS = (
    "SELECT rowid, chunk_id, chunk_offset FROM semantic_frames_rowids WHERE rowid BETWEEN ? AND ?"
)
_CHUNK = "SELECT vectors FROM semantic_frames_vector_chunks00 WHERE rowid = ?"
# The moments: the add-on keeps `at_ms`, its second plain column, as eight bytes per slot.
_MOMENTS_LAYOUT = (
    "SELECT COUNT(*) FROM pragma_table_info('semantic_frames_metadatachunks01') WHERE name = 'data'"
)
_MOMENT_CHUNK = "SELECT data FROM semantic_frames_metadatachunks01 WHERE rowid = ?"
_ONE_MOMENT = "SELECT at_ms FROM semantic_frames WHERE rowid = ?"
_POOLED_OF = "SELECT asset_id, revision, pooled FROM semantic_pooled WHERE asset_id IN (?*)"
_LAST_FILE = "SELECT COALESCE(MAX(file), 0) FROM semantic_file_keys"
_INSERT_FILE_AT = "INSERT INTO semantic_files(rowid, revision, embedding) VALUES (?, ?, ?)"
# Files whose frames are not one run of keys.
_SPLIT_FILES = (
    "SELECT asset_id, revision FROM semantic_frame_keys k GROUP BY asset_id, revision"
    " HAVING COUNT(*) != (SELECT COUNT(*) FROM semantic_frame_keys r"
    " WHERE r.frame BETWEEN MIN(k.frame) AND MAX(k.frame))"
)
_FRAMES_OF_FILE = (
    "SELECT frame FROM semantic_frame_keys WHERE asset_id = ? AND revision = ? ORDER BY frame"
)
INDEX_BATCH = 5000


class _Frames:
    """Frames read by key for the step below, a chunk at a time where the layout allows."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection
        self._chunked = False
        self._timed = False
        self._slots: dict[int, tuple[int, int]] = {}
        self._chunk: tuple[int, bytes] | None = None
        self._moments: tuple[int, bytes] | None = None

    async def settle(self, sample: int) -> None:
        """Read by chunk only where the layout is known and agrees with the table on `sample`."""
        (row,) = await self._connection.execute_fetchall(_LAYOUT, ())
        if not row[0]:
            return
        by_table = await self.read([sample])
        self._chunked = True
        await self.between(sample, sample)
        self._chunked = await self.read([sample]) == by_table
        ((laid,),) = await self._connection.execute_fetchall(_MOMENTS_LAYOUT, ())
        by_row = await self.moments([sample])
        self._timed = self._chunked and bool(laid)
        self._timed = self._timed and await self.moments([sample]) == by_row

    async def between(self, first: int, last: int) -> None:
        """Where the frames keyed `first` to `last` sit, read in one statement."""
        if self._chunked:
            rows = await self._connection.execute_fetchall(_SLOTS, (first, last))
            self._slots = {int(row[0]): (int(row[1]), int(row[2])) for row in rows}

    async def read(self, frames: Sequence[int]) -> list[bytes]:
        found: list[bytes] = []
        width = DIMENSION * 4
        for frame in frames:
            if not self._chunked:
                rows = await self._connection.execute_fetchall(_ONE_FRAME, (frame,))
                found.extend(bytes(row[0]) for row in rows)
                continue
            chunk, slot = self._slots[frame]
            if self._chunk is None or self._chunk[0] != chunk:
                (held,) = await self._connection.execute_fetchall(_CHUNK, (chunk,))
                self._chunk = (chunk, bytes(held[0]))
            found.append(self._chunk[1][slot * width : (slot + 1) * width])
        return found

    async def moments(self, frames: Sequence[int]) -> list[int]:
        """When in its file each of these frames was taken."""
        found: list[int] = []
        for frame in frames:
            if not self._timed:
                ((at_ms,),) = await self._connection.execute_fetchall(_ONE_MOMENT, (frame,))
                found.append(int(at_ms))
                continue
            chunk, slot = self._slots[frame]
            if self._moments is None or self._moments[0] != chunk:
                (held,) = await self._connection.execute_fetchall(_MOMENT_CHUNK, (chunk,))
                self._moments = (chunk, bytes(held[0]))
            found.append(
                int.from_bytes(self._moments[1][slot * 8 : slot * 8 + 8], "little", signed=True)
            )
        return found


# --- the plain copy of every frame's numbers, filled after the step that adds it ----------------

_OWED = "SELECT after, upto FROM semantic_frame_vectors_owed"
_OWED_KEYS = (
    "SELECT frame, asset_id, revision FROM semantic_frame_keys"
    " WHERE frame > ? AND frame <= ? ORDER BY frame LIMIT ?"
)
_FILL_FRAME_VECTOR = _KEEP_FRAME_VECTOR + " ON CONFLICT(frame) DO NOTHING"
_FILLED_TO = "UPDATE semantic_frame_vectors_owed SET after = ?"
_PAID = "DELETE FROM semantic_frame_vectors_owed"

#: Frames copied per write; each write gives the writer back before the next.
FILL_BATCH = 500

#: Databases whose plain copy is known whole, so the question costs nothing once answered.
_FILLED: weakref.WeakSet[Database] = weakref.WeakSet()


async def frame_vectors_filled(database: Database) -> bool:
    """Whether every frame's numbers are in the plain table, copying what is owed first, a batch a
    write, in key order. Read and written in one transaction, so a frame forgotten meanwhile is
    never copied back. Run in the background by the frames' copy, never by a step or a boot."""
    if database in _FILLED:
        return True
    if await database.fetch_one(_OWED) is None:
        _FILLED.add(database)
        return True
    copied = 0
    began = time.monotonic()
    while True:
        async with database.write() as connection:
            keys = [
                row
                for after, upto in await connection.execute_fetchall(_OWED, ())
                for row in await connection.execute_fetchall(_OWED_KEYS, (after, upto, FILL_BATCH))
            ]
            # Nothing left, or nothing owed any more (a clear settles it): paid.
            if not keys:
                await connection.execute(_PAID)
                break
            frames = _Frames(connection)
            await frames.settle(int(keys[0][0]))
            numbers = [int(row[0]) for row in keys]
            await frames.between(numbers[0], numbers[-1])
            vectors = await frames.read(numbers)
            moments = await frames.moments(numbers)
            await connection.executemany(
                # nosemgrep: sift-no-string-built-sql (two constants)
                _FILL_FRAME_VECTOR,
                [
                    (frame, str(row[1]), str(row[2]), at_ms, vector)
                    for frame, row, at_ms, vector in zip(
                        numbers, keys, moments, vectors, strict=True
                    )
                ],
            )
            await connection.execute(_FILLED_TO, (numbers[-1],))
            copied += len(numbers)
        await asyncio.sleep(0)
    log.info(
        "semantic.frame_vectors.filled",
        frames=copied,
        seconds=round(time.monotonic() - began, 1),
    )
    _FILLED.add(database)
    return True


async def index_files(connection: Connection) -> None:
    """Key every frame by its file and fill the files' index, for the step adding the keys."""
    if not await connection.execute_fetchall(_HOLDS_FRAMES, ()):
        return
    if not await connection.execute_fetchall(_ADD_ON_HERE, ()):
        await connection.execute(_DESCRIBE_AGAIN)
        return
    await connection.execute(_CREATE_FILES)
    await connection.execute(_KEY_EVERY_FRAME)
    split = {
        (str(row[0]), str(row[1])) for row in await connection.execute_fetchall(_SPLIT_FILES, ())
    }
    frames = _Frames(connection)
    files: list[tuple[str, str, list[int]]] = []
    after = 0
    while rows := list(await connection.execute_fetchall(_KEYS_AFTER, (after, INDEX_BATCH))):
        if after == 0:
            await frames.settle(int(rows[0][0]))
        for row in rows:
            frame, asset_id, revision = int(row[0]), str(row[1]), str(row[2])
            if (asset_id, revision) in split:
                continue
            if files and files[-1][:2] == (asset_id, revision):
                files[-1][2].append(frame)
            else:
                files.append((asset_id, revision, [frame]))
        after = int(rows[-1][0])
        # The last file's frames may go on in the next batch.
        await _index_many(connection, frames, files[:-1])
        files = files[-1:]
    await _index_many(connection, frames, files)
    for asset_id, revision in sorted(split):
        keys = await connection.execute_fetchall(_FRAMES_OF_FILE, (asset_id, revision))
        await _index_many(connection, frames, [(asset_id, revision, [int(row[0]) for row in keys])])


async def _index_many(
    connection: Connection, frames: _Frames, files: Sequence[tuple[str, str, list[int]]]
) -> None:
    if not files:
        return
    await frames.between(files[0][2][0], files[-1][2][-1])
    asked, values = in_clause(_POOLED_OF, sorted({asset_id for asset_id, _, _ in files}))
    held = {
        (str(row[0]), str(row[1])): bytes(row[2])
        for row in await connection.execute_fetchall(asked, values)
    }
    ((last,),) = await connection.execute_fetchall(_LAST_FILE, ())
    pooled_rows: list[tuple[str, str, bytes]] = []
    file_rows: list[tuple[int, str, bytes]] = []
    key_rows: list[tuple[int, str, str]] = []
    for asset_id, revision, keys in files:
        pooled = held.get((asset_id, revision))
        if pooled is None:
            raw = b"".join(await frames.read(keys))
            made = _pooled(np.frombuffer(raw, dtype=np.float32).reshape(-1, DIMENSION))
            if not made:
                continue
            pooled = _pack(made)
            pooled_rows.append((asset_id, revision, pooled))
        last += 1
        file_rows.append((last, revision, pooled))
        key_rows.append((last, asset_id, revision))
    await connection.executemany(_KEEP_POOLED, pooled_rows)
    await connection.executemany(_INSERT_FILE_AT, file_rows)
    await connection.executemany(_KEEP_FILE_KEY, key_rows)


STORE: Part[VectorStore] = Part("semantic_store")


# --- what the end of an asset takes out of here ------------------------------------------------


class _ForgetFromVectors:
    """Clearing deleted files out of the vector index, which nothing cascades into."""

    name = "vector-index"

    #: The vectors, their pooled reading and their keys; `semantic_indexed` has a real foreign key.
    tables = (
        "semantic_frames",
        "semantic_pooled",
        "semantic_frame_keys",
        "semantic_file_keys",
        "semantic_frame_vectors",
    )

    def __init__(self, database: Database) -> None:
        self._database = database

    async def forget(self, asset_ids: Sequence[str]) -> int:
        return await VectorStore(self._database).prune(list(asset_ids))


register_forgetting(_ForgetFromVectors.name, _ForgetFromVectors.tables, _ForgetFromVectors)
