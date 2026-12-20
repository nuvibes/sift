# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding the files that look like one, by meaning where indexed, else by near fingerprints."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from sift.kernel.access import Viewer
from sift.kernel.access.ranked import FINGERPRINTS_OF_VIEWER, VIEWER_FILES, ranked_among
from sift.kernel.content import perceptual
from sift.kernel.content.duplicates import DuplicateReads, Fingerprint
from sift.kernel.db import Database
from sift.kernel.log import get_logger
from sift.slices.semantic.kept_files import prints_kept_for

log = get_logger(__name__)

CANDIDATES = 200


class Tier(StrEnum):
    """Which of the two answered, so a screen can say so rather than implying they are the same."""

    LOOKS = "looks"
    MATCHES = "matches"


@dataclass(frozen=True, slots=True)
class Similar:
    """What was found, and which tier found it."""

    tier: Tier
    #: Ordering only: the read that follows decides who may see any of them.
    neighbours: tuple[tuple[str, float], ...]


class SimilarFinder:
    """Answers "what else looks like this", by whichever tier can."""

    def __init__(self, reads: DuplicateReads, database: Database | None) -> None:
        self._reads = reads
        self._database = database

    async def perceptual(
        self, asset_id: str, *, limit: int = CANDIDATES, asker: Viewer | None = None
    ) -> Similar:
        """The cheap tier: the visible files whose stored fingerprints sit nearest this one's.

        Measured against the copy in memory, else the mirror's block indexes, else every
        fingerprint read whole; the same files in the same order whichever answers."""
        # Lazy: a start never asks for a file's Similar.
        from sift.slices.semantic import prints

        binds = await self._binds(asker)
        if binds is False:
            return Similar(tier=Tier.MATCHES, neighbours=())
        database = self._database
        if asker is not None and not asker.is_admin and binds and database is not None:
            return await self._theirs(database, asset_id, limit, binds)
        near = await self._near(asset_id)
        if near is None:
            within = None if binds is None else (FINGERPRINTS_OF_VIEWER, binds)
            fingerprints = await self._reads.fingerprints(within=within)
            found = await asyncio.to_thread(_nearest, fingerprints, asset_id, limit, None)
            return Similar(tier=Tier.MATCHES, neighbours=found)
        ranked = prints.nearest_first(near)
        if binds is None or self._database is None:
            return Similar(tier=Tier.MATCHES, neighbours=tuple(ranked[:limit]))
        seen = await prints.seen_among(self._database, binds, asset_id, ranked, limit)
        return Similar(tier=Tier.MATCHES, neighbours=seen)

    async def _theirs(
        self, database: Database, asset_id: str, limit: int, binds: Mapping[str, object]
    ) -> Similar:
        """Anybody but an admin: ranked among their own files from the start, so a file they may
        not see costs nothing, however near it sits."""
        rows = await database.fetch_all(VIEWER_FILES, binds)
        theirs = frozenset(str(row["asset_id"]) for row in rows)
        if asset_id not in theirs:
            return Similar(tier=Tier.MATCHES, neighbours=())
        near = await prints_kept_for(database).near(database, asset_id, theirs)
        if near is None:
            fingerprints = await self._reads.fingerprints(within=(FINGERPRINTS_OF_VIEWER, binds))
            found = await asyncio.to_thread(_nearest, fingerprints, asset_id, limit, None)
            return Similar(tier=Tier.MATCHES, neighbours=found)
        from sift.slices.semantic import prints

        return Similar(tier=Tier.MATCHES, neighbours=tuple(prints.nearest_first(near)[:limit]))

    async def _near(self, asset_id: str) -> dict[str, float] | None:
        """Every file within the near edge by share, or None where only the whole read can say."""
        from sift.slices.semantic import prints

        if self._database is None:
            return None
        found = await prints_kept_for(self._database).near(self._database, asset_id)
        if found is None:
            found = await prints.PrintsTable(self._database).near(asset_id)
        return found

    async def _binds(self, asker: Viewer | None) -> Mapping[str, object] | Literal[False] | None:
        """What the viewer's files bind; None ranks every file, False ranks none."""
        if asker is None:
            return None
        if self._database is None:
            return False
        return await ranked_among(self._database, asker)


def _nearest(
    fingerprints: Sequence[Fingerprint],
    asset_id: str,
    limit: int,
    among: frozenset[str] | None,
) -> tuple[tuple[str, float], ...]:
    """The files nearest this one among `among`, closest first and at most `limit`."""
    mine = next((one for one in fingerprints if one.asset_id == asset_id), None)
    if mine is None:
        return ()
    found: list[tuple[str, float]] = []
    for other in fingerprints:
        if other.asset_id == asset_id or (among is not None and other.asset_id not in among):
            continue
        apart = _apart(mine, other)
        if apart is None or apart > perceptual.NEAR_SHARE:
            continue
        found.append((other.asset_id, apart))
    found.sort(key=lambda pair: (pair[1], pair[0]))
    return tuple(found[:limit])


def _apart(mine: object, other: object) -> float | None:
    """How far apart two fingerprints are as a share of their bits, or None if not comparable."""
    shares = []
    for field in ("videohash", "phash"):
        first = getattr(mine, field, None)
        second = getattr(other, field, None)
        if not first or not second:
            continue
        share = perceptual.apart(first, second)
        if share is not None:
            shares.append(share)
    return min(shares, default=None)
