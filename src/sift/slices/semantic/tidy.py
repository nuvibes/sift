# SPDX-License-Identifier: AGPL-3.0-or-later
"""Descriptions of files no longer in the library, which no foreign key can reach."""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.log import get_logger
from sift.kernel.ml.weights import WeightError
from sift.kernel.tidy import Leftovers, Resources, existing_asset_ids, register_tidying
from sift.slices.semantic.records import Records
from sift.slices.semantic.store import VectorStore, Written

log = get_logger(__name__)


class OrphanedDescriptions:
    """Descriptions held for files that have left the library."""

    name = "orphaned-descriptions"
    costly = False
    title = "Descriptions of files you no longer have"
    noun = "description"
    nouns = "descriptions"
    detail = (
        "What the search-by-meaning index remembers about files that have since left your "
        "library. No search can return these files any more."
    )
    lost = "Everything still in your library keeps its description, so searching is unaffected."

    def __init__(self, resources: Resources) -> None:
        self._store = VectorStore(resources.database)
        self._resources = resources

    async def _gone(self) -> list[str]:
        """Which described files are not in the library any more, asked through the kernel."""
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
            # Rows in a table, not files on disk, so no space is quoted.
            frees_bytes=None,
        )

    async def run(self) -> int:
        removed = await self._store.prune(await self._gone())
        log.info("semantic.tidy.orphaned_descriptions", removed=removed)
        return removed


class SupersededDescriptions:
    """Descriptions from a Smart Search model no longer in use, unreachable by any search."""

    name = "superseded-descriptions"
    costly = False
    title = "Descriptions from a model you no longer use"
    noun = "description"
    nouns = "descriptions"
    detail = (
        "What Smart Search worked out about your files with a model you have since switched away "
        "from. No search reads them, because every search asks the model in use now."
    )
    lost = "Going back to the earlier model would mean describing your whole library with it again."

    def __init__(self, resources: Resources) -> None:
        self._store = VectorStore(resources.database)
        self._records = Records(resources.database)
        self._preferences = resources.preferences

    async def _kept(self) -> tuple[str, ...] | None:
        """The revisions the library reads and writes beside it, or None, which removes nothing."""
        if self._preferences is None:
            return None
        try:
            return (await self._records.library_set()).kept
        except WeightError:  # pragma: no cover - the row names only sets in the catalog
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
            # Rows in a table, not files on disk. See `OrphanedDescriptions`.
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
    """Clear every set's numbers and records but `kept`'s, a batch a write; returns the frames.
    The numbers first: a record outliving its numbers would count a file as described."""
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
