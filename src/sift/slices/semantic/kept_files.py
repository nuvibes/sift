# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every file's whole description held in memory for "like this file", and every frame's for
search by look, each a `kept.Kept` over one database, sharing one allowance."""

from __future__ import annotations

import weakref
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from sift.kernel.db import Database
from sift.slices.semantic.kept import Allowance, Among, Kept

if TYPE_CHECKING:
    from sift.slices.semantic.kept_prints import KeptPrints

_FILES_BATCH = (
    "SELECT fk.file AS key, fk.asset_id AS owner, 0 AS moment, p.pooled AS vector"
    " FROM semantic_file_keys fk JOIN semantic_pooled p"
    " ON p.asset_id = fk.asset_id AND p.revision = fk.revision"
    " WHERE fk.file > ? AND fk.revision = ? ORDER BY fk.file LIMIT ?"
)
_FRAMES_BATCH = (
    "SELECT frame AS key, asset_id AS owner, at_ms AS moment, vector FROM semantic_frame_vectors"
    " WHERE frame > ? AND revision = ? ORDER BY frame LIMIT ?"
)

# The rows a small copy found nearest, read again by key in the order given.
_FILES_AGAIN = (
    "SELECT fk.file AS key, fk.asset_id AS owner, p.pooled AS vector FROM json_each(?) j"
    " CROSS JOIN semantic_file_keys fk ON fk.file = j.value"
    " CROSS JOIN semantic_pooled p ON p.asset_id = fk.asset_id AND p.revision = fk.revision"
    " WHERE fk.revision = ?"
)
_FRAMES_AGAIN = (
    "SELECT v.frame AS key, v.asset_id AS owner, v.vector AS vector FROM json_each(?) j"
    " CROSS JOIN semantic_frame_vectors v ON v.frame = j.value WHERE v.revision = ?"
)


class KeptFiles(Kept):
    """One row per file: its whole description, keyed as the files' index keys it."""

    kind = "files"
    batch = _FILES_BATCH
    again = _FILES_AGAIN

    def noted(self, asset_id: str, revision: str, file: int, pooled: bytes) -> None:
        """One file's description under `revision`, written under `file`; none, empty."""
        rows = ((file, 0, np.frombuffer(pooled, np.float32).copy()),) if pooled else ()
        self._rows_now(asset_id, revision, rows)

    async def nearest(
        self,
        database: Database,
        vector: Sequence[float],
        *,
        revision: str,
        limit: int,
        among: Among | None,
        shown: int | None = None,
        scoped: bool = False,
    ) -> tuple[tuple[str, float], ...] | None:
        """The `limit` files nearest `vector`, among `among`'s; None until the copy is whole."""
        ranked = await self._nearest_rows(
            database, vector, revision=revision, want=limit, among=among, shown=shown, scoped=scoped
        )
        if ranked is None:
            return None
        return tuple((asset_id, distance) for asset_id, _, distance in ranked)


#: Whether every frame is in the plain table, finishing what is owed first; given by the store. The
#: database is passed at the call: a copy holding its own would never be let go.
Filled = Callable[[Database], Awaitable[bool]]


class KeptFrames(Kept):
    """One row per frame, keyed as the frames' index keys it, with the moment it was taken at."""

    kind = "frames"
    batch = _FRAMES_BATCH
    again = _FRAMES_AGAIN

    def __init__(self, allowance: Allowance) -> None:
        super().__init__(allowance)
        self.filled: Filled | None = None

    def noted(self, asset_id: str, revision: str, frames: Sequence[tuple[int, int, bytes]]) -> None:
        """Every frame one file has now under `revision`, as (key, moment, numbers)."""
        self._rows_now(
            asset_id,
            revision,
            tuple(
                (frame, at_ms, np.frombuffer(packed, np.float32).copy())
                for frame, at_ms, packed in frames
            ),
        )

    async def nearest(
        self,
        database: Database,
        vector: Sequence[float],
        *,
        revision: str,
        frames: int,
        among: Among | None,
        shown: int | None = None,
        scoped: bool = False,
    ) -> list[tuple[str, int, float]] | None:
        """The `frames` frames nearest `vector` among `among`'s files, nearest first, as (file,
        moment, distance); None until the copy is whole. `shown`, `scoped`: see `_nearest_rows`."""
        return await self._nearest_rows(
            database,
            vector,
            revision=revision,
            want=frames,
            among=among,
            shown=shown,
            scoped=scoped,
        )

    async def _ready_to_read(self, database: Database) -> bool:
        return self.filled is not None and await self.filled(database)


@dataclass(slots=True)
class _Copies:
    allowance: Allowance = field(default_factory=Allowance)
    files: KeptFiles | None = None
    frames: KeptFrames | None = None
    prints: KeptPrints | None = None


_KEPT: weakref.WeakKeyDictionary[Database, _Copies] = weakref.WeakKeyDictionary()


def _copies(database: Database) -> _Copies:
    copies = _KEPT.get(database)
    if copies is None:
        copies = _KEPT[database] = _Copies()
    return copies


def kept_for(database: Database) -> KeptFiles:
    """The one files' copy for this database, made on first use."""
    copies = _copies(database)
    if copies.files is None:
        copies.files = KeptFiles(copies.allowance)
    return copies.files


def frames_kept_for(database: Database) -> KeptFrames:
    """The one frames' copy for this database, made on first use."""
    copies = _copies(database)
    if copies.frames is None:
        copies.frames = KeptFrames(copies.allowance)
    return copies.frames


def prints_kept_for(database: Database) -> KeptPrints:
    """The one copy of the hashes a file's Similar compares, made on first use."""
    # Lazy: a start never needs it, and the first Similar asked makes it.
    from sift.slices.semantic.kept_prints import KeptPrints

    copies = _copies(database)
    if copies.prints is None:
        copies.prints = KeptPrints(copies.allowance)
    return copies.prints
