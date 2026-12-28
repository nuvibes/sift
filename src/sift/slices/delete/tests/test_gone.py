# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entries for files gone from disk: what is counted, and what the task may remove.

The task removes tags and ratings for good, so most of this is about what it must NOT take: a file
that is there after all, a folder that does not answer, a drive that is not mounted.
"""

from __future__ import annotations

import os
import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.job_lines import plain
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, still_there
from sift.kernel.db import Database
from sift.kernel.jobs import JobCanceled, JobContext, JobQueue, SystemCapabilities
from sift.kernel.paths import PathEscape
from sift.kernel.tidy import CLEAR_GONE, GoneFiles, LeftoverPlace, Resources, job_of
from sift.slices.delete import gone
from sift.slices.delete.refusals import NotAllowed
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import Library
from sift.testing.fixtures import create_user

Add = Callable[..., Any]
Run = Callable[..., Any]


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, role=Role.ADMIN)


@pytest.fixture
def clear(
    deleter: Deleter,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    admin: Viewer,
    clean_handlers: None,
) -> Run:
    """Run the task as that admin's press does; answers with the note it left."""
    gone.register_handlers(
        deleter=deleter, content=content_store, library=library_store, access=access
    )

    async def run(requested_by: str | None = None) -> str | None:
        job_id = await job_queue.enqueue(CLEAR_GONE, {}, requested_by=requested_by or admin.id)
        job = await job_queue.claim("worker")
        assert job is not None
        assert job.id == job_id
        context = JobContext(
            job=job, worker_id="worker", queue=job_queue, capabilities=capabilities
        )
        await gone.clear_gone(
            context, deleter=deleter, content=content_store, library=library_store, access=access
        )
        left = await job_queue.get(job_id)
        assert left is not None
        await job_queue.complete(job_id, "worker")
        return left.note

    return run


async def _missing(content: ContentStore, asset_id: str) -> None:
    for place in await content.locations(asset_id):
        await content.mark_missing(place.id)


async def _deleted(content: ContentStore, library: Library, rel_path: str, asset_id: str) -> None:
    """Somebody deleted the file, and a scan has been past since."""
    (library.path / rel_path).unlink()
    await _missing(content, asset_id)


@pytest.fixture
def resources(temp_db: Database, settings: Settings) -> Resources:
    return Resources(database=temp_db, settings=settings)


async def test_the_count_names_each_library_folder(
    managed: Library,
    library_store: LibraryStore,
    add_file: Add,
    content_store: ContentStore,
    resources: Resources,
    tmp_path: Path,
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    second = Library(
        root=await library_store.create_root(name="Pictures", abs_path=other), path=other
    )
    one = await add_file(managed, "a.mp4")
    await add_file(managed, "stays.png", "accepted.png")
    two = await add_file(second, "b.jpg", "accepted.jpg")
    both = await add_file(second, "c.mp4")
    assert both.asset.id == one.asset.id
    await _missing(content_store, one.asset.id)
    await _missing(content_store, two.asset.id)

    found = await GoneFiles(resources).survey()

    # The file recorded in both folders is one entry, and stands in each folder's figure.
    assert found.count == 2
    tops = [await library_store.folder_at(one.root.id, "") for one in (second, managed)]
    pictures, videos = [one.id if one else None for one in tops]
    assert None not in (pictures, videos)
    assert found.places == (
        LeftoverPlace("Pictures", 2, pictures),
        LeftoverPlace("Videos", 1, videos),
    )
    assert await content_store.existing_ids([one.asset.id, two.asset.id]) == {
        one.asset.id,
        two.asset.id,
    }


async def test_a_file_with_a_copy_left_is_not_counted(
    managed: Library, add_file: Add, content_store: ContentStore, resources: Resources, clear: Run
) -> None:
    one = await add_file(managed, "a.mp4")
    await add_file(managed, "copy.mp4")
    places = await content_store.locations(one.asset.id)
    await content_store.mark_missing(next(p.id for p in places if p.rel_path == "a.mp4"))

    assert (await GoneFiles(resources).survey()).count == 0
    assert await clear() == "Nothing to delete."
    assert len(await content_store.locations(one.asset.id)) == 2


async def test_an_entry_goes_once_its_file_is_proved_gone(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    temp_db: Database,
    clear: Run,
) -> None:
    going = await add_file(managed, "a.mp4")
    staying = await add_file(managed, "b.jpg", "accepted.jpg")
    await _deleted(content_store, managed, "a.mp4", going.asset.id)

    assert await clear() == "Deleted 1 entry."
    assert await content_store.get(going.asset.id) is None
    assert await content_store.get(staying.asset.id) is not None
    # A file that comes back is imported again, so nothing is remembered against it.
    kept_out = await temp_db.fetch_all("SELECT * FROM scan_rejections")
    assert list(kept_out) == []


async def test_a_file_that_is_there_after_all_keeps_its_entry(
    managed: Library, add_file: Add, content_store: ContentStore, clear: Run
) -> None:
    one = await add_file(managed, "a.mp4")
    await _missing(content_store, one.asset.id)

    assert await clear() == "Nothing to delete. Kept 1 entry whose files may still be on disk."
    assert await content_store.get(one.asset.id) is not None


async def test_a_folder_that_does_not_answer_is_skipped(
    managed: Library, add_file: Add, content_store: ContentStore, clear: Run
) -> None:
    one = await add_file(managed, "a.mp4")
    await _missing(content_store, one.asset.id)
    shutil.rmtree(managed.path)

    assert await clear() == "Nothing to delete. Skipped 1 entry in Videos, which didn't answer."
    assert await content_store.get(one.asset.id) is not None


async def test_an_empty_folder_is_a_drive_that_is_not_mounted(
    managed: Library, add_file: Add, content_store: ContentStore, clear: Run
) -> None:
    one = await add_file(managed, "a.mp4")
    await _deleted(content_store, managed, "a.mp4", one.asset.id)

    assert "Skipped 1 entry in Videos" in (await clear() or "")
    assert await content_store.get(one.asset.id) is not None


async def test_one_silent_folder_holds_an_entry_the_other_would_give_up(
    managed: Library,
    library_store: LibraryStore,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    tmp_path: Path,
) -> None:
    away = tmp_path / "away"
    away.mkdir()
    second = Library(root=await library_store.create_root(name="Away", abs_path=away), path=away)
    one = await add_file(managed, "a.mp4")
    await add_file(second, "a.mp4")
    await add_file(managed, "stays.jpg", "accepted.jpg")
    await _deleted(content_store, managed, "a.mp4", one.asset.id)
    shutil.rmtree(away)

    assert "Skipped 1 entry in Away" in (await clear() or "")
    assert await content_store.get(one.asset.id) is not None


async def test_the_pictures_of_a_deleted_archive_go_and_the_archive_is_asked_once(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    temp_db: Database,
    clear: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_file(managed, "stays.mp4")
    for name, source in (("1.jpg", "accepted.jpg"), ("2.png", "accepted.png")):
        one = await add_file(managed, f"set.zip/{name}", source)
        await temp_db.execute(
            "UPDATE asset_locations SET archive_rel_path = 'set.zip', member_path = ?"
            " WHERE asset_id = ?",
            (name, one.asset.id),
        )
        await _missing(content_store, one.asset.id)
    shutil.rmtree(managed.path / "set.zip")
    asked: list[str] = []

    def looked(path: Path, root_abs: Path) -> bool:
        asked.append(path.name)
        return still_there.gone(path, root_abs)

    monkeypatch.setattr(gone, "gone", looked)
    # Asked one at a time here, as two looks at one archive may start before either has answered.
    monkeypatch.setattr(gone, "LOOKS", 1)

    assert await clear() == "Deleted 2 entries."
    assert asked == ["set.zip"]


async def test_a_picture_still_inside_its_archive_keeps_its_entry(
    managed: Library, add_file: Add, content_store: ContentStore, temp_db: Database, clear: Run
) -> None:
    one = await add_file(managed, "pulled/1.jpg", "accepted.jpg")
    with zipfile.ZipFile(managed.path / "set.zip", "w") as archive:
        archive.writestr("1.jpg", b"inside")
    await temp_db.execute(
        "UPDATE asset_locations SET archive_rel_path = 'set.zip', member_path = '1.jpg'"
        " WHERE asset_id = ?",
        (one.asset.id,),
    )
    await _missing(content_store, one.asset.id)

    assert "Kept 1 entry" in (await clear() or "")
    assert await content_store.get(one.asset.id) is not None


async def test_a_copy_back_since_it_was_looked_for_is_left(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    deleter: Deleter,
    access: Repository,
    admin: Viewer,
) -> None:
    """A scan may mark a file present between the look and the removal."""
    one = await add_file(managed, "a.mp4")
    viewer = await access.load_viewer(admin.id, show_hidden=True)
    assert viewer is not None

    done = await deleter.remove_many([one.asset.id], mode="sift", actor=viewer, gone=True)

    assert done.removed == 0
    assert await content_store.get(one.asset.id) is not None


async def test_every_page_is_worked_past_the_ones_it_keeps(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gone, "PAGE", 1)
    kept = await add_file(managed, "a.mp4")
    await _missing(content_store, kept.asset.id)
    for name, source in (("b.jpg", "accepted.jpg"), ("c.png", "accepted.png")):
        one = await add_file(managed, name, source)
        await _deleted(content_store, managed, name, one.asset.id)

    assert await clear() == "Deleted 2 entries. Kept 1 entry whose files may still be on disk."


async def test_a_cancel_stops_it_before_the_next_page(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await add_file(managed, "stays.jpg", "accepted.jpg")
    one = await add_file(managed, "a.mp4")
    await _deleted(content_store, managed, "a.mp4", one.asset.id)

    async def canceled(_self: JobContext) -> None:
        raise JobCanceled("canceled")

    monkeypatch.setattr(JobContext, "raise_if_canceled", canceled)
    with pytest.raises(JobCanceled):
        await clear()
    assert await content_store.get(one.asset.id) is not None


async def test_a_guest_or_nobody_clears_nothing(
    managed: Library, add_file: Add, content_store: ContentStore, clear: Run
) -> None:
    await add_file(managed, "stays.jpg", "accepted.jpg")
    one = await add_file(managed, "a.mp4")
    await _deleted(content_store, managed, "a.mp4", one.asset.id)

    assert await clear(requested_by="nobody") == (
        "The person who asked for this delete no longer exists, so Sift stopped the delete."
    )
    assert await content_store.get(one.asset.id) is not None


async def test_the_press_hands_it_to_the_task(resources: Resources) -> None:
    assert job_of(GoneFiles.name) == CLEAR_GONE
    assert job_of("stranded-assets") is None
    assert await GoneFiles(resources).run() == 0


async def test_a_file_sift_may_not_look_at_keeps_its_entry(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Being refused an answer is not the answer "no"."""
    one = await add_file(managed, "a.mp4")
    await _missing(content_store, one.asset.id)
    real = os.stat

    def refused(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if str(path).endswith("a.mp4"):
            raise PermissionError(13, "access denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refused)
    assert "Kept 1 entry" in (await clear() or "")
    assert await content_store.get(one.asset.id) is not None


async def test_a_place_that_will_not_resolve_keeps_its_entry(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = await add_file(managed, "a.mp4")
    await _missing(content_store, one.asset.id)

    async def outside(*_: object) -> bool:
        raise PathEscape("outside the folder")

    monkeypatch.setattr(gone, "still_there", outside)
    assert "Kept 1 entry" in (await clear() or "")
    assert await content_store.get(one.asset.id) is not None


async def test_an_entry_this_user_may_not_delete_is_kept_and_said(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    temp_db: Database,
) -> None:
    await add_file(managed, "stays.jpg", "accepted.jpg")
    one = await add_file(managed, "a.mp4")
    await _deleted(content_store, managed, "a.mp4", one.asset.id)
    guest = await create_user(temp_db, role=Role.GUEST)

    # A guest sees nothing nobody shared with them, so the file is refused before the role is.
    with pytest.raises(NotAllowed):
        await clear(requested_by=guest.id)
    assert await content_store.get(one.asset.id) is not None
    assert (
        plain(gone._note(gone._Cleared(refused=2)))
        == "Nothing to delete. Kept 2 entries you can't delete."
    )


async def test_the_handler_claimed_at_start_is_this_task(
    clear: Run, job_queue: JobQueue, capabilities: SystemCapabilities, admin: Viewer
) -> None:
    from sift.kernel.jobs.registry import registered_handlers

    await job_queue.enqueue(CLEAR_GONE, {}, requested_by=admin.id)
    job = await job_queue.claim("worker")
    assert job is not None
    context = JobContext(job=job, worker_id="worker", queue=job_queue, capabilities=capabilities)
    await registered_handlers()[CLEAR_GONE](context)
    left = await job_queue.get(job.id)
    assert left is not None
    assert left.note == "Nothing to delete."


async def test_the_count_it_has_looked_at_is_said_while_it_runs(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Maintenance draws the count beside its bar from the task's note until the last note
    replaces it with what was done."""
    going = await add_file(managed, "a.mp4")
    await add_file(managed, "b.jpg", "accepted.jpg")
    await _deleted(content_store, managed, "a.mp4", going.asset.id)
    said: list[str] = []
    real = JobContext.set_note

    async def noting(self: JobContext, note: str) -> None:
        said.append(note)
        await real(self, note)

    monkeypatch.setattr(JobContext, "set_note", noting)
    assert await clear() == "Deleted 1 entry."
    assert said[0] == "Looked at 1 of 1 entry."


@pytest.mark.parametrize("silent", ["the folder", "the file"])
async def test_an_entry_whose_drive_stopped_answering_keeps_its_entry(
    managed: Library,
    add_file: Add,
    content_store: ContentStore,
    clear: Run,
    silent: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    going = await add_file(managed, "a.mp4")
    await add_file(managed, "b.jpg", "accepted.jpg")
    await _deleted(content_store, managed, "a.mp4", going.asset.id)
    real = lanes.ask

    async def ask(path: Path, question: Callable[[], Any]) -> Any:
        if silent == "the folder" or path.name == "a.mp4":
            raise lanes.StoppedAnswering(path, "share")
        return await real(path, question)

    monkeypatch.setattr(lanes, "ask", ask)
    said = await clear()
    assert said is not None and said.startswith("Nothing to delete.")
    assert ("which didn't answer" in said) is (silent == "the folder")
    assert await content_store.get(going.asset.id) is not None
