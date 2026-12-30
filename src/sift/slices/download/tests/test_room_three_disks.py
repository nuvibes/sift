# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which disk fills: a download is written into Sift's working folder on one disk and lands in a
library folder on another, whose rule moves finished files to a third. When the library folder's
disk is the one that is full, the landing waits while that disk's finished files move off, keeping
the downloaded file, and carries on; the working folder's disk is never the one asked about.

The three disks are three temporary folders, told apart by the "same disk?" question and the free
space each answers, both faked at the one place each is asked."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel.access import Repository
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import JobContext, JobHeld, JobQueue, Workspaces
from sift.kernel.jobs.retrying import WaitingForSpace
from sift.kernel.sizes import GIGABYTE
from sift.slices.download import attempt, landing
from sift.slices.download.jobs import download
from sift.slices.download.service import DownloadService
from sift.slices.download.sources.progress import Report, nowhere
from sift.slices.download.sources.resolved import Fetched
from sift.slices.download.tests.conftest import FakeOutcome, MakeContext
from sift.slices.download.tests.jobs_support import (
    _caps,
    _no_real_guard,  # noqa: F401 (autouse)
    _seed_download,
    _view,
)
from sift.slices.organize import moving
from sift.slices.organize import service as organize_service
from sift.slices.organize.moving import MAKING_ROOM, MOVE_FILES, Mover, register_mover
from sift.slices.organize.rules import RuleStore, Timing
from sift.slices.organize.service import Organizer

pytestmark = pytest.mark.anyio

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"
GB = GIGABYTE


class Disks:
    """Three disks by folder: free space each answers, and which disk a path is on."""

    def __init__(self, working: Path, fast: Path, far: Path) -> None:
        self.folders = {"working": working, "fast": fast, "far": far}
        self.free = {"working": 500 * GB, "fast": 100 * 1024**2, "far": 500 * GB}
        self.asked: list[str] = []

    def of(self, path: Path) -> str:
        for name, folder in self.folders.items():
            if path == folder or folder in path.parents:
                return name
        raise AssertionError(f"{path} is on none of the three disks")

    def free_at(self, path: Path) -> int:
        return self.free[self.of(path)]

    def same(self, one: Path, other: Path) -> bool:
        return self.of(one) == self.of(other)


class _Arrives:
    """A downloader whose file arrives whole into the working folder."""

    def handles(self, _url: str) -> bool:
        return True

    async def fetch(
        self,
        _url: str,
        *,
        into: Path,
        cookies_file: Path | None = None,
        proxy: str | None = None,
        already_have: Callable[[str], Awaitable[bool]] | None = None,
        report: Report = nowhere,
    ) -> Fetched:
        arrived = into / "clip.mp4"
        if not arrived.exists():
            shutil.copyfile(CORPUS / "accepted.mp4", arrived)
        return Fetched(files=[arrived])


@pytest.fixture
async def three(
    tmp_path: Path, library_store: LibraryStore, monkeypatch: pytest.MonkeyPatch
) -> tuple[Disks, Root, Root]:
    for name in ("working", "fast", "far"):
        (tmp_path / name).mkdir()
    disks = Disks(tmp_path / "working", tmp_path / "fast", tmp_path / "far")
    fast = await library_store.create_root(name="Incoming", abs_path=disks.folders["fast"])
    far = await library_store.create_root(name="Kept", abs_path=disks.folders["far"])
    monkeypatch.setattr(attempt, "_free_bytes", disks.free_at)
    monkeypatch.setattr(landing, "_free_bytes", disks.free_at)
    monkeypatch.setattr(moving, "same_filesystem", disks.same)
    monkeypatch.setattr(organize_service, "same_filesystem", disks.same)
    return disks, fast, far


def _importer(
    disks: Disks, content: ContentStore, settings: Settings, fast: Root
) -> Callable[..., Awaitable[FakeOutcome]]:
    """The import as the pipeline does it: refused for room on the library folder's disk, else
    copied there and recorded."""

    async def import_file(
        *, path: Path, origin: Origin, dest_folder_id: str | None, ctx: JobContext
    ) -> FakeOutcome:
        if disks.free["fast"] < path.stat().st_size + 256 * 1024**2:
            raise WaitingForSpace("Waiting for space on the library folder's disk.")
        landed = Path(fast.abs_path) / "new" / path.name
        landed.parent.mkdir(exist_ok=True)
        shutil.copyfile(path, landed)
        checked = verify_ingress(landed, origin=origin, settings=settings)
        ingested = await content.ingest(checked, root_id=fast.id, rel_path=f"new/{path.name}")
        return FakeOutcome(asset_id=ingested.asset.id, was_duplicate=not ingested.asset_is_new)

    return import_file


async def _older_file(
    content: ContentStore, library: LibraryStore, settings: Settings, fast: Root
) -> str:
    """A file that arrived before, finished, waiting on the fast disk for its rule."""
    old = Path(fast.abs_path) / "old" / "older.mkv"
    old.parent.mkdir()
    shutil.copyfile(CORPUS / "accepted.mkv", old)
    checked = verify_ingress(old, origin=Origin.SCAN, settings=settings)
    folder = (await library.upsert_folder(fast.id, "old")).id
    ingested = await content.ingest(
        checked, root_id=fast.id, rel_path="old/older.mkv", folder_id=folder
    )
    return ingested.asset.id


def _mover(
    temp_db: Database,
    content: ContentStore,
    library: LibraryStore,
    access: Repository,
    queue: JobQueue,
) -> Mover:
    async def touched(ids: Sequence[str]) -> None:
        return None

    organizer = Organizer(temp_db, content, library, access)
    made = Mover(
        organizer,
        RuleStore(temp_db, library),
        content,
        library,
        queue,
        access,
        temp_db,
        touched=touched,
    )
    register_mover(made)
    return made


async def _rule(mover: Mover, library: LibraryStore, fast: Root, far: Root, timing: Timing) -> str:
    source = await library.root_folder(fast.id)
    target = await library.root_folder(far.id)
    assert source is not None and target is not None
    return (await mover.rules.put(source.id, target.id, timing, now=1)).id


async def _download(
    make_context: MakeContext,
    content: ContentStore,
    library: LibraryStore,
    service: DownloadService,
    import_file: Callable[..., Awaitable[FakeOutcome]],
    mover: Mover,
    disks: Disks,
) -> BaseException | None:
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(
            content, library, key=None, workspaces=Workspaces(disks.folders["working"])
        ),
    )

    async def make_room(path: Path, wanted: int) -> object:
        disks.asked.append(disks.of(path))
        return await mover.make_room(path, wanted)

    try:
        await download(
            context,
            service=service,
            downloader=_Arrives(),
            import_file=import_file,  # type: ignore[arg-type]
            make_room=make_room,  # type: ignore[arg-type]
        )
    except JobHeld as held:
        return held
    return None


async def test_a_full_library_disk_waits_while_its_finished_files_move_off_and_carries_on(
    three: tuple[Disks, Root, Root],
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    job_queue: JobQueue,
    download_service: DownloadService,
    make_context: MakeContext,
    settings: Settings,
) -> None:
    disks, fast, far = three
    older = await _older_file(content_store, library_store, settings, fast)
    mover = _mover(temp_db, content_store, library_store, access, job_queue)
    rule = await _rule(mover, library_store, fast, far, Timing.FINISHED)
    await _seed_download(temp_db, "d1")
    importer = _importer(disks, content_store, settings, fast)

    held = await _download(
        make_context, content_store, library_store, download_service, importer, mover, disks
    )

    # The fast disk was asked about, never the working folder's, and the download waits.
    assert isinstance(held, WaitingForSpace) and str(held) == MAKING_ROOM
    assert disks.asked == ["fast"]
    assert await job_queue.live_payloads(MOVE_FILES) == [{"rule_id": rule}]
    assert (await _view(download_service, "d1")).status != "failed"

    # The rule's task moves the older file off; the disk has room again, and the download lands.
    await mover.run(_Rule(rule))  # type: ignore[arg-type]
    assert [(one.root_id, one.rel_path) for one in await content_store.locations(older)] == [
        (far.id, "old/older.mkv")
    ]
    disks.free["fast"] = 100 * GB
    again = await _download(
        make_context, content_store, library_store, download_service, importer, mover, disks
    )

    assert again is None
    assert (Path(fast.abs_path) / "new" / "clip.mp4").is_file()
    assert (await _view(download_service, "d1")).status == "done"


async def test_a_full_library_disk_whose_files_move_only_when_asked_keeps_waiting(
    three: tuple[Disks, Root, Root],
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    job_queue: JobQueue,
    download_service: DownloadService,
    make_context: MakeContext,
    settings: Settings,
) -> None:
    disks, fast, far = three
    await _older_file(content_store, library_store, settings, fast)
    mover = _mover(temp_db, content_store, library_store, access, job_queue)
    await _rule(mover, library_store, fast, far, Timing.PRESSED)
    await _seed_download(temp_db, "d1")
    importer = _importer(disks, content_store, settings, fast)

    held = await _download(
        make_context, content_store, library_store, download_service, importer, mover, disks
    )

    # Nothing moves by itself, and the downloaded file is not given up: the pipeline's own wait.
    assert isinstance(held, WaitingForSpace) and "library folder's disk" in str(held)
    assert await job_queue.live_payloads(MOVE_FILES) == []
    assert (await _view(download_service, "d1")).status != "failed"


async def test_a_full_working_folder_disk_is_not_helped_by_a_rule_on_the_library_disk(
    three: tuple[Disks, Root, Root],
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    job_queue: JobQueue,
    download_service: DownloadService,
    make_context: MakeContext,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Moving the library disk's files frees nothing where the download is written, so no room is
    promised and the download ends as a full disk always ended it."""
    disks, fast, far = three
    await _older_file(content_store, library_store, settings, fast)
    mover = _mover(temp_db, content_store, library_store, access, job_queue)
    await _rule(mover, library_store, fast, far, Timing.FINISHED)
    await _seed_download(temp_db, "d1")
    disks.free["working"] = 0
    monkeypatch.setattr(attempt, "_DISK_CHECK_INTERVAL_SECONDS", 0.01)

    class _Slow(_Arrives):
        async def fetch(self, _url: str, **kwargs: object) -> Fetched:
            import asyncio

            await asyncio.sleep(30)
            raise AssertionError("the full disk stops it first")  # pragma: no cover

    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(
            content_store, library_store, key=None, workspaces=Workspaces(disks.folders["working"])
        ),
    )

    async def make_room(path: Path, wanted: int) -> object:
        disks.asked.append(disks.of(path))
        return await mover.make_room(path, wanted)

    with pytest.raises(Exception) as ended:
        await download(
            context,
            service=download_service,
            downloader=_Slow(),  # type: ignore[arg-type]
            import_file=_importer(disks, content_store, settings, fast),  # type: ignore[arg-type]
            make_room=make_room,  # type: ignore[arg-type]
        )

    assert not isinstance(ended.value, JobHeld)
    assert disks.asked == ["working"]
    assert await job_queue.live_payloads(MOVE_FILES) == []


@pytest.mark.parametrize("with_mover", [False, True])
async def test_a_refused_landing_with_no_mover_or_a_disk_with_room_keeps_the_pipeline_s_wait(
    three: tuple[Disks, Root, Root],
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    download_service: DownloadService,
    make_context: MakeContext,
    with_mover: bool,
) -> None:
    """Room is asked for only when the library folder's disk really is short: with no mover, or
    with the disk measured roomy, the pipeline's own wait stands and its words are on the row."""
    disks, _fast, _far = three
    if with_mover:
        disks.free["fast"] = 500 * GB
    await _seed_download(temp_db, "d1")
    said = "Waiting for space on the library folder's disk."

    async def refusing(**_kwargs: object) -> FakeOutcome:
        raise WaitingForSpace(said)

    async def make_room(path: Path, wanted: int) -> object:
        disks.asked.append(disks.of(path))
        raise AssertionError("asked for room on a disk that has it")

    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(
            content_store, library_store, key=None, workspaces=Workspaces(disks.folders["working"])
        ),
    )
    with pytest.raises(WaitingForSpace) as held:
        await download(
            context,
            service=download_service,
            downloader=_Arrives(),
            import_file=refusing,
            make_room=make_room if with_mover else None,  # type: ignore[arg-type]
        )

    assert str(held.value) == said and disks.asked == []
    view = await _view(download_service, "d1")
    assert view.waiting == said and view.status != "failed"


class _Rule:
    """The rule's task context, as the mover reads it."""

    def __init__(self, rule_id: str) -> None:
        self.job = SimpleNamespace(requested_by=None)
        self.payload = {"rule_id": rule_id}

    async def set_note(self, note: str) -> None:
        return None

    async def set_units(self, units: int) -> None:
        return None

    async def report_progress(self, fraction: float) -> None:
        return None

    async def raise_if_canceled(self) -> None:
        return None

    def stopping(self) -> str | None:
        return None
