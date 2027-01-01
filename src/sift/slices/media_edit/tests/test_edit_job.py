# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.jobs import Job, JobContext, JobQueue, SystemCapabilities
from sift.kernel.jobs.retrying import WaitingForSpace
from sift.slices.media_edit import jobs as job_module
from sift.slices.media_edit.editor import EDITED_TAG, EditService
from sift.slices.media_edit.jobs import edit
from sift.slices.media_edit.refusals import ProductionFailed
from sift.slices.media_edit.tests.conftest import FakeDuplicates, FakeReindexer, Library
from sift.slices.organize.service import Organizer

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("stub_handlers")]

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


class FakeFfmpeg:
    def __init__(self, source: Path) -> None:
        self.source = source
        self.calls: list[list[str]] = []

    async def run(self, argv: list[str], **_: Any) -> bytes:
        self.calls.append(argv)
        destination = Path(argv[-1])
        destination.write_bytes(
            self.source.read_bytes() + _padding(self.source, 32 * len(self.calls))
        )
        return b""


def _padding(source: Path, length: int) -> bytes:
    if source.suffix.lower() in (".mkv", ".webm"):
        return b"\xec\x01" + (length - 9).to_bytes(7, "big") + bytes(length - 9)
    if source.suffix.lower() in (".mp4", ".mov", ".m4v"):
        return length.to_bytes(4, "big") + b"free" + bytes(length - 8)
    return bytes(length)


@pytest.fixture
def ffmpeg(monkeypatch: pytest.MonkeyPatch) -> Callable[..., FakeFfmpeg]:
    def install(source: Path) -> FakeFfmpeg:
        fake = FakeFfmpeg(source)
        monkeypatch.setattr(job_module, "run_tool", fake.run)
        return fake

    return install


@pytest.fixture
def duplicates() -> FakeDuplicates:
    return FakeDuplicates()


@pytest.fixture
def reindexer() -> FakeReindexer:
    return FakeReindexer()


def step(**numbers: Any) -> dict[str, Any]:
    return numbers


async def claimed_edit(queue: JobQueue, **payload: Any) -> Job:
    job_id = await queue.enqueue("edit", payload)
    claimed = await queue.claim("test")
    assert claimed is not None and claimed.id == job_id
    return claimed


def a_context(job: Job, *, content: ContentStore, queue: JobQueue) -> JobContext:
    return JobContext(
        job=job,
        worker_id="test",
        queue=queue,
        capabilities=SystemCapabilities(content=content, library=None),  # type: ignore[arg-type]
    )


async def run_edit(
    *,
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    follow_on: tuple[str, ...] = (),
    also_if_asked: tuple[str, ...] = (),
    **payload: Any,
) -> None:
    job = await claimed_edit(job_queue, actor_id=admin.id, **payload)
    await edit(
        a_context(job, content=content_store, queue=job_queue),
        settings=settings,
        access=access,
        writer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        database=temp_db,
        follow_on=follow_on,
        also_if_asked=also_if_asked,
    )


async def test_the_original_is_untouched_by_an_edit(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    on_disk = managed.path / "photo.jpg"
    before = on_disk.read_bytes()
    digest_before = original.asset.identity

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="right")],
        filename="photo-rotated-right.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    assert on_disk.read_bytes() == before
    unchanged = await content_store.get(original.asset.id)
    assert unchanged is not None and unchanged.identity == digest_before
    assert (managed.path / "photo-rotated-right.jpg").is_file()


async def test_a_file_stored_in_two_places_is_edited_beside_the_copy_asked_for(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    other = await add_file(managed, "copy/photo.jpg", source="accepted.jpg")
    assert other.asset.id == original.asset.id

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="right")],
        filename="photo-rotated-right.jpg",
        location_id=other.location.id,
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    assert (managed.path / "copy" / "photo-rotated-right.jpg").is_file()
    assert not (managed.path / "photo-rotated-right.jpg").exists()


async def test_a_name_already_taken_is_refused_and_the_file_there_survives(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    from sift.kernel.library_write import LibraryWriteRefused

    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    occupied = managed.path / "photo-rotated-right.jpg"
    occupied.write_bytes(b"something somebody else put here")

    ffmpeg(CORPUS / "accepted.jpg")
    with pytest.raises(LibraryWriteRefused):
        await run_edit(
            asset_id=original.asset.id,
            steps=[step(operation="rotate", turn="right")],
            filename="photo-rotated-right.jpg",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            editor=editor,
            duplicates=duplicates,
            reindexer=reindexer,
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )

    assert occupied.read_bytes() == b"something somebody else put here"


async def test_a_file_in_the_vault_can_be_edited_at_all(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, ?, ?)",
        (original.asset.id, admin.id, 1_700_000_000, 1_700_000_000),
    )
    assert await access.is_concealed(admin.id, original.asset.id), "it is not actually concealed"

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="crop", left=0, top=0, width=8, height=8)],
        filename="photo-cropped-8x8.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    assert (managed.path / "photo-cropped-8x8.jpg").is_file()
    located = await content_store.location_at(managed.root.id, "photo-cropped-8x8.jpg")
    assert located is not None
    assert await access.is_concealed(admin.id, located.asset_id)


async def test_the_copy_is_tagged_and_says_what_it_was_made_from(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="resize", width=640)],
        filename="photo-640px.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    located = await content_store.location_at(managed.root.id, "photo-640px.jpg")
    assert located is not None
    tags = await temp_db.fetch_all(
        "SELECT t.name, t.created_by_act FROM tags t JOIN asset_tags at ON at.tag_id = t.id"
        " WHERE at.asset_id = ?",
        (located.asset_id,),
    )
    assert [(str(row["name"]), row["created_by_act"]) for row in tags] == [(EDITED_TAG, "edit")]

    row = await temp_db.fetch_one(
        "SELECT source_asset_id, operation, preset, target_bytes FROM produced_files"
        " WHERE asset_id = ?",
        (located.asset_id,),
    )
    assert row is not None
    assert str(row["source_asset_id"]) == original.asset.id
    assert str(row["operation"]) == "resize"
    assert row["preset"] is None and row["target_bytes"] is None

    produced = await temp_db.fetch_one(
        "SELECT d.actor_kind, d.actor_id, d.object_id, d.object_name, s.subject_id, s.name"
        " FROM workbench_decisions d JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'produced'",
    )
    assert produced is not None
    assert (produced["actor_kind"], produced["actor_id"]) == ("user", admin.id)
    assert (produced["subject_id"], produced["object_id"]) == (located.asset_id, original.asset.id)
    assert produced["name"] and produced["object_name"]


async def test_the_copy_and_its_original_are_not_offered_as_a_duplicate_pair(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="half")],
        filename="photo-rotated-180.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    located = await content_store.location_at(managed.root.id, "photo-rotated-180.jpg")
    assert located is not None
    assert duplicates.pairs == [(original.asset.id, located.asset_id)]
    assert reindexer.touched_ids == [located.asset_id]


async def test_whatever_a_new_file_is_worth_starting_is_started(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="left")],
        filename="photo-rotated-left.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
        follow_on=("probe",),
    )

    queued = await temp_db.fetch_all("SELECT type FROM jobs WHERE type = 'probe'")
    assert len(queued) == 1


async def test_a_copy_whose_bytes_are_already_in_the_library_records_nothing(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    class Identical(FakeFfmpeg):
        async def run(self, argv: list[str], **_: Any) -> bytes:
            Path(argv[-1]).write_bytes(self.source.read_bytes())
            return b""

    monkeypatch.setattr(job_module, "run_tool", Identical(CORPUS / "accepted.jpg").run)
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="right")],
        filename="photo-rotated-right.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    assert duplicates.pairs == []
    assert await temp_db.fetch_all("SELECT id FROM produced_files") == []


async def test_an_encoder_that_writes_nothing_says_so_rather_than_failing_later(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    async def writes_nothing(argv: list[str], **_: Any) -> bytes:
        return b""

    monkeypatch.setattr(job_module, "run_tool", writes_nothing)
    with pytest.raises(ProductionFailed, match=r"^Sift couldn't create the new file"):
        await run_edit(
            asset_id=original.asset.id,
            steps=[step(operation="rotate", turn="right")],
            filename="photo-rotated-right.jpg",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            editor=editor,
            duplicates=duplicates,
            reindexer=reindexer,
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )
    assert not list(managed.path.glob("photo-rotated-right*"))


async def test_an_account_deleted_while_its_job_waited_is_said_plainly(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await temp_db.execute("DELETE FROM users WHERE id = ?", (admin.id,))
    with pytest.raises(ProductionFailed, match="doesn't exist anymore"):
        await run_edit(
            asset_id=original.asset.id,
            steps=[step(operation="rotate", turn="right")],
            filename="photo-rotated-right.jpg",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            editor=editor,
            duplicates=duplicates,
            reindexer=reindexer,
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )


async def test_a_disk_with_no_room_is_refused_before_anything_is_written(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import shutil

    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    monkeypatch.setattr(
        shutil, "disk_usage", lambda _: type("Usage", (), {"free": 0, "total": 0, "used": 0})()
    )
    with pytest.raises(WaitingForSpace, match=r"^The disk needs more than \d"):
        await run_edit(
            asset_id=original.asset.id,
            steps=[step(operation="rotate", turn="right")],
            filename="photo-rotated-right.jpg",
            admin=admin,
            settings=settings,
            access=access,
            organizer=organizer,
            editor=editor,
            duplicates=duplicates,
            reindexer=reindexer,
            temp_db=temp_db,
            content_store=content_store,
            job_queue=job_queue,
        )


async def test_a_cut_is_built_as_a_copy_and_lands_in_the_source_container(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "video.mkv", source="accepted.mkv")

    fake = ffmpeg(CORPUS / "accepted.mkv")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="trim", start_ms=1_000, duration_ms=2_000)],
        filename="video-trimmed.mkv",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    argv = fake.calls[0]
    assert argv[argv.index("-c:v") + 1] == "copy"
    assert argv[argv.index("-c:a") + 1] == "copy"
    assert "libx264" not in argv
    assert argv[argv.index("-f") + 1] == "matroska"


async def test_a_gif_is_built_by_its_own_command_rather_than_as_a_cut(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "video.mp4", source="accepted.mp4")

    fake = ffmpeg(CORPUS / "accepted_animated.webp")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="gif", start_ms=1_000, duration_ms=2_000)],
        gif_format="webp",
        filename="video-gif-from-1s.webp",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    argv = fake.calls[0]
    assert argv[argv.index("-f") + 1] == "webp"
    assert "-an" in argv, "a GIF was built carrying a sound track it cannot hold"
    assert argv[argv.index("-loop") + 1] == "0"
    assert "copy" not in argv, "a GIF was built as a stream copy"


async def test_a_payload_naming_an_edit_sift_does_not_know_is_refused(
    job_queue: JobQueue, content_store: ContentStore
) -> None:
    job = await claimed_edit(
        job_queue,
        asset_id="01HX0000000000000000000009",
        actor_id="01HX000000000000000000000A",
        steps=[step(operation="colourize")],
        filename="x.jpg",
    )
    with pytest.raises(
        ProductionFailed, match=r"Sift couldn't apply these edits\. Edit the file again\."
    ):
        job_module._read_edit(a_context(job, content=content_store, queue=job_queue))


@pytest.mark.parametrize(
    ("carried", "read"),
    [
        ({"gif_format": "webp"}, "webp"),
        ({"animation_format": "avif"}, "gif"),
        ({}, "gif"),
    ],
)
async def test_the_gif_format_is_read_from_its_one_name(
    job_queue: JobQueue, content_store: ContentStore, carried: dict[str, str], read: str
) -> None:
    job = await claimed_edit(
        job_queue,
        asset_id="01HX0000000000000000000009",
        actor_id="01HX000000000000000000000A",
        steps=[step(operation="gif", start_ms=0, duration_ms=1_000)],
        filename="x.gif",
        **carried,
    )
    edit = job_module._read_edit(a_context(job, content=content_store, queue=job_queue))
    assert edit.gif_format == read


async def test_a_payload_with_no_edits_in_it_at_all_is_refused(
    job_queue: JobQueue, content_store: ContentStore
) -> None:
    job = await claimed_edit(
        job_queue,
        asset_id="01HX0000000000000000000009",
        actor_id="01HX000000000000000000000A",
        steps=[],
        filename="x.jpg",
    )
    with pytest.raises(ProductionFailed, match="which edits to apply"):
        job_module._read_edit(a_context(job, content=content_store, queue=job_queue))


async def test_several_operations_become_one_chain_and_one_file(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    fake = ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[
            step(operation="crop", left=0, top=0, width=8, height=8),
            step(operation="rotate", turn="mirror"),
        ],
        filename="photo-edited.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    assert len(fake.calls) == 1, "several operations must not be several runs of the tool"
    argv = fake.calls[0]
    assert argv[argv.index("-vf") + 1] == "crop=8:8:0:0,hflip"

    located = await content_store.location_at(managed.root.id, "photo-edited.jpg")
    assert located is not None
    row = await temp_db.fetch_one(
        "SELECT operation FROM produced_files WHERE asset_id = ?", (located.asset_id,)
    )
    assert row is not None
    assert str(row["operation"]) == "edit"


async def test_a_photograph_a_camera_turned_is_put_upright_before_anything_else(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    fake = ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="crop", left=0, top=0, width=8, height=8)],
        quarter_turns=1,
        mirrored=True,
        filename="photo-cropped-8x8.jpg",
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
    )

    argv = fake.calls[0]
    assert argv[argv.index("-vf") + 1] == "hflip,transpose=1,crop=8:8:0:0"


async def test_the_extra_job_runs_ONLY_where_the_request_asked_for_it(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="left")],
        filename="photo-rotated-left.jpg",
        as_loop=False,
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
        also_if_asked=("loop_whole",),
    )

    queued = await temp_db.fetch_all("SELECT type FROM jobs WHERE type = 'loop_whole'")
    assert queued == [], "an ordinary edit put a row on the Loops screen"


async def test_the_extra_job_DOES_run_where_it_was_asked_for(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")

    ffmpeg(CORPUS / "accepted.jpg")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="rotate", turn="left")],
        filename="photo-rotated-left.jpg",
        as_loop=True,
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
        also_if_asked=("loop_whole",),
    )

    queued = await temp_db.fetch_all("SELECT type FROM jobs WHERE type = 'loop_whole'")
    assert len(queued) == 1


async def test_the_extra_job_is_told_WHICH_PIECE_OF_WHAT_this_file_is(
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    settings: Settings,
    access: Repository,
    organizer: Organizer,
    editor: EditService,
    duplicates: FakeDuplicates,
    reindexer: FakeReindexer,
    temp_db: Database,
    content_store: ContentStore,
    job_queue: JobQueue,
    ffmpeg: Callable[..., FakeFfmpeg],
) -> None:
    original = await add_file(managed, "video.mkv", source="accepted.mkv")

    ffmpeg(CORPUS / "accepted.mkv")
    await run_edit(
        asset_id=original.asset.id,
        steps=[step(operation="clip", start_ms=8_000, duration_ms=4_000)],
        filename="video-from-8s.mkv",
        as_loop=True,
        admin=admin,
        settings=settings,
        access=access,
        organizer=organizer,
        editor=editor,
        duplicates=duplicates,
        reindexer=reindexer,
        temp_db=temp_db,
        content_store=content_store,
        job_queue=job_queue,
        also_if_asked=("loop_whole",),
    )

    (row,) = await temp_db.fetch_all("SELECT payload FROM jobs WHERE type = 'loop_whole'")
    payload = json.loads(str(row["payload"]))
    assert payload["duration_ms"] == 4_000
    assert payload["cut_from_asset_id"] == original.asset.id
    assert payload["cut_from_start_ms"] == 8_000
