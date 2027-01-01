# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest

from sift.kernel.content import ContentStore, FolderRow, LibraryStore, Root
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext, JobQueue, SystemCapabilities, register_handler
from sift.slices.capture import jobs
from sift.slices.capture.pipeline import PROBE

VIDEO_SECONDS = 2

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


def draw(path: Path, source: str, seconds: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    argv = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", source]
    if seconds is not None:
        argv += ["-t", str(seconds)]
    else:
        argv += ["-frames:v", "1"]
    if path.suffix == ".mp4":
        argv += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    result = subprocess.run([*argv, str(path)], capture_output=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"could not build the fixture: {result.stderr.decode()}")
    return path


def corpus_file(destination: Path, name: str) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(CORPUS / name, destination)
    return destination


@pytest.fixture
async def root(library_store: LibraryStore, tmp_path: Path) -> Root:
    directory = tmp_path / "library"
    directory.mkdir()
    return await library_store.create_root(name="Downloads", abs_path=directory)


@pytest.fixture
def root_path(root: Root) -> Path:
    return Path(root.abs_path)


@pytest.fixture
async def default_folder(library_store: LibraryStore, root: Root) -> str:
    top = await library_store.root_folder(root.id)
    assert top is not None
    return top.id


@pytest.fixture
async def subfolder(library_store: LibraryStore, root: Root) -> FolderRow:
    return await library_store.upsert_folder(root.id, "Vacations")


class RecordingReindexer:
    def __init__(self) -> None:
        self.told: list[str] = []
        self.rebuilds = 0

    async def touched(self, asset_id: str) -> None:
        self.told.append(asset_id)

    async def touched_many(self, asset_ids: Sequence[str]) -> None:

        await self.index_now(asset_ids)

    async def index_now(self, asset_ids: Sequence[str]) -> None:
        self.told.extend(asset_ids)

    async def queue_many(self, asset_ids: Sequence[str]) -> None:  # pragma: no cover
        await self.touched_many(asset_ids)

    async def renamed(self) -> None:
        self.rebuilds += 1


@pytest.fixture
def reindexer() -> RecordingReindexer:
    return RecordingReindexer()


@pytest.fixture
def handlers(settings: object, reindexer: RecordingReindexer, clean_handlers: None) -> None:
    jobs.register_handlers(settings=settings, reindexer=reindexer)  # type: ignore[arg-type]

    async def nothing(context: JobContext) -> None:
        return None

    register_handler(PROBE, nothing, name="Test job")


@pytest.fixture
def capabilities(content_store: ContentStore, library_store: LibraryStore) -> SystemCapabilities:
    return SystemCapabilities(content=content_store, library=library_store)


@pytest.fixture
def context_for(
    job_queue: JobQueue, capabilities: SystemCapabilities, handlers: None
) -> Callable[[str, dict[str, object]], Awaitable[JobContext]]:

    async def build(job_type: str, payload: dict[str, object]) -> JobContext:
        job_id = await job_queue.enqueue(job_type, payload)
        worker_id = new_id()
        while True:
            job = await job_queue.claim(worker_id)
            assert job is not None, "the queue lost a job this test enqueued"
            if job.id == job_id:
                return JobContext(
                    job=job, worker_id=worker_id, queue=job_queue, capabilities=capabilities
                )

    return build
