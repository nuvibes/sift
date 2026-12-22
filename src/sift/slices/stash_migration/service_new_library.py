# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Stash library brought into a new library beside this one: the library made and given the
matched folders, and the run held until that library's first scan has finished."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path

from sift.kernel.access import Viewer
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import (
    Family,
    JobContext,
    JobHeld,
    JobQueue,
    JobState,
    get_schedule,
    registered_families,
)
from sift.kernel.log import get_logger
from sift.kernel.whole_file import write_json_whole
from sift.slices.stash_migration import reader
from sift.slices.stash_migration.deciding import _inside
from sift.slices.stash_migration.service_base import (
    COPY_NAME,
    FOLDER,
    PLAN_NAME,
    STASH_IMPORT,
    StashRefused,
)
from sift.slices.stash_migration.service_read import ReadMixin

log = get_logger("sift.slices.stash_migration.service")

#: How long the task waits between two looks at a new library's first scan.
SCAN_WAIT_SECONDS = 30.0

#: The Tasks screen's Scan task: the whole-library walk a new library's first scan is.
SCAN_TASK = "scan"

#: What the task says while a new library's first scan runs.
WAITING_FOR_SCAN = "Waiting for this library's first scan to finish."


class NewLibraryMixin(ReadMixin):
    """A run into a library made for it (`StashMigration`)."""

    # --- a new library ---------------------------------------------------------------------------

    async def _wait_for_first_scan(self, context: JobContext, user_id: str) -> None:
        """In a library made for this run, hold the run until its first scan has finished.

        The task is queued in the new library before it is ever opened, so it can be claimed before
        that library holds a single file. Held rather than failed: the wait passes on its own, and a
        hold hands back its attempt. The scan is asked for once, here, since nothing else knows the
        folders are new; it is the Tasks screen's own Scan task."""
        plan_path = self.folder / PLAN_NAME
        plan = json.loads(await asyncio.to_thread(plan_path.read_text, encoding="utf-8"))
        if not plan.get("after_first_scan"):
            return
        scanning = [kind for kind, family in registered_families().items() if family is Family.SCAN]
        for kind in scanning:
            for state in (JobState.QUEUED, JobState.RUNNING):
                if (await context.queue.list(job_type=kind, state=state, limit=1)).total:
                    raise JobHeld(WAITING_FOR_SCAN, retry_in=SCAN_WAIT_SECONDS)
        if not plan.get("scan_asked"):
            task = get_schedule(SCAN_TASK)
            if task is not None and task.job_type is not None:
                await context.queue.enqueue(
                    task.job_type, dict(task.payload), dedupe=True, requested_by=user_id
                )
            plan["scan_asked"] = True
            await asyncio.to_thread(write_json_whole, plan_path, plan)
            raise JobHeld(WAITING_FOR_SCAN, retry_in=SCAN_WAIT_SECONDS)
        plan["after_first_scan"] = False
        await asyncio.to_thread(write_json_whole, plan_path, plan)

    async def bring_into_new(
        self, name: str, actor: Viewer, *, pictures: bool = False, blobs: str | None = None
    ) -> str:
        """Make a library beside this one for the last read, and switch to it. Answers its id.

        Refused before anything is made: nothing read, no folder matched (a new library would have
        nothing to scan), or nothing here that makes libraries. The choice about pictures is kept
        with the read before the read goes with the new library (`choose`)."""
        read = await self.last_read()
        if read is None:
            raise StashRefused("Read a Stash database first.")
        mapping: dict[str, str] = dict(read["mapping"])
        if not mapping:
            raise StashRefused(
                "None of Stash's folders is a folder of this library, so a new library would "
                "have no files. Add the folders first, or choose Import into this library."
            )
        if self.doors is None:
            raise StashRefused("Sift can't create a library from here.")
        await self.choose(pictures=pictures, blobs=blobs)
        roots = {Path(root.abs_path): root.name for root in await self._library.roots()}
        grants = [Path(grant.abs_path) for grant in await self._library.grants()]
        wanted = [(Path(path), roots.get(Path(path), Path(path).name)) for path in mapping.values()]

        async def seed(database: Path, data_dir: Path) -> None:
            await self._seed(database, data_dir, wanted, grants, actor.id)

        return await self.doors.new_library(name, actor, seed)

    async def _seed(
        self,
        database: Path,
        data_dir: Path,
        roots: Sequence[tuple[Path, str]],
        grants: Sequence[Path],
        user_id: str,
    ) -> None:
        """Give a library just made the matched folders, this read, and the queued run.

        The grants that hold those folders go with them, so its folder picker sees what this one's
        did. The report of any earlier run stays behind: it is about this library."""
        target = data_dir / FOLDER
        plan = json.loads(
            await asyncio.to_thread((self.folder / PLAN_NAME).read_text, encoding="utf-8")
        )
        plan["after_first_scan"] = True
        plan.pop("scan_asked", None)
        await asyncio.to_thread(reader.copy_in, self.folder / COPY_NAME, target / COPY_NAME)
        await asyncio.to_thread(write_json_whole, target / PLAN_NAME, plan)
        fresh = Database(database, readers=1)
        await fresh.connect()
        try:
            store = LibraryStore(fresh, self._settings)
            for grant in grants:
                if any(_inside(root, grant) for root, _name in roots):
                    await store.grant(grant)
            for path, root_name in roots:
                await store.create_root(name=root_name, abs_path=path)
            await JobQueue(fresh).enqueue(
                STASH_IMPORT, {}, requested_by=user_id, require_handler=False
            )
        finally:
            await fresh.close()
        log.info("stash.new_library_seeded", folders=len(roots))
