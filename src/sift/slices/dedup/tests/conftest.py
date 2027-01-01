# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, LibraryStore, Root
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import JobQueue
from sift.slices.dedup.service import DedupService
from sift.testing.fixtures import FakeClock, create_user

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


@dataclass(frozen=True, slots=True)
class Library:
    root: Root
    path: Path


@dataclass
class Asked:
    asset_id: str
    mode: str
    actor: str
    location_id: str | None


class NoneHeld:
    async def remove_held(
        self,
        asset_ids: Sequence[str],
        *,
        actor: Viewer,
        may_go: Callable[[str], Awaitable[bool]],
    ) -> list[str]:
        raise AssertionError(f"nothing was open: {asset_ids}")


@dataclass
class Recorder(NoneHeld):
    asked: list[Asked] = field(default_factory=list)

    async def is_there(self, asset_id: str) -> bool:
        return True

    async def remove(
        self,
        asset_id: str,
        *,
        mode: Literal["sift", "disk"],
        actor: Viewer,
        location_id: str | None = None,
        waits: bool = True,
    ) -> None:
        self.asked.append(
            Asked(asset_id=asset_id, mode=mode, actor=actor.id, location_id=location_id)
        )


class Preferences:
    async def get_app(self, key: str) -> Any:
        return 30

    async def get_user(self, user_id: str, key: str) -> Any:
        return False


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(1_700_000_000)


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
async def managed(library_store: LibraryStore, tmp_path: Path) -> Library:
    directory = tmp_path / "library"
    directory.mkdir()
    root = await library_store.create_root(name="Videos", abs_path=directory)
    return Library(root=root, path=directory)


@pytest.fixture
def add_file(content_store: ContentStore, settings: Settings) -> Callable[..., Any]:

    async def add(library: Library, rel_path: str, source: str = "accepted.mp4") -> Ingested:
        target = library.path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((CORPUS / source).read_bytes())
        checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
        return await content_store.ingest(checked, root_id=library.root.id, rel_path=rel_path)

    return add


@pytest.fixture
def reads(temp_db: Database) -> DuplicateReads:
    return DuplicateReads(temp_db)


@pytest.fixture
async def service(
    temp_db: Database, reads: DuplicateReads, recorder: Recorder, clock: FakeClock
) -> DedupService:
    await temp_db.initialize_schema()
    return DedupService(temp_db, reads, recorder, clock=clock.now)


@pytest.fixture
async def sweep_queue(temp_db: Database, clock: FakeClock) -> JobQueue:
    await temp_db.initialize_schema()
    return JobQueue(temp_db, clock=clock.now)


@pytest.fixture
def deleter(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
) -> Any:
    from sift.slices.delete.service import Deleter
    from sift.slices.library_roots.service import LibraryService

    class NoPlaybackCache:
        def discard_asset(self, asset_id: str) -> int:
            return 0

    return Deleter(
        temp_db,
        content_store,
        library_store,
        access,
        NoPlaybackCache(),
        LibraryService(temp_db, library_store, access),
    )


@pytest.fixture
async def real_service(
    temp_db: Database, reads: DuplicateReads, deleter: Any, clock: FakeClock
) -> DedupService:
    await temp_db.initialize_schema()
    return DedupService(temp_db, reads, deleter, clock=clock.now)


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
async def guest(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.GUEST)
