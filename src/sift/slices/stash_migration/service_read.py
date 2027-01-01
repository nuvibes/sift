# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.jobs import JobQueue, JobState
from sift.kernel.log import get_logger
from sift.kernel.long_paths import drop_scratch, is_file, is_folder, read_bytes
from sift.kernel.paths import PathEscape, confine
from sift.kernel.vocabulary import VIA_STASH_UNATTACHED
from sift.kernel.whole_file import write_json_whole
from sift.slices.stash_migration import reader
from sift.slices.stash_migration.deciding import (
    STASH_CONFIG,
    STASH_DATABASE,
    _database_in,
    _summary_of,
    ran_after,
    said_waiting,
)
from sift.slices.stash_migration.reader import NotAStashDatabase
from sift.slices.stash_migration.service_base import (
    COPY_NAME,
    PLAN_NAME,
    STASH_IMPORT,
    StashBase,
    StashRefused,
)

log = get_logger(__name__)

_UNATTACHED = {
    "people": "SELECT COUNT(*) AS n FROM people WHERE created_by_via = ?",
    "sites": "SELECT COUNT(*) AS n FROM sites WHERE created_by_via = ?",
    "tags": "SELECT COUNT(*) AS n FROM tags WHERE created_by_via = ?",
}


class ReadMixin(StashBase):
    async def _confined(self, chosen: str, what: str = "Stash's blobs folder") -> Path:
        places = [Path(grant.abs_path) for grant in await self._library.grants()]
        places += [Path(root.abs_path) for root in await self._library.roots()]

        def inside() -> Path | None:
            for place in places:
                try:
                    return confine(place, Path(chosen.strip()))
                except PathEscape:
                    continue
            return None

        found = await asyncio.to_thread(inside)
        if found is None:
            raise StashRefused(
                f"Sift doesn't have access to that folder. Choose {what} using Browse the computer"
                " running Sift."
            )
        return found

    async def _chosen(self, chosen: str) -> Path:
        found = await self._confined(chosen, "Stash's database")
        if await asyncio.to_thread(is_folder, found):
            raise StashRefused(
                f"That's a folder. Choose Stash's database file, {STASH_DATABASE}, or its "
                f"{STASH_CONFIG}."
            )
        if not await asyncio.to_thread(is_file, found):
            raise StashRefused("That file doesn't exist. Check the name and try again.")
        if found.name.casefold() != STASH_CONFIG:
            return found
        named = await asyncio.to_thread(_database_in, found.parent)
        if named is None:
            raise StashRefused(
                f"That {STASH_CONFIG} doesn't lead to a Stash database in the same folder. Choose"
                " the database file."
            )
        return named

    async def read(self, chosen: str) -> dict[str, Any]:
        source = await self._chosen(chosen)
        copy = self.folder / COPY_NAME
        try:
            await asyncio.to_thread(reader.copy_in, source, copy)
            summary = await asyncio.to_thread(_summary_of, copy)
        except NotAStashDatabase as refused:
            await asyncio.to_thread(drop_scratch, copy)
            raise StashRefused(str(refused)) from refused
        mapping = await self._proposed(summary.folders)
        plan = {
            "read_at": int(self._clock()),
            "mapping": mapping,
            "source": str(source),
            "blobs_proposed": str(source.parent / "blobs"),
        }
        await asyncio.to_thread(write_json_whole, self.folder / PLAN_NAME, plan)
        log.info("stash.read", version=summary.version, scenes=summary.scenes)
        return {
            "summary": asdict(summary),
            "mapping": mapping,
            "source": plan["source"],
            "waiting": await self._waiting.count(),
            "blobs": plan["blobs_proposed"] if summary.pictures_in_a_folder else None,
            "unattached": await self.unattached(),
        }

    async def _proposed(self, folders: Sequence[reader.TopFolder]) -> dict[str, str]:
        roots = await self._library.roots()
        proposed: dict[str, str] = {}
        for one in folders:
            name = reader.stash_path(one.path).name.casefold()
            for root in roots:
                if name in (root.name.casefold(), Path(root.abs_path).name.casefold()):
                    proposed[one.path] = root.abs_path
                    break
        return proposed

    async def _matched_now(
        self, folders: Sequence[reader.TopFolder], kept: Mapping[str, str]
    ) -> dict[str, str]:
        roots = {root.abs_path for root in await self._library.roots()}
        now = {stash: here for stash, here in kept.items() if here in roots}
        for stash, here in (await self._proposed(folders)).items():
            now.setdefault(stash, here)
        return now

    async def last_read(self, queue: JobQueue | None = None) -> dict[str, Any] | None:
        copy = self.folder / COPY_NAME
        if not await asyncio.to_thread(is_file, copy):
            return None
        try:
            summary = await asyncio.to_thread(_summary_of, copy)
            plan = json.loads(await asyncio.to_thread(read_bytes, self.folder / PLAN_NAME))
        except (NotAStashDatabase, OSError, ValueError):
            return None
        mapping = await self._matched_now(summary.folders, dict(plan.get("mapping") or {}))
        ran = None
        if queue is not None:
            done = await queue.last_finished_runs([STASH_IMPORT], ended_in=(JobState.DONE,))
            ran = ran_after(done.get(STASH_IMPORT), int(plan.get("read_at") or 0))
        blobs = plan.get("blobs") or plan.get("blobs_proposed")
        return {
            "summary": asdict(summary),
            "mapping": mapping,
            "source": plan.get("source"),
            "ran": ran,
            "waiting": await self._waiting.count(),
            "blobs": blobs if summary.pictures_in_a_folder else None,
            "unattached": await self.unattached(),
        }

    async def waiting_page(self, offset: int, limit: int) -> tuple[int, list[dict[str, Any]]]:
        total, rows = await self._waiting.page(offset, limit)
        return total, [said_waiting(one) for one in rows]

    async def ask_to_run(
        self, actor: Viewer, queue: JobQueue, *, pictures: bool = False, blobs: str | None = None
    ) -> str:
        if await self.last_read() is None:
            raise StashRefused("Read a Stash database first.")
        for state in (JobState.QUEUED, JobState.RUNNING):
            waiting = await queue.list(job_type=STASH_IMPORT, state=state, limit=1)
            if waiting.total:
                raise StashRefused("A Stash library is already being imported.")
        await self.choose(pictures=pictures, blobs=blobs)
        return await queue.enqueue(STASH_IMPORT, {}, requested_by=actor.id)

    async def choose(self, *, pictures: bool, blobs: str | None) -> None:
        folder: str | None = None
        if pictures and blobs and blobs.strip():
            found = await self._confined(blobs)
            if not await asyncio.to_thread(is_folder, found):
                raise StashRefused(
                    "That folder doesn't exist. Check the blobs folder and try again."
                )
            folder = str(found)
        plan_path = self.folder / PLAN_NAME
        plan = json.loads(await asyncio.to_thread(read_bytes, plan_path))
        plan["pictures"] = bool(pictures)
        plan["blobs"] = folder
        await asyncio.to_thread(write_json_whole, plan_path, plan)

    async def unattached(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for kind, statement in _UNATTACHED.items():
            row = await self._db.fetch_one(statement, (VIA_STASH_UNATTACHED,))
            counts[kind] = int(row["n"]) if row is not None else 0
        return counts
