# SPDX-License-Identifier: AGPL-3.0-or-later
"""What removing extra copies reads: the files stored twice a page at a time, and what each copy
of them is, from the tables and from the disk. Nothing here writes."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sift.kernel import storage_memory
from sift.kernel.content import Asset, Location, LocationStatus
from sift.kernel.content.extra_copies import ExtraCopyReads
from sift.kernel.content.identity_paths import check_rel_path
from sift.kernel.db import Database
from sift.kernel.library_write import (
    DELETE_COST,
    LibraryWriteRefused,
    check_may_change,
    deletes_anyway,
)
from sift.slices.dedup.copies_rule import CopyFacts


class Places(Protocol):
    """The part of the content store that says where a file's copies are and what it is."""

    async def locations_of(self, asset_ids: Sequence[str]) -> dict[str, list[Location]]: ...

    async def container_path_of(self, location: Location) -> Path: ...

    async def get(self, asset_id: str) -> Asset | None: ...


@dataclass(frozen=True, slots=True)
class Copy:
    """One copy as the rule judges it, with the row it was judged from."""

    facts: CopyFacts
    location: Location


class CopyReads:
    """The reads behind one pass. Remembers each folder's answers for the pass, never longer."""

    def __init__(self, database: Database, places: Places) -> None:
        self._tables = ExtraCopyReads(database)
        self._places = places
        self._read_only: dict[Path, bool] = {}
        self._storage: dict[Path, str | None] = {}
        self._roots: dict[str, Path] | None = None

    async def page(self, *, after: str, limit: int, since: int | None) -> list[str]:
        """The next files stored twice after `after`; with `since`, only those with a new copy."""
        return await self._tables.page(after=after, limit=limit, since=since)

    async def copies_of(
        self, asset_ids: Sequence[str], *, judge_writes: bool
    ) -> dict[str, list[Copy]]:
        """Every copy of each file, judged. `judge_writes` asks each folder whether it can change,
        which a count does not need: a copy that cannot go is still counted."""
        found = await self._places.locations_of(asset_ids)
        every = [one for copies in found.values() for one in copies]
        sharing = await self._tables.sharing([one.id for one in every])
        anchors = await self._tables.anchoring([one.id for one in every])
        judged: dict[str, list[Copy]] = {}
        for asset_id, copies in found.items():
            judged[asset_id] = [
                await self._judged(one, sharing.get(one.id, ""), one.id in anchors, judge_writes)
                for one in copies
            ]
        return judged

    async def _judged(
        self, location: Location, sharing: str, anchors: bool, judge_writes: bool
    ) -> Copy:
        present = location.status == LocationStatus.PRESENT
        storage: str | None = None
        read_only = False
        if present and not location.inside_an_archive:
            path = await self._joined(location)
            if path is not None:
                storage = await self._storage_of(path.parent)
                read_only = judge_writes and await self._cannot_go(path)
        facts = CopyFacts(
            location_id=location.id,
            root_id=location.root_id,
            rel_path=location.rel_path,
            first_seen_at=location.first_seen_at,
            present=present,
            in_archive=location.inside_an_archive,
            storage=storage,
            read_only=read_only,
            sharing=sharing,
            folder_id=location.folder_id,
            anchors_a_set=anchors,
            changed_at=location.mtime,
        )
        return Copy(facts=facts, location=location)

    async def _joined(self, location: Location) -> Path | None:
        """Where the file is, not resolved: a link is followed only for a copy about to go."""
        if self._roots is None:
            self._roots = await self._tables.roots()
        root = self._roots.get(location.root_id)
        try:
            return None if root is None else root / check_rel_path(location.rel_path)
        except ValueError:
            return None

    async def real_storage(self, copy: Copy) -> tuple[Path, str] | None:
        """The copy's file as the remover reaches it, links followed, and the storage it is really
        on: a link could put it on another disk than the folder it was judged by. None where
        either cannot be said."""
        try:
            real = await self._places.container_path_of(copy.location)
        except (LookupError, ValueError, OSError):
            return None
        storage = await self._storage_of(real.parent)
        return None if storage is None else (real, storage)

    async def _storage_of(self, folder: Path) -> str | None:
        if folder not in self._storage:
            self._storage[folder] = await _storage_of(folder)
        return self._storage[folder]

    async def _cannot_go(self, path: Path) -> bool:
        """Whether a delete would refuse this copy: asked of its folder, then of the file itself."""
        return await self._cannot_change(path.parent) and not await deletes_anyway(path)

    async def _cannot_change(self, folder: Path) -> bool:
        """Whether the write door refuses this folder, asked once per folder in a pass."""
        held = self._read_only.get(folder)
        if held is None:
            try:
                await check_may_change(folder, so=DELETE_COST)
                held = False
            except LibraryWriteRefused:
                held = True
            self._read_only[folder] = held
        return held

    async def asset(self, asset_id: str) -> Asset | None:
        return await self._places.get(asset_id)


async def _storage_of(folder: Path) -> str | None:
    """The storage a folder is on, or None where the system could not say and Sift assumed."""
    key = str(folder)
    await storage_memory.learn(key)
    # An answer the system gave is kept; an assumed one never is, so `known` tells them apart.
    storage = await asyncio.to_thread(storage_memory.storage_of_folder, key)
    return storage.key if storage_memory.known(key) else None
