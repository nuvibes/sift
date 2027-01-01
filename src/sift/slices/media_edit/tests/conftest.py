# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import library_write
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, LibraryStore, Root
from sift.kernel.content.library import NotWritable, check_folder_writable
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.long_paths import system_path, write_bytes
from sift.slices.media_edit.editor import EditService
from sift.slices.media_edit.service import CompressService
from sift.slices.organize.service import Organizer
from sift.testing.fixtures import FakeClock, create_user

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


@dataclass(frozen=True, slots=True)
class Library:
    root: Root
    path: Path


@dataclass
class FakeDuplicates:
    pairs: list[tuple[str, str]] = field(default_factory=list)

    async def mark_unrelated(self, first_asset_id: str, second_asset_id: str) -> None:
        self.pairs.append((first_asset_id, second_asset_id))


@dataclass
class FakeReindexer:
    touched_ids: list[str] = field(default_factory=list)

    async def touched(self, asset_id: str) -> None:
        self.touched_ids.append(asset_id)

    async def touched_many(self, asset_ids: Any) -> None:  # pragma: no cover

        await self.index_now(asset_ids)

    async def index_now(self, asset_ids: Any) -> None:  # pragma: no cover
        self.touched_ids.extend(asset_ids)

    async def queue_many(self, asset_ids: Any) -> None:  # pragma: no cover
        await self.touched_many(asset_ids)

    async def renamed(self) -> None:  # pragma: no cover
        return None


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(1_700_000_000)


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
    directory = tmp_path / "archive"
    directory.mkdir()

    real = check_folder_writable

    def refuse_under_the_archive(candidate: Path, **options: Any) -> None:
        if candidate == directory or directory in candidate.parents:
            raise NotWritable(
                "This folder is read-only, so nothing can change anything in it \u2014 not Sift, and "
                "not any other program."
            )
        real(candidate, **options)

    monkeypatch.setattr(library_write, "check_folder_writable", refuse_under_the_archive)
    root = await library_store.create_root(name="Archive", abs_path=directory)
    return Library(root=root, path=directory)


@pytest.fixture
def organizer(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    clock: FakeClock,
) -> Organizer:
    return Organizer(temp_db, content_store, library_store, access, clock=clock.now)


@pytest.fixture
def targets() -> dict[str, Any]:
    return {}


@pytest.fixture
def compressor(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    organizer: Organizer,
    targets: dict[str, Any],
    clock: FakeClock,
) -> CompressService:
    async def read_app_setting(key: str) -> Any:
        return targets.get(key)

    return CompressService(temp_db, access, job_queue, organizer, read_app_setting, clock=clock.now)


@pytest.fixture
def editor(
    temp_db: Database,
    access: Repository,
    job_queue: JobQueue,
    organizer: Organizer,
    content_store: ContentStore,
    settings: Settings,
    clock: FakeClock,
) -> EditService:

    async def nothing_stored(_key: str) -> object:
        return None

    return EditService(
        temp_db,
        access,
        job_queue,
        organizer,
        content_store,
        settings,
        nothing_stored,
        clock=clock.now,
    )


@pytest.fixture
def add_file(
    content_store: ContentStore, library_store: LibraryStore, settings: Settings
) -> Callable[..., Any]:

    async def add(
        library: Library,
        rel_path: str,
        source: str = "accepted.mp4",
        data: bytes | None = None,
    ) -> Ingested:
        target = library.path / rel_path
        os.makedirs(system_path(target.parent), exist_ok=True)
        write_bytes(target, (CORPUS / source).read_bytes() if data is None else data)

        parent = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
        folder_id: str | None
        if parent:
            folder_id = (await library_store.upsert_folder(library.root.id, parent)).id
        else:
            root_folder = await library_store.root_folder(library.root.id)
            folder_id = None if root_folder is None else root_folder.id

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


@pytest.fixture
def stub_handlers() -> None:

    async def nothing(context: JobContext) -> None:
        return None

    register_handler("compress", nothing, name="Test job")
    register_handler("compress_sample", nothing, name="Test job")
    register_handler("edit", nothing, name="Test job")
    register_handler("probe", nothing, name="Test job")
    register_handler("loop_whole", nothing, name="Test job")
