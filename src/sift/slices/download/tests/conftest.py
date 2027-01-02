# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings, get_settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import IngressResult, Origin, verify_ingress
from sift.kernel.jobs import JobContext, JobQueue, SystemCapabilities
from sift.kernel.jobs.workspaces import Workspaces
from sift.main import create_app
from sift.slices.auth.crypto import generate_master_key
from sift.slices.download.secrets import SecretStore
from sift.slices.download.service import DownloadService
from sift.slices.download.sources import cookie_health
from sift.slices.download.sources.progress import Report, nowhere
from sift.slices.download.sources.resolved import Fetched
from sift.testing.fixtures import LibraryRoot, png_bytes
from sift.testing.jobs import handled_by


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as started:

        async def noop(_ctx: object) -> None:
            return None

        handled_by("download", noop)
        yield started


class MakeContext(Protocol):
    async def __call__(
        self,
        payload: dict[str, object],
        *,
        capabilities: SystemCapabilities,
        max_attempts: int = 3,
    ) -> JobContext: ...


__all__ = ["png_bytes"]


@dataclass(frozen=True, slots=True)
class FakeOutcome:
    asset_id: str
    was_duplicate: bool


class FakeFetcher:
    def __init__(
        self,
        produce: bytes | None = None,
        *,
        filename: str = "clip.png",
        also: Sequence[bytes] = (),
        username: str | None = None,
    ) -> None:
        self.produce = produce
        self.filename = filename
        self.also = list(also)
        self.username = username
        self.calls: list[tuple[str, Path | None]] = []

    def handles(self, url: str) -> bool:
        return True

    async def fetch(
        self,
        url: str,
        *,
        into: Path,
        cookies_file: Path | None = None,
        proxy: str | None = None,
        already_have: Callable[[str], Awaitable[bool]] | None = None,
        report: Report = nowhere,
    ) -> Fetched:
        self.calls.append((url, cookies_file))
        if self.produce is None:
            return Fetched(files=[], username=self.username)
        target = into / self.filename
        target.write_bytes(self.produce)
        produced = [target]
        for index, extra in enumerate(self.also):
            beside = into / f"{index}-{self.filename}"
            beside.write_bytes(extra)
            produced.append(beside)
        return Fetched(files=produced, username=self.username)


class RealImport:
    def __init__(self, store: ContentStore, root: LibraryRoot, settings: Settings) -> None:
        self._store = store
        self._root = root
        self._settings = settings

    async def __call__(
        self,
        *,
        path: Path,
        origin: Origin,
        dest_folder_id: str | None,
        ctx: JobContext,
    ) -> FakeOutcome:
        checked: IngressResult = verify_ingress(path, origin=origin, settings=self._settings)
        ingested = await self._store.ingest(
            checked, root_id=self._root.id, rel_path=path.name, folder_id=dest_folder_id
        )
        return FakeOutcome(asset_id=ingested.asset.id, was_duplicate=not ingested.asset_is_new)


@pytest.fixture(autouse=True)
def _clean_login_switches() -> None:
    cookie_health.reset()


@pytest.fixture(autouse=True)
def _managed_dirs(settings: Settings) -> None:
    for directory in settings.managed_dirs:
        directory.mkdir(parents=True, exist_ok=True)


@pytest.fixture
def master_key() -> bytes:
    return generate_master_key()


@pytest.fixture
async def admin_id(temp_db: Database) -> str:
    await temp_db.initialize_schema()
    user_id = new_id()
    await temp_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'an-admin', 'x', 'admin', 0)",
        (user_id,),
    )
    return user_id


@pytest.fixture
async def secret_store(temp_db: Database) -> SecretStore:
    await temp_db.initialize_schema()
    return SecretStore(temp_db)


class RecordingReindexer:
    def __init__(self) -> None:
        self.touched_ids: list[str] = []
        self.rebuilds = 0

    async def touched(self, asset_id: str) -> None:
        self.touched_ids.append(asset_id)

    async def touched_many(self, asset_ids: Sequence[str]) -> None:

        await self.index_now(asset_ids)

    async def index_now(self, asset_ids: Sequence[str]) -> None:
        self.touched_ids.extend(asset_ids)

    async def queue_many(self, asset_ids: Sequence[str]) -> None:  # pragma: no cover
        await self.touched_many(asset_ids)

    async def renamed(self) -> None:
        self.rebuilds += 1


@pytest.fixture
def reindexer() -> RecordingReindexer:
    return RecordingReindexer()


@pytest.fixture
async def download_service(
    temp_db: Database,
    job_queue: JobQueue,
    secret_store: SecretStore,
    reindexer: RecordingReindexer,
    content_store: ContentStore,
) -> DownloadService:
    return DownloadService(temp_db, job_queue, secret_store, reindexer, content_store)


@pytest.fixture
def real_import(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> RealImport:
    return RealImport(content_store, library_root, settings)


@pytest.fixture
def make_context(job_queue: JobQueue) -> MakeContext:

    async def build(
        payload: dict[str, object],
        *,
        capabilities: SystemCapabilities,
        max_attempts: int = 3,
    ) -> JobContext:
        job_id = await job_queue.enqueue(
            "download", payload, max_attempts=max_attempts, require_handler=False
        )
        worker_id = new_id()
        while True:
            job = await job_queue.claim(worker_id)
            assert job is not None
            if job.id == job_id:
                return JobContext(
                    job=job, worker_id=worker_id, queue=job_queue, capabilities=capabilities
                )

    return build


@pytest.fixture
def workspaces(tmp_path: Path) -> Workspaces:
    return Workspaces(tmp_path / "workspaces")
