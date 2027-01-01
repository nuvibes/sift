# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, FolderRow, Root
from sift.kernel.db import Database
from sift.kernel.destination import resolve_destination
from sift.kernel.ingress import IngressRejected, NoDestination, Origin
from sift.kernel.jobs import DEFAULT_PRIORITY, JobContext, JobQueue
from sift.kernel.ledger import Actor
from sift.slices.capture.pipeline import (
    ImportOutcome,
    import_file,
    safe_name,
)
from sift.testing.tools import POSIX_ONLY, WINDOWS_ONLY, junction

from .conftest import VIDEO_SECONDS, RecordingReindexer, corpus_file, draw

pytestmark = [pytest.mark.integration]

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


@pytest.mark.parametrize("origin", [Origin.DROP, Origin.PASTE, Origin.UPLOAD])
async def test_a_disguised_file_is_refused_and_quarantined_on_every_origin(
    origin: Origin,
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    staged = corpus_file(tmp_path / "staging" / "disguised_exe.mp4", "disguised_exe.mp4")
    ctx = await context_for("import", {"staging_id": "x"})

    with pytest.raises(IngressRejected):
        await import_file(
            path=staged,
            origin=origin,
            dest_folder_id=default_folder,
            ctx=ctx,
            settings=settings,
            reindexer=reindexer,
        )

    assert not staged.exists()
    assert list(settings.quarantine_dir.iterdir())
    assert await content_store.location_at(root.id, "disguised_exe.mp4") is None
    assert await ctx.queue.children(ctx.job.id) == []


async def test_the_location_row_describes_the_copy_so_the_first_rescan_does_not_read_it_again(
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    import os
    import time

    staged = draw(tmp_path / "staging" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    long_ago = time.time() - 400 * 24 * 3600
    os.utime(staged, (long_ago, long_ago))
    ctx = await context_for("import", {"staging_id": "x"})

    outcome = await import_file(
        path=staged,
        origin=Origin.DROP,
        dest_folder_id=default_folder,
        ctx=ctx,
        settings=settings,
        reindexer=reindexer,
    )

    location = await content_store.location(outcome.location_id)
    assert location is not None
    copied = Path(root.abs_path) / location.rel_path
    assert location.mtime == int(copied.stat().st_mtime)
    assert location.mtime != int(long_ago), "the row is about the copy, not the staged source"


async def test_the_files_read_is_queued_at_the_urgency_the_caller_asks(
    context_for: Context,
    settings: Settings,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    urgencies: list[list[int]] = []
    for name, asked, source in (
        ("ahead.mp4", 7, "testsrc2=size=64x64:rate=5"),
        ("plain.mp4", None, "testsrc=size=64x64:rate=5"),
    ):
        staged = draw(tmp_path / "staging" / name, source, VIDEO_SECONDS)
        ctx = await context_for("import", {"staging_id": name})
        extra = {} if asked is None else {"probe_priority": asked}
        await import_file(
            path=staged,
            origin=Origin.DROP,
            dest_folder_id=default_folder,
            ctx=ctx,
            settings=settings,
            reindexer=reindexer,
            **extra,
        )
        urgencies.append([job.priority for job in await ctx.queue.children(ctx.job.id)])
    assert urgencies == [[7], [DEFAULT_PRIORITY]]


async def _twice(
    origin: Origin,
    context_for: Context,
    settings: Settings,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> tuple[ImportOutcome, ImportOutcome, JobContext, JobContext]:
    original = draw(
        tmp_path / "staging" / "a" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS
    )
    twin = tmp_path / "staging" / "b" / "clip.mp4"
    twin.parent.mkdir(parents=True)
    twin.write_bytes(original.read_bytes())
    first_ctx = await context_for("import", {"staging_id": "a"})
    first = await import_file(
        path=original,
        origin=origin,
        dest_folder_id=default_folder,
        ctx=first_ctx,
        settings=settings,
        reindexer=reindexer,
    )
    second_ctx = await context_for("import", {"staging_id": "b"})
    second = await import_file(
        path=twin,
        origin=origin,
        dest_folder_id=default_folder,
        ctx=second_ctx,
        settings=settings,
        reindexer=reindexer,
    )
    return first, second, first_ctx, second_ctx


@pytest.mark.parametrize("origin", [Origin.DROP, Origin.PASTE, Origin.UPLOAD])
async def test_a_file_handed_over_twice_lands_once_and_says_where_it_is(
    origin: Origin,
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    first, second, first_ctx, second_ctx = await _twice(
        origin, context_for, settings, tmp_path, reindexer, default_folder
    )

    assert first.was_duplicate is False
    assert first.already_at is None
    assert second.was_duplicate is True
    assert second.asset_id == first.asset_id
    assert second.location_id == first.location_id
    assert second.already_at == root.name

    locations = await content_store.locations(first.asset_id)
    assert [location.rel_path for location in locations] == ["clip.mp4"]
    assert not (Path(root.abs_path) / "clip-1.mp4").exists()
    (probe,) = await first_ctx.queue.children(first_ctx.job.id)
    assert probe.payload.get("new") is True
    assert await second_ctx.queue.children(second_ctx.job.id) == []
    assert reindexer.told == [first.asset_id]


async def test_a_download_of_bytes_already_here_still_records_a_second_place(
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    first, second, first_ctx, second_ctx = await _twice(
        Origin.DOWNLOAD, context_for, settings, tmp_path, reindexer, default_folder
    )

    assert second.was_duplicate is True
    assert second.already_at is None
    assert second.asset_id == first.asset_id
    locations = await content_store.locations(first.asset_id)
    assert {location.rel_path for location in locations} == {"clip.mp4", "clip-1.mp4"}
    assert len(await first_ctx.queue.children(first_ctx.job.id)) == 1
    assert await second_ctx.queue.children(second_ctx.job.id) == []
    assert reindexer.told == [first.asset_id]


async def test_bytes_whose_every_copy_is_missing_land_again(
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    original = draw(
        tmp_path / "staging" / "a" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS
    )
    kept = original.read_bytes()
    first = await import_file(
        path=original,
        origin=Origin.DROP,
        dest_folder_id=default_folder,
        ctx=await context_for("import", {"staging_id": "a"}),
        settings=settings,
        reindexer=reindexer,
    )
    await content_store.mark_missing(first.location_id)
    again = tmp_path / "staging" / "b" / "clip.mp4"
    again.parent.mkdir(parents=True)
    again.write_bytes(kept)

    second = await import_file(
        path=again,
        origin=Origin.DROP,
        dest_folder_id=default_folder,
        ctx=await context_for("import", {"staging_id": "b"}),
        settings=settings,
        reindexer=reindexer,
    )

    assert second.already_at is None
    assert second.location_id != first.location_id


async def test_a_named_folder_is_where_the_file_lands(
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    subfolder: FolderRow,
    root_path: Path,
    tmp_path: Path,
    reindexer: RecordingReindexer,
) -> None:
    staged = draw(tmp_path / "staging" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    ctx = await context_for("import", {"staging_id": "x"})

    outcome = await import_file(
        path=staged,
        origin=Origin.DROP,
        dest_folder_id=subfolder.id,
        ctx=ctx,
        settings=settings,
        reindexer=reindexer,
    )

    locations = await content_store.locations(outcome.asset_id)
    assert locations[0].folder_id == subfolder.id
    assert locations[0].rel_path == "Vacations/clip.mp4"
    assert (root_path / "Vacations" / "clip.mp4").is_file()


async def test_an_imported_file_is_findable_by_name_through_the_real_index(
    context_for: Context,
    settings: Settings,
    temp_db: Database,
    job_queue: JobQueue,
    root: Root,
    tmp_path: Path,
    default_folder: str,
) -> None:
    from sift.slices.search import Reindexer

    staged = draw(tmp_path / "staging" / "holiday.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    ctx = await context_for("import", {"staging_id": "x"})

    outcome = await import_file(
        path=staged,
        origin=Origin.DROP,
        dest_folder_id=default_folder,
        ctx=ctx,
        settings=settings,
        reindexer=Reindexer(database=temp_db, queue=job_queue),
    )

    indexed = await temp_db.fetch_all("SELECT asset_id, filename FROM assets_fts")
    assert [(str(row["asset_id"]), str(row["filename"])) for row in indexed] == [
        (outcome.asset_id, "holiday.mp4")
    ]


async def test_with_no_folder_named_the_file_lands_in_the_default_download_folder(
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    staged = draw(tmp_path / "staging" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    ctx = await context_for("import", {"staging_id": "x"})

    outcome = await import_file(
        path=staged,
        origin=Origin.DROP,
        dest_folder_id=default_folder,
        ctx=ctx,
        settings=settings,
        reindexer=reindexer,
    )

    locations = await content_store.locations(outcome.asset_id)
    assert locations[0].rel_path == "clip.mp4"
    assert (root_path / "clip.mp4").is_file()


@POSIX_ONLY
def test_a_destination_folder_that_leaves_the_root_is_refused(
    root: Root, root_path: Path, tmp_path: Path
) -> None:
    from sift.slices.capture.pipeline import _copy_into_folder

    outside = tmp_path / "outside"
    outside.mkdir()
    (root_path / "escape").symlink_to(outside)

    source = tmp_path / "src.bin"
    source.write_bytes(b"data")

    with pytest.raises(ValueError, match="outside its library root"):
        _copy_into_folder(source, root, "escape")


@WINDOWS_ONLY
def test_a_destination_junction_that_leaves_the_root_is_refused(
    root: Root, root_path: Path, tmp_path: Path
) -> None:
    from sift.slices.capture.pipeline import _copy_into_folder

    outside = tmp_path / "outside"
    outside.mkdir()
    junction(root_path / "escape", outside)

    source = tmp_path / "src.bin"
    source.write_bytes(b"data")

    with pytest.raises(ValueError, match="outside its library root"):
        _copy_into_folder(source, root, "escape")
    assert list(outside.iterdir()) == [], "nothing was written outside the root"
    assert not (outside / "src.bin").exists()


def test_a_destination_that_refuses_a_chmod_still_takes_the_file(
    root: Root, root_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.capture.pipeline import _copy_into_folder

    def refuses(*args: object, **kwargs: object) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr("os.chmod", refuses)
    monkeypatch.setattr("os.utime", refuses)

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"the bytes")

    landed = _copy_into_folder(source, root, "")

    assert (root_path / landed).read_bytes() == b"the bytes"


def test_a_copy_that_fails_does_not_leave_the_name_it_claimed(
    root: Root, root_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.capture import pipeline

    def refuses(*args: object, **kwargs: object) -> None:
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr("sift.slices.capture.pipeline.copy_bytes", refuses)

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"the bytes")

    with pytest.raises(OSError, match="not permitted"):
        pipeline._copy_into_folder(source, root, "")

    assert list(root_path.iterdir()) == [], "the failed copy left its claimed name behind"


async def test_the_bytes_are_copied_into_the_root_and_the_source_is_untouched(
    context_for: Context,
    settings: Settings,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    staged = draw(tmp_path / "staging" / "clip.mp4", "testsrc2=size=64x64:rate=5", VIDEO_SECONDS)
    before = staged.read_bytes()
    ctx = await context_for("import", {"staging_id": "x"})

    await import_file(
        path=staged,
        origin=Origin.DROP,
        dest_folder_id=default_folder,
        ctx=ctx,
        settings=settings,
        reindexer=reindexer,
    )

    assert staged.exists()
    assert staged.read_bytes() == before
    assert (root_path / "clip.mp4").read_bytes() == before


@pytest.mark.parametrize("origin", [Origin.DOWNLOAD, Origin.UPLOAD, Origin.SWAP])
async def test_a_file_lands_without_its_location_and_the_staged_file_is_untouched(
    origin: Origin,
    context_for: Context,
    settings: Settings,
    root_path: Path,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    staged = staging / "trip.jpg"
    exif = Image.Exif()
    exif[0x0110] = "Model Q"
    exif.get_ifd(0x8825)[2] = (48.0, 51.0, 29.17)
    Image.new("RGB", (32, 24), (40, 90, 200)).save(staged, exif=exif)
    before = staged.read_bytes()
    ctx = await context_for("import", {"staging_id": "x"})

    await import_file(
        path=staged,
        origin=origin,
        dest_folder_id=default_folder,
        ctx=ctx,
        settings=settings,
        reindexer=reindexer,
    )

    landed = root_path / "trip.jpg"
    with Image.open(landed) as opened:
        assert 0x8825 not in opened.getexif()
        assert opened.getexif()[0x0110] == "Model Q"
    assert len(landed.read_bytes()) == len(before)
    assert staged.read_bytes() == before
    assert sorted(one.name for one in staging.iterdir()) == ["trip.jpg"]


async def test_resolve_destination_uses_a_named_folder(
    library_store: object, root: Root, subfolder: FolderRow
) -> None:
    destination = await resolve_destination(library_store, subfolder.id)  # type: ignore[arg-type]
    assert destination.folder_id == subfolder.id
    assert destination.rel_dir == "Vacations"
    assert destination.root.id == root.id


async def test_resolve_destination_refuses_a_folder_that_is_gone(library_store: object) -> None:
    with pytest.raises(NoDestination):
        await resolve_destination(library_store, "01HX0000000000000000000000")  # type: ignore[arg-type]


async def test_resolve_destination_refuses_a_folder_whose_root_is_gone(
    library_store: object, root: Root, subfolder: FolderRow
) -> None:
    await library_store.delete_root(root.id, actor=Actor.sift("folder"))  # type: ignore[attr-defined]
    with pytest.raises(NoDestination):
        await resolve_destination(library_store, subfolder.id)  # type: ignore[arg-type]


async def test_resolve_destination_refuses_when_the_library_goes_between_the_two_reads(
    library_store: object, subfolder: FolderRow, monkeypatch: pytest.MonkeyPatch
) -> None:

    async def gone(_root_id: str) -> None:
        return None

    monkeypatch.setattr(library_store, "get_root", gone)

    with pytest.raises(
        NoDestination, match=r"That folder isn't in your library anymore. Choose another folder."
    ):
        await resolve_destination(library_store, subfolder.id)  # type: ignore[arg-type]


async def test_resolve_destination_takes_the_folder_it_is_handed(
    library_store: object, root: Root, default_folder: str
) -> None:
    destination = await resolve_destination(library_store, default_folder)  # type: ignore[arg-type]
    assert destination.root.id == root.id
    assert destination.rel_dir == ""


async def test_resolve_destination_refuses_when_nothing_was_named(
    library_store: object, tmp_path: Path
) -> None:
    await library_store.create_root(  # type: ignore[attr-defined]
        name="A library", abs_path=_a_dir(tmp_path)
    )
    with pytest.raises(NoDestination):
        await resolve_destination(library_store, None)  # type: ignore[arg-type]


def _a_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "other-library"
    directory.mkdir()
    return directory


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("holiday video.mp4", "holiday video.mp4"),
        ("clip (1).mov", "clip (1).mov"),
        ("../../etc/passwd", "_.._etc_passwd"),
        ("a\\b\\c.png", "a_b_c.png"),
        ("\x00danger.gif", "_danger.gif"),
        ("...", "file"),
        ("", "file"),
    ],
)
def test_safe_name_keeps_only_a_plain_filename(raw: str, expected: str) -> None:
    assert safe_name(raw) == expected


def test_a_long_name_is_cut_at_the_stem_and_keeps_its_extension() -> None:
    long = "a" * 200 + ".jpeg"
    cut = safe_name(long)
    assert cut.endswith(".jpeg") and len(cut) == 128
    assert safe_name("b" * 130 + ". and then a whole sentence") == "b" * 128
    assert safe_name("short.mp4") == "short.mp4"


def test_a_library_that_is_not_there_is_refused_by_name(
    root: Root, root_path: Path, tmp_path: Path
) -> None:
    from sift.slices.capture.pipeline import _copy_into_folder

    source = tmp_path / "src.bin"
    source.write_bytes(b"data")
    carried_off = tmp_path / "carried-off"
    root_path.rename(carried_off)

    with pytest.raises(NoDestination) as refusal:
        _copy_into_folder(source, root, "")

    assert root.name in str(refusal.value)
    assert "drive is connected" in str(refusal.value)
    assert not root_path.exists(), "the missing library was recreated instead of being reported"


def test_a_library_disk_without_room_holds_the_file_and_writes_nothing(
    root: Root, root_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil
    from collections import namedtuple

    from sift.kernel.jobs import held_for
    from sift.kernel.jobs.retrying import ROOM_WAIT, WaitingForSpace
    from sift.slices.capture import pipeline

    source = tmp_path / "clip.mp4"
    source.write_bytes(b"the bytes")
    usage = namedtuple("usage", "total used free")
    room = [pipeline.ROOM_TO_SPARE + 8]
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage(0, 0, room[0]))

    with pytest.raises(WaitingForSpace, match=f'"{root.name}"') as raised:
        pipeline._copy_into_folder(source, root, "")
    assert held_for(raised.value) == ROOM_WAIT
    assert list(root_path.iterdir()) == []

    room[0] = 10**12

    def full(*_args: object, **_kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("sift.slices.capture.pipeline.copy_bytes", full)
    with pytest.raises(WaitingForSpace):
        pipeline._copy_into_folder(source, root, "")
    assert list(root_path.iterdir()) == []


@pytest.mark.parametrize("remote", [True, False])
async def test_a_file_landed_on_a_share_keeps_its_local_bytes_for_the_passes(
    remote: bool,
    context_for: Context,
    settings: Settings,
    content_store: ContentStore,
    tmp_path: Path,
    reindexer: RecordingReindexer,
    default_folder: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from sift.kernel import lanes
    from sift.kernel.media_sources import resolve

    monkeypatch.setattr(lanes, "storage_for", lambda _path: SimpleNamespace(remote=remote))
    source = draw(tmp_path / "staging" / "a" / "clip.mp4", "testsrc2=size=64x64:rate=5", 1)
    landed = await import_file(
        path=source,
        origin=Origin.DOWNLOAD,
        dest_folder_id=default_folder,
        ctx=await context_for("import", {"staging_id": "a"}),
        settings=settings,
        reindexer=reindexer,
    )

    read = await resolve(content_store, landed.asset_id)
    assert (settings.cache_dir in read.path.parents) is remote
    assert read.path.read_bytes() == source.read_bytes()
    assert source.is_file(), "the caller's own file is left where it was"


class _Keeper:
    def __init__(self) -> None:
        self.kept: list[bytes] = []

    async def keep_local_copy(self, _asset_id: str, copy: Path) -> None:
        self.kept.append(copy.read_bytes())


def _on_a_share(monkeypatch: pytest.MonkeyPatch) -> _Keeper:
    from types import SimpleNamespace

    from sift.kernel import lanes

    monkeypatch.setattr(lanes, "storage_for", lambda _path: SimpleNamespace(remote=True))
    return _Keeper()


def _landed(kind: str, size: int) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(id="a1", media_type=kind, size_bytes=size)


@pytest.mark.parametrize(("kind", "kept"), [("video", False), ("image", True)])
async def test_a_large_video_on_a_share_is_read_there_and_a_large_picture_is_kept(
    kind: str, kept: bool, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from sift.slices.capture import pipeline

    keeper = _on_a_share(monkeypatch)
    source = tmp_path / "big.bin"
    source.write_bytes(b"bytes")
    landed = _landed(kind, pipeline.KEEP_VIDEOS_UP_TO + 1)
    ctx: Any = SimpleNamespace(content=keeper)
    await pipeline._kept_for_the_passes(
        ctx, source, tmp_path / "share" / "big.bin", landed, settings
    )
    assert keeper.kept == ([b"bytes"] if kept else [])


async def test_a_cache_with_no_room_for_its_folder_leaves_the_share_read(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from sift.slices.capture import pipeline

    keeper = _on_a_share(monkeypatch)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    (settings.cache_dir / "incoming").write_bytes(b"")
    source = tmp_path / "a.jpg"
    source.write_bytes(b"bytes")
    ctx: Any = SimpleNamespace(content=keeper)
    await pipeline._kept_for_the_passes(
        ctx, source, tmp_path / "a.jpg", _landed("image", 5), settings
    )
    assert keeper.kept == []


async def test_a_copy_that_fails_keeps_nothing_and_leaves_no_scratch(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from sift.slices.capture import pipeline

    keeper = _on_a_share(monkeypatch)
    ctx: Any = SimpleNamespace(content=keeper)
    gone = tmp_path / "gone.jpg"
    await pipeline._kept_for_the_passes(ctx, gone, gone, _landed("image", 5), settings)
    assert keeper.kept == []
    assert list((settings.cache_dir / "incoming").iterdir()) == []
