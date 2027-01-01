# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, UserStateStore
from sift.kernel.db import Database
from sift.kernel.enrichment import Enricher, Naming
from sift.kernel.refused import Answered
from sift.kernel.seams import PhotoSetSeam
from sift.kernel.whole_file import write_json_whole
from sift.slices.stash_migration.ports import StashDoors
from sift.slices.stash_migration.waiting import WaitingStore

STASH_IMPORT = "stash_import"

STASH_ARRIVED = "stash_arrived"

FOLDER = "stash"
COPY_NAME = "stash.sqlite"
PLAN_NAME = "plan.json"
REPORT_NAME = "report.json"

MOMENT_MS = 20_000

MOMENT_TAG = "From a Stash marker"

SOURCE = "stash"


class StashRefused(Answered):
    status = 409

    def __init__(self, message: str, *, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


class StashBase:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        library: LibraryStore,
        enricher: Enricher,
        naming: Naming,
        user_state: UserStateStore,
        photo_sets: PhotoSetSeam | None = None,
        *,
        content: ContentStore,
        doors: StashDoors | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._content = content
        self.doors = doors
        self._db = database
        self._settings = settings
        self._library = library
        self._enricher = enricher
        self._naming = naming
        self._user_state = user_state
        self._photo_sets = photo_sets
        self._clock = clock
        self._waiting = WaitingStore(database)

    @property
    def folder(self) -> Path:
        return self._settings.data_dir / FOLDER


CHECKPOINT_NAME = "links-done.json"

EVERY = 50

SECONDS = 10.0


class Checkpoint:
    def __init__(self, folder: Path, read_at: int) -> None:
        self._path = folder / CHECKPOINT_NAME
        self._read_at = read_at
        self._done: dict[str, str] = {}
        self._waiting = 0
        self._since = time.monotonic()

    async def load(self) -> None:
        try:
            kept = json.loads(await asyncio.to_thread(self._path.read_text, encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(kept, dict) and kept.get("read_at") == self._read_at:
            done = kept.get("done")
            if isinstance(done, dict):
                self._done = {str(asked): str(went) for asked, went in done.items()}

    def went(self, asked: str) -> str | None:
        return self._done.get(asked)

    async def note(self, asked: str, went: str) -> None:
        self._done[asked] = went
        self._waiting += 1
        if self._waiting >= EVERY or time.monotonic() - self._since >= SECONDS:
            await self.flush()

    async def flush(self) -> None:
        if not self._waiting:
            return
        kept = {"read_at": self._read_at, "done": dict(self._done)}
        await asyncio.to_thread(write_json_whole, self._path, kept)
        self._waiting = 0
        self._since = time.monotonic()

    async def finish(self) -> None:
        await asyncio.to_thread(
            self._path.unlink, True
        )  # nosemgrep: sift-no-file-removal-outside-delete-trash
