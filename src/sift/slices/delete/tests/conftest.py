# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import Ended, Ending, JobContext, JobQueue
from sift.slices.delete import unlinking
from sift.slices.delete.service import Deleter
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import (  # noqa: F401
    capabilities,
    context_for,
    handlers,
    reindexer,
    service,
)
from sift.testing.fixtures import create_user

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


@dataclass(frozen=True, slots=True)
class Library:
    root: Root
    path: Path


@pytest.fixture
async def managed(library_store: LibraryStore, tmp_path: Path) -> Library:
    directory = tmp_path / "library"
    directory.mkdir()
    root = await library_store.create_root(name="Videos", abs_path=directory)
    return Library(root=root, path=directory)


@pytest.fixture
async def read_only(
    library_store: LibraryStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Library:
    from sift.kernel.paths import is_writable as real

    directory = tmp_path / "archive"
    directory.mkdir()

    def refusing_here(path: Path, **_options: str) -> bool:
        return False if directory in (path, *path.parents) else real(path)

    monkeypatch.setattr("sift.kernel.content.library.is_writable", refusing_here)
    monkeypatch.setattr("sift.kernel.library_write.may_delete", refusing_here)
    root = await library_store.create_root(name="Archive", abs_path=directory)
    return Library(root=root, path=directory)


class RecordingPlaybackCache:
    def __init__(self) -> None:
        self.discarded: list[str] = []

    def discard_asset(self, asset_id: str) -> int:
        self.discarded.append(asset_id)
        return 0


@pytest.fixture
def playback_cache() -> RecordingPlaybackCache:
    return RecordingPlaybackCache()


@pytest.fixture
def deleter(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    playback_cache: RecordingPlaybackCache,
    job_queue: JobQueue,
) -> Deleter:
    return Deleter(
        temp_db,
        content_store,
        library_store,
        access,
        playback_cache,
        LibraryService(temp_db, library_store, access),
        tasks=job_queue,
    )


@pytest.fixture
def add_file(content_store: ContentStore, settings: Settings) -> Callable[[Library, str], Any]:

    async def add(
        library: Library,
        rel_path: str,
        source: str = "accepted.mp4",
        folder_id: str | None = None,
    ) -> Ingested:
        target = library.path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((CORPUS / source).read_bytes())
        checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
        return await content_store.ingest(
            checked, root_id=library.root.id, rel_path=rel_path, folder_id=folder_id
        )

    return add


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
async def guest(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.GUEST)


@pytest.fixture(autouse=True)
def no_wait_for_open_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unlinking, "HELD_WAIT_SECONDS", 0.0)
    monkeypatch.setattr(unlinking, "PRESS_WAIT_SECONDS", 0.0)


PARTLY = Ended(Ending.PARTLY)


async def noted(context: JobContext) -> str | None:
    row = await context.queue.get(context.job.id)
    assert row is not None
    return row.note
