# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.log import get_logger
from sift.kernel.ml.weights import WeightError
from sift.kernel.tidy import Leftovers, Resources, existing_asset_ids, register_tidying
from sift.slices.semantic.records import Records
from sift.slices.semantic.store import VectorStore, Written

log = get_logger(__name__)


class OrphanedDescriptions:
    name = "orphaned-descriptions"
    costly = False
    title = "Smart Search data for files you removed"
    noun = "description"
    nouns = "descriptions"
    detail = "Delete Smart Search data for files that aren't in your library anymore."
    lost = "This doesn't affect the files in your library."

    def __init__(self, resources: Resources) -> None:
        self._store = VectorStore(resources.database)
        self._resources = resources

    async def _gone(self) -> list[str]:
        held = await self._store.held_ids()
        if not held:
            return []
        alive = await existing_asset_ids(self._resources, held)
        return [asset_id for asset_id in held if asset_id not in alive]

    async def survey(self) -> Leftovers:
        gone = await self._gone()
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=len(gone),
            frees_bytes=None,
        )

    async def run(self) -> int:
        removed = await self._store.prune(await self._gone())
        log.info("semantic.tidy.orphaned_descriptions", removed=removed)
        return removed


class SupersededDescriptions:
    name = "superseded-descriptions"
    costly = False
    title = "Smart Search data from an old model"
    noun = "description"
    nouns = "descriptions"
    detail = "Delete Smart Search data from a model you don't use anymore."
    lost = "If you go back to that model, Sift needs to process your whole library again."

    def __init__(self, resources: Resources) -> None:
        self._store = VectorStore(resources.database)
        self._records = Records(resources.database)
        self._preferences = resources.preferences

    async def _kept(self) -> tuple[str, ...] | None:
        if self._preferences is None:
            return None
        try:
            return (await self._records.library_set()).kept
        except WeightError:  # pragma: no cover
            log.warning("semantic.tidy.unknown_model")
            return None

    async def survey(self) -> Leftovers:
        kept = await self._kept()
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=None if kept is None else await self._records.described_by_others(kept),
            frees_bytes=None,
        )

    async def run(self) -> int:
        kept = await self._kept()
        if kept is None:
            return 0
        files = await self._records.described_by_others(kept)
        frames = await clear_other_sets(self._store, self._records, kept)
        log.info("semantic.tidy.superseded_descriptions", files=files, frames=frames)
        return files


async def clear_other_sets(
    store: VectorStore, records: Records, kept: Sequence[str], written: Written | None = None
) -> int:
    frames = 0
    for revision in await records.revisions_held():
        if revision in kept:
            continue
        frames += await store.clear_revision(revision, written=written)
        await records.forget_revision(revision)
    return frames


def register() -> None:
    register_tidying(OrphanedDescriptions.name, OrphanedDescriptions)
    register_tidying(SupersededDescriptions.name, SupersededDescriptions)
