# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large delete as a task: small writes, a stop that leaves nothing half done, and its count."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.job_lines import Counted, lines_for, plain
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.config import get_settings
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import (
    STOP_TO_HAND_BACK,
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    SystemCapabilities,
    job_context,
)
from sift.kernel.jobs.workspaces import Workspaces
from sift.slices.delete import gone, service, task
from sift.slices.delete.service import Deleter, Removal
from sift.slices.delete.tests.conftest import CORPUS, Library
from sift.slices.delete.unlinking import PAGE_FILES, PAGE_FIRST
from sift.testing.fixtures import create_user
from sift.testing.library import hidden_row

Add = Callable[..., Any]


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


@pytest.fixture
def context_of(
    deleter: Deleter,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    job_queue: JobQueue,
    tmp_path: Path,
    admin: Viewer,
    clean_handlers: None,
) -> Callable[..., Any]:
    """A claimed delete task, as the press hands it on, with a workspace of its own."""
    gone.register_handlers(
        deleter=deleter, content=content_store, library=library_store, access=access
    )
    capabilities = SystemCapabilities(
        content=content_store, library=library_store, workspaces=Workspaces(tmp_path / "work")
    )

    async def build(asset_ids: list[str], mode: str = "disk") -> JobContext:
        job_id = await task.start(job_queue, asset_ids, mode=mode, actor=admin)  # type: ignore[arg-type]
        job = await job_queue.claim("worker")
        assert job is not None and job.id == job_id
        return JobContext(job=job, worker_id="worker", queue=job_queue, capabilities=capabilities)

    return build


async def _files(add_file: Add, library: Library, count: int) -> list[str]:
    ids = []
    for nth in range(count):
        added = await add_file(library, f"clip{nth}.mp4")
        ids.append(added.asset.id)
    return ids


async def _run(context: JobContext, deleter: Deleter, access: Repository) -> None:
    await task.delete_files(context, deleter=deleter, access=access)


async def test_a_task_deletes_every_file_and_says_so(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
    add_file: Add,
) -> None:
    ids = [
        (
            await add_file(managed, f"one{nth}.mp4", "accepted.mp4" if nth % 2 else "accepted.webm")
        ).asset.id
        for nth in range(2)
    ]
    context = await context_of(ids)

    await _run(context, deleter, access)

    job = await job_queue.get(context.job.id)
    assert job is not None
    assert job.note == "Deleted 2 files from disk."
    assert job.progress == 1.0
    assert not [one for one in managed.path.iterdir() if one.is_file()]
    assert await deleter.gone_of(ids) == ids


async def test_a_page_of_many_files_is_written_in_more_than_one_write(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    real = content_store.forget_locations

    async def counted(location_ids: Any, **options: Any) -> list[str]:
        calls.append(len(location_ids))
        return await real(location_ids, **options)

    monkeypatch.setattr(content_store, "forget_locations", counted)
    ids = await _many(content_store, managed, 30)

    done = await deleter.remove_many(ids, mode="sift", actor=admin)

    assert done.removed == 30
    assert len(calls) >= 2
    assert calls[0] == PAGE_FIRST


async def _many(content: ContentStore, library: Library, count: int) -> list[str]:
    """`count` files, each with bytes of its own, so each is a file and not a copy of another."""
    ids = []
    for nth in range(count):
        target = library.path / f"many{nth}.mp4"
        target.write_bytes((CORPUS / "accepted.mp4").read_bytes() + nth.to_bytes(4, "big"))
        verified = verify_ingress(target, origin=Origin.SCAN, settings=get_settings())
        ingested = await content.ingest(verified, root_id=library.root.id, rel_path=target.name)
        ids.append(ingested.asset.id)
    return ids


async def test_a_stop_hands_back_the_files_not_reached(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
) -> None:
    ids = await _many(content_store, managed, 40)
    context = await context_of(ids, "sift")
    context.told_to_stop(STOP_TO_HAND_BACK)

    with pytest.raises(JobCanceled):
        await _run(context, deleter, access)

    job = await job_queue.get(context.job.id)
    assert job is not None
    left = job.payload["asset_ids"]
    assert len(left) == 40 - PAGE_FILES
    assert job.payload["removed"] == PAGE_FILES
    assert job.payload["total"] == 40
    assert await deleter.gone_of(ids) == ids[:PAGE_FILES]


async def test_a_copy_unlinked_before_a_stop_is_forgotten_and_one_moved_is_kept(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
) -> None:
    """Sift stopped between the unlink and the write that forgets it: the next stretch finds the
    copy on its list and not on the disk, so it went. A copy not on the list that is not there
    moved, and keeps its entry."""
    ids = await _many(content_store, managed, 2)
    ours_list = await content_store.locations(ids[0])
    moved_list = await content_store.locations(ids[1])
    (managed.path / ours_list[0].filename).unlink()
    (managed.path / moved_list[0].filename).rename(managed.path / "elsewhere.bin")
    context = await context_of(ids)
    journal = context.workspace / "unlinking.json"
    journal.write_text(json.dumps([ours_list[0].id]), encoding="utf-8")

    with pytest.raises(JobFailedPermanently):
        await _run(context, deleter, access)

    assert await deleter.gone_of(ids) == [ids[0]]
    job = await job_queue.get(context.job.id)
    assert job is not None
    assert job.note == (
        "Deleted 1 file from disk. 1 has moved or is gone. If a file was moved, the next scan finds it."
    )
    assert json.loads(journal.read_text(encoding="utf-8")) == []
    assert (managed.path / "elsewhere.bin").exists()


async def test_a_second_stop_still_knows_what_the_first_stretch_unlinked(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    managed: Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The list a stretch was handed stays on the disk until the task is done, whatever page it
    writes down next."""
    ids = await _many(content_store, managed, PAGE_FILES + 1)
    last = await content_store.locations(ids[-1])
    (managed.path / last[0].filename).unlink()
    context = await context_of(ids)
    journal = context.workspace / "unlinking.json"
    journal.write_text(json.dumps([last[0].id]), encoding="utf-8")
    seen: list[list[str]] = []
    real = task._write_journal

    def written(path: Path, location_ids: list[str]) -> None:
        seen.append(location_ids)
        real(path, location_ids)

    monkeypatch.setattr(task, "_write_journal", written)
    await _run(context, deleter, access)

    assert all(last[0].id in one for one in seen[:-1])
    assert seen[-1] == []
    assert await deleter.gone_of(ids) == ids


@pytest.mark.parametrize("mode", ["disk", "sift"])
async def test_a_page_whose_files_lost_their_last_copy_since_is_counted_and_ends_nothing(
    mode: Any,
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
) -> None:
    """Checked as allowed, then forgotten by a scan before their page was reached."""
    ids = await _many(content_store, managed, 2)
    await temp_db.execute("DELETE FROM asset_locations")
    tally = service._Tally(0, 0, None, None, False)

    assert await deleter.carry_out(ids, mode=mode, actor=admin, tally=tally) == 2

    assert (tally.removed, tally.skipped, tally.moved) == (0, 2, 2)


async def test_the_journal_lists_the_copies_before_any_goes(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The list is on the disk before the first unlink, and cleared once the write has landed."""
    ids = await _many(content_store, managed, 3)
    written: list[list[str]] = []
    seen_at_unlink: list[int] = []
    real = service._unlink

    def unlink(target: Path) -> None:
        seen_at_unlink.append(len(written))
        real(target)

    monkeypatch.setattr(service, "_unlink", unlink)

    async def journal(location_ids: list[str]) -> None:
        written.append(location_ids)

    tally = service._Tally(0, 0, None, None, False)
    await deleter.carry_out(ids, mode="disk", actor=admin, tally=tally, journal=journal)

    assert len(written[0]) == 3
    assert written[-1] == []
    assert seen_at_unlink and min(seen_at_unlink) >= 1


@pytest.mark.parametrize(
    ("removal", "mode", "said"),
    [
        (Removal(3, 0, None, None, False), "disk", "Deleted 3 files from disk."),
        (Removal(1, 0, None, None, False), "sift", "Removed 1 file from Sift. It stays on disk."),
        (Removal(2, 0, None, None, False), "sift", "Removed 2 files from Sift. They stay on disk."),
        (Removal(0, 0, None, None, False), "disk", "Nothing was deleted."),
        (
            Removal(2, 3, "x", "Those can't.", False, in_use=1, moved=1),
            "disk",
            "Deleted 2 files from disk. 1 has moved or is gone. If a file was moved, the next scan finds it. "
            "1 file is open in another program and stayed. 1 file failed for another reason.",
        ),
        (
            Removal(2, 2, "One can't.", "Those can't.", False),
            "disk",
            "Deleted 2 files from disk. 2 files failed. Those can't.",
        ),
    ],
)
def test_the_note_says_what_went_and_why_the_rest_stayed(
    removal: Removal, mode: Any, said: str
) -> None:
    assert plain(task.note_of(removal, mode)) == said


@pytest.mark.parametrize(
    ("removal", "said"),
    [
        (Removal(3, 0, None, None, False), None),
        (
            Removal(1, 2, None, None, False, in_use=2),
            "2 files failed. 2 are open in another program and stayed.",
        ),
        (
            Removal(0, 1, None, None, False, in_use=1, in_use_by_sift=True),
            "1 file failed. 1 file is open in Sift, for a task or a player, and stayed.",
        ),
        (
            Removal(1, 2, None, None, False, in_use=2, in_use_by_sift=True),
            "2 files failed. 2 are open in Sift, for a task or a player, and stayed.",
        ),
        (Removal(0, 1, "One can't.", "Those can't.", False), "1 file failed. One can't."),
        (Removal(1, 1_200, None, None, False), "1,200 files failed."),
    ],
)
def test_a_delete_that_kept_files_fails_with_their_count(removal: Removal, said: str) -> None:
    failed = task.failed_of(removal)
    assert (None if failed is None else plain(failed)) == said


@pytest.mark.parametrize(
    ("count", "mode", "said"),
    [
        (1, "disk", "Delete 1 file from disk"),
        (2_400, "disk", "Delete 2,400 files from disk"),
        (3, "sift", "Remove 3 files from Sift"),
    ],
)
def test_a_delete_is_titled_in_its_confirms_words(count: int, mode: Any, said: str) -> None:
    assert plain(task.title_of(count, mode)) == said


async def test_the_task_is_titled_and_fails_when_a_file_stayed(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    managed: Library,
) -> None:
    ids = await _many(content_store, managed, 2)
    moved = await content_store.locations(ids[1])
    (managed.path / moved[0].filename).rename(managed.path / "elsewhere.bin")
    context = await context_of(ids)
    assert context.job.payload["title"] == "Delete 2 files from disk"

    with pytest.raises(JobFailedPermanently) as failed:
        await _run(context, deleter, access)

    assert str(failed.value) == (
        "1 file failed. 1 has moved or is gone. If a file was moved, the next scan finds it."
    )


def test_a_stopped_task_says_what_it_did_not_reach() -> None:
    said = task.note_of(Removal(1, 0, None, None, False), "disk", left=4)
    assert plain(said) == "Deleted 1 file from disk. Stopped with 4 files still to do."


async def test_a_task_whose_asker_is_no_longer_an_admin_deletes_nothing_and_says_so(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    job_queue: JobQueue,
    managed: Library,
    add_file: Add,
    temp_db: Database,
) -> None:
    ids = await _files(add_file, managed, 1)
    pressed = await context_of(ids)
    guest = await create_user(temp_db, role=Role.GUEST)
    asked = {**pressed.job.payload, "actor_id": guest.id}
    context = replace(pressed, job=replace(pressed.job, payload=asked))

    await _run(context, deleter, access)

    job = await job_queue.get(context.job.id)
    assert job is not None
    assert (
        job.note
        == "The person who asked for this delete is no longer an admin, so Sift stopped the delete."
    )
    assert (managed.path / "clip0.mp4").exists()
    assert await deleter.gone_of(ids) == []


@pytest.mark.parametrize(
    ("mode", "count"),
    [
        ("disk", "Deleted {n} of 40 files from disk."),
        ("sift", "Removed {n} of 40 files from Sift."),
    ],
)
async def test_the_row_counts_the_files_that_went_while_the_task_runs(
    mode: str,
    count: str,
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    managed: Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[tuple[str | None, float]] = []
    real = JobQueue.set_progress

    async def moved(
        self: JobQueue, job_id: str, worker_id: str, fraction: float, *, note: str | None = None
    ) -> bool:
        said.append((note, fraction))
        return await real(self, job_id, worker_id, fraction, note=note)

    monkeypatch.setattr(JobQueue, "set_progress", moved)
    monkeypatch.setattr(job_context, "PROGRESS_INTERVAL_SECONDS", 0.0)
    context = await context_of(await _many(content_store, managed, 40), mode)

    await _run(context, deleter, access)

    assert said == [(count.format(n=PAGE_FILES), PAGE_FILES / 40), (count.format(n=40), 1.0)]


async def _stored_twice(library: Library, content: ContentStore) -> list[str]:
    """Forty files, the first of them in three places and the second in two."""
    ids = await _many(content, library, 40)
    for nth, more in ((0, 2), (1, 1)):
        body = (library.path / f"many{nth}.mp4").read_bytes()
        for copy in range(more):
            target = library.path / f"many{nth}-copy{copy}.mp4"
            target.write_bytes(body)
            verified = verify_ingress(target, origin=Origin.SCAN, settings=get_settings())
            await content.ingest(verified, root_id=library.root.id, rel_path=target.name)
    return ids


async def test_the_note_counts_every_copy_that_left_the_disk(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    temp_db: Database,
    admin: Viewer,
    managed: Library,
) -> None:
    """And what a reader's locked Hidden held is left out of the copies as out of the files."""
    ids = await _stored_twice(managed, content_store)
    await temp_db.execute(*hidden_row("asset", ids[0], admin.id))
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    context = await context_of(ids)

    await _run(context, deleter, access)

    job = await job_queue.get(context.job.id)
    assert job is not None and job.note == "Deleted 43 copies of 40 files from disk."
    assert [one for one in managed.path.iterdir() if one.is_file()] == []
    shut = (await lines_for(temp_db, access, admin, {"row": job.payload}))["row"]
    assert text_of(shut.note) == "Deleted 40 copies of 39 files from disk."
    assert text_of(shut.title) == "Delete 39 files from disk"


async def test_a_canceled_delete_run_again_still_counts_the_copies_of_both_runs(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    managed: Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = await _stored_twice(managed, content_store)
    context = await context_of(ids)
    context.told_to_stop(STOP_TO_HAND_BACK)
    with pytest.raises(JobCanceled):
        await _run(context, deleter, access)
    job = await job_queue.get(context.job.id)
    assert job is not None and job.payload["extra"] == 3

    await _run(
        JobContext(job=job, worker_id="worker", queue=job_queue, capabilities=context.capabilities),
        deleter,
        access,
    )

    ended = await job_queue.get(context.job.id)
    assert ended is not None and ended.note == "Deleted 43 copies of 40 files from disk."


async def test_the_copies_of_a_page_cut_short_are_counted_by_the_next_run(
    context_of: Any,
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    job_queue: JobQueue,
    admin: Viewer,
    managed: Library,
) -> None:
    """The page was written down with its copies before the first of them went."""
    ids = await _stored_twice(managed, content_store)
    context = await context_of(ids)
    so_far = {"page": ids[:3], "page_extra": await deleter.extra_copies_of(ids[:3])}
    assert so_far["page_extra"] == {ids[0]: 2, ids[1]: 1}
    await deleter.remove_many(ids[:3], mode="disk", actor=admin)
    (context.workspace / "so_far.json").write_text(json.dumps(so_far), encoding="utf-8")

    await _run(context, deleter, access)

    ended = await job_queue.get(context.job.id)
    assert ended is not None and ended.note == "Deleted 43 copies of 40 files from disk."


@pytest.mark.parametrize(
    ("copies", "said"),
    [
        (1, "Deleted {n} file from disk."),
        (2, "Deleted both copies of {n} file from disk."),
        (3, "Deleted all 3 copies of {n} file from disk."),
    ],
)
async def test_one_file_that_went_is_named_with_its_copies(copies: int, said: str) -> None:
    gone = Removal(1, 0, None, None, False, went=("a",), ended=("a",), extra=copies - 1)

    (run,) = task.note_of(gone, "disk")

    assert isinstance(run, Counted)
    assert (run.count, run.one, run.ids) == (1, said, ("a",))
