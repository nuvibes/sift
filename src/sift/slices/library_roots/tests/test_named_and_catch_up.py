# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import errno
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.content.library import FolderRow
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    Ended,
    Ending,
    JobQueue,
)
from sift.kernel.ledger import Actor
from sift.slices.library_roots import catch_up, jobs, sweeping, walking
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import (
    VIDEO_SECONDS,
    RecordingReindexer,
    draw,
)
from sift.slices.library_roots.tests.test_jobs import (
    Context,
    assets_in,
    finished,
    scans_asked_for,
)


async def test_a_named_scan_takes_in_the_named_file_and_looks_at_nothing_else(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "named.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "other.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["named.mp4"]})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1, "the file that was not named was never looked at"


async def test_a_file_under_a_folder_named_with_a_tilde_is_scanned_by_name(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "~archive" / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    shape = jobs.naming(jobs.scan_shape(root.id), ["~archive/new.mp4"])
    context = await context_for(jobs.SCAN, shape)
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 1


async def test_a_named_scan_does_not_mark_the_rest_of_the_library_missing(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    content_store: ContentStore,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "old.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    before = [one.rel_path async for one in library_store.iter_locations_in_root(root.id)]
    assert before == ["old.mp4"], "the ordinary scan must have taken it in"

    (root_path / "old.mp4").unlink()
    draw(root_path / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    named = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["new.mp4"]})
    await jobs.scan(named, settings=settings, service=service, reindexer=reindexer)

    still_here = {one.rel_path async for one in library_store.iter_locations_in_root(root.id)}
    assert still_here == {"old.mp4", "new.mp4"}, (
        "the pass was told about one file and must have said nothing about the other"
    )


async def test_a_named_scan_still_notices_the_named_file_has_gone(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "here.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)

    (root_path / "here.mp4").unlink()
    named = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["here.mp4"]})
    await jobs.scan(named, settings=settings, service=service, reindexer=reindexer)

    present = [one.rel_path async for one in library_store.iter_locations_in_root(root.id)]
    assert present == [], "the named file was looked for, and it is not there"


async def test_a_named_scan_makes_the_folder_row_a_new_file_needs(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
) -> None:
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    (root_path / "fresh").mkdir()
    draw(root_path / "fresh" / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    named = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["fresh/new.mp4"]})
    await jobs.scan(named, settings=settings, service=service, reindexer=reindexer)

    folder = await library_store.folder_at(root.id, "fresh")
    assert folder is not None, "the folder row was made on the way in"
    present = [one.rel_path async for one in library_store.iter_locations_in_root(root.id)]
    assert "fresh/new.mp4" in present


async def test_the_catch_up_leaves_a_root_that_is_not_there_exactly_as_it_is(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    library_store: LibraryStore,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draw(root_path / "clips" / "kept.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)
    folders_before = sorted(one.rel_path for one in await library_store.folders_in_root(root.id))
    scans_before = await scans_asked_for(job_queue)

    def off(path: Path) -> OSError | None:
        return OSError(53, "The network path was not found")

    monkeypatch.setattr(jobs, "_root_answer", off)
    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    assert await scans_asked_for(job_queue) == scans_before, "nothing was walked or named"
    folders_after = sorted(one.rel_path for one in await library_store.folders_in_root(root.id))
    assert folders_after == folders_before


def test_the_root_is_answered_by_one_stat_and_only_a_folder_counts(tmp_path: Path) -> None:
    assert walking._root_answer(tmp_path) is None
    missing = walking._root_answer(tmp_path / "unplugged")
    assert isinstance(missing, OSError) and not isinstance(missing, NotADirectoryError)
    (tmp_path / "a-file").write_bytes(b"x")
    became_a_file = walking._root_answer(tmp_path / "a-file")
    assert isinstance(became_a_file, NotADirectoryError)
    assert became_a_file.errno == errno.ENOTDIR


@pytest.mark.parametrize(
    "named",
    [
        pytest.param("/etc/passwd", id="absolute"),
        pytest.param("../outside.mp4", id="parent"),
        pytest.param("clips/../../outside.mp4", id="climbing"),
    ],
)
async def test_a_named_scan_refuses_a_path_that_is_not_a_library_path(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
    named: str,
) -> None:
    with pytest.raises(ValueError):
        context = await context_for(jobs.SCAN, {"root_id": root.id, "paths": [named]})
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_the_scan_refuses_a_bad_path_even_when_the_queue_never_saw_it(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id, "paths": ["fine.mp4"]})
    context.payload["paths"] = ["../../outside.mp4"]

    with pytest.raises(ValueError):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_a_named_scan_refuses_more_paths_than_the_cap(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    too_many = [f"{index}.mp4" for index in range(jobs.MOST_NAMED_PATHS + 1)]
    context = await context_for(jobs.SCAN, {"root_id": root.id, "paths": too_many})
    with pytest.raises(ValueError):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)


async def test_a_named_scan_of_nothing_does_not_widen_into_a_walk(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "untouched.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    context = await context_for(jobs.SCAN, {"root_id": root.id, "paths": []})
    await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await assets_in(temp_db) == 0


@pytest.mark.parametrize("top", ["clips", "~clips"])
async def test_a_file_that_arrived_while_sift_was_off_is_found_and_named(
    top: str,
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / top / "old.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)

    draw(root_path / top / "arrived.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    asked = [payload for payload in await scans_asked_for(job_queue) if "paths" in payload]
    assert asked, "the pass must have asked for the file that arrived"
    named: set[str] = set()
    for payload in asked:
        carried = payload["paths"]
        assert isinstance(carried, list)
        named.update(carried)
    assert {one.removeprefix("./") for one in named} == {f"{top}/arrived.mp4"}, (
        "only the difference is named: the file that did not move is never mentioned again"
    )


async def test_a_catch_up_leaves_a_library_to_a_walk_of_it_already_coming(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "old.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)
    draw(root_path / "clips" / "arrived.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    await job_queue.enqueue(jobs.SCAN, {"root_id": root.id, "folder_id": "somewhere-else"})
    await job_queue.enqueue(jobs.SCAN, {"root_id": root.id})
    before = await scans_asked_for(job_queue)

    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    assert await scans_asked_for(job_queue) == before, "the walk coming takes the new file in"


async def test_a_library_where_nothing_moved_asks_for_nothing(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "two.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)
    before = len(await scans_asked_for(job_queue))

    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    assert len(await scans_asked_for(job_queue)) == before, (
        "nothing moved, so nothing was asked for"
    )


async def test_a_file_removed_while_sift_was_off_is_named_too(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "goes.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "clips" / "stays.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)

    (root_path / "clips" / "goes.mp4").unlink()

    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    named: set[str] = set()
    for payload in await scans_asked_for(job_queue):
        carried = payload.get("paths")
        if isinstance(carried, list):
            named.update(carried)
    assert named == {"clips/goes.mp4"}


async def test_a_new_folder_is_walked_rather_than_named(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    first = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(first, settings=settings, service=service, reindexer=reindexer)
    await finished(first)

    draw(root_path / "clips" / "deeper" / "new.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    catching_up = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(catching_up, service=service)

    asked = await scans_asked_for(job_queue)
    assert any("paths" not in payload for payload in asked), (
        "a folder Sift has never seen is walked, not named"
    )


async def test_the_catch_up_writes_down_what_it_saw_so_it_does_not_do_it_again(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    job_queue: JobQueue,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    (root_path / "clips" / "notes.txt").write_text("not media", encoding="utf-8")
    scanned = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(scanned, settings=settings, service=service, reindexer=reindexer)
    await finished(scanned)

    (root_path / "clips" / "more.txt").write_text("still not media", encoding="utf-8")

    first = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(first, service=service)
    folders = await library_store.folders_in_root(root.id)
    looked_at, _ = catch_up._folders_that_moved(root_path, folders)
    assert looked_at == [], (
        "a folder this pass examined must be written down, or the next start examines it again"
    )

    before = len(await scans_asked_for(job_queue))
    second = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(second, service=service)
    assert len(await scans_asked_for(job_queue)) == before, "and the second pass finds nothing"


async def test_an_unchanged_folder_is_ruled_out_by_its_timestamp_and_never_listed(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
) -> None:
    draw(root_path / "clips" / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    draw(root_path / "other" / "two.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    scanned = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(scanned, settings=settings, service=service, reindexer=reindexer)

    folders = await library_store.folders_in_root(root.id)
    assert folders, "the scan must have made folder rows"
    assert all(folder.seen_mtime is not None for folder in folders), (
        "a scan records what each directory looked like, or there is nothing to compare against"
    )

    moved, walk = catch_up._folders_that_moved(root_path, folders)
    assert moved == [], "nothing moved, so not one folder is opened"
    assert walk == set()

    draw(root_path / "clips" / "three.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)

    folders = await library_store.folders_in_root(root.id)
    moved, walk = catch_up._folders_that_moved(root_path, folders)
    assert [folder.rel_path for folder, _ in moved] == ["clips"], (
        "exactly the folder that changed, and no other"
    )


def _folder(rel_path: str, *, parent_id: str | None = "01HX0000000000000000000001") -> FolderRow:
    return FolderRow(
        id=new_id(),
        root_id="01HX0000000000000000000000",
        parent_id=parent_id,
        rel_path=rel_path,
        name=rel_path.rsplit("/", 1)[-1],
        seen_mtime=None,
    )


def test_a_named_path_that_does_not_resolve_inside_the_root_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "outside.mp4").write_bytes(b"x")
    root = tmp_path / "library"
    root.mkdir()

    looked = walking.look_at(root, ["../outside.mp4"])

    assert looked.files == ()
    assert looked.looked is True, "it positively looked, and found nothing it may open"


def test_a_named_path_that_is_not_worth_opening_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("not media", encoding="utf-8")
    (tmp_path / "clip.mp4").write_bytes(b"x")

    looked = walking.look_at(tmp_path, ["notes.txt", "clip.mp4"])

    assert [one.rel_path for one in looked.files] == ["clip.mp4"]


def test_a_named_path_that_has_gone_since_the_notification_is_left_out(tmp_path: Path) -> None:
    looked = walking.look_at(tmp_path, ["never-there.mp4"])

    assert looked.files == ()


def test_a_scan_payload_that_is_not_a_list_of_paths_is_refused(temp_db: Database) -> None:
    with pytest.raises(ValueError):
        jobs._named_paths(_a_context(temp_db, {"paths": "clip.mp4"}))
    with pytest.raises(ValueError):
        jobs._named_paths(_a_context(temp_db, {"paths": ["clip.mp4", 7]}))


def _a_context(database: Database, payload: dict[str, Any]) -> Any:

    class _Context:
        def __init__(self) -> None:
            self.payload = payload

    return _Context()


def test_a_folder_whose_row_will_not_resolve_is_stepped_over(tmp_path: Path) -> None:
    moved, walk = catch_up._folders_that_moved(tmp_path, [_folder("../outside")])

    assert moved == []
    assert walk == set()


def test_a_folder_that_cannot_be_looked_at_puts_its_PARENT_on_the_walking_list(
    tmp_path: Path,
) -> None:
    folder = _folder("clips", parent_id="01HX000000000000000000000P")

    moved, walk = catch_up._folders_that_moved(tmp_path, [folder])

    assert moved == []
    assert walk == {"01HX000000000000000000000P"}


def test_a_root_folder_that_cannot_be_looked_at_walks_nothing(tmp_path: Path) -> None:
    moved, walk = catch_up._folders_that_moved(tmp_path / "gone", [_folder("", parent_id=None)])

    assert (moved, walk) == ([], set())


def test_a_folder_that_cannot_be_listed_reports_no_differences(tmp_path: Path) -> None:
    assert catch_up._differences(tmp_path, _folder("not-there"), set(), set()) == (set(), False)


def test_only_media_and_unknown_SUBFOLDERS_count_as_a_difference(tmp_path: Path) -> None:
    inside = tmp_path / "clips"
    (inside / "known").mkdir(parents=True)
    (inside / "fresh").mkdir()
    (inside / "clip.mp4").write_bytes(b"x")
    (inside / "notes.txt").write_text("not media", encoding="utf-8")

    differences, structural = catch_up._differences(
        tmp_path, _folder("clips"), set(), {"clips/known"}
    )

    assert differences == {"clips/clip.mp4"}, (
        "the text file is not media, and folders are not files"
    )
    assert structural is True, "`fresh` is a folder Sift has no row for"

    settled, unchanged = catch_up._differences(
        tmp_path, _folder("clips"), {("clip.mp4", 1)}, {"clips/known", "clips/fresh"}
    )
    assert settled == set(), "a file already recorded at that size is not mentioned again"
    assert unchanged is False


async def test_a_catch_up_for_a_library_that_has_gone_says_so_rather_than_walking_nothing(
    context_for: Context, root: Root, library_store: LibraryStore, service: LibraryService
) -> None:
    await library_store.delete_root(root.id, actor=Actor.sift("folder"))

    context = await context_for(jobs.RECONCILE, {"root_id": root.id})
    with pytest.raises(walking.RootIsGone):
        await jobs.reconcile(context, service=service)


async def test_a_folder_already_getting_a_walk_is_not_also_named(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    library_store: LibraryStore,
    reindexer: RecordingReindexer,
    job_queue: JobQueue,
) -> None:
    draw(root_path / "clips" / "one.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    scanned = await context_for(jobs.SCAN, {"root_id": root.id})
    await jobs.scan(scanned, settings=settings, service=service, reindexer=reindexer)
    await finished(scanned)

    draw(root_path / "clips" / "two.mp4", "testsrc2=size=64x48:rate=5", VIDEO_SECONDS)
    (root_path / "clips" / "fresh").mkdir()

    context = await context_for(jobs.RECONCILE, {"root_id": root.id})
    await jobs.reconcile(context, service=service)

    asked = await scans_asked_for(job_queue)
    walked = [one for one in asked if "folder_id" in one and "paths" not in one]
    named = [one for one in asked if "paths" in one]
    assert walked, "the new subfolder makes this a walk"
    assert named == [], "and a walk of the same folder covers the file that arrived beside it"


class _AnEntryThatWillNotSay:
    name = "gone.mp4"

    def is_junction(self) -> bool:
        return False

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        return False

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        return True

    def stat(self, *, follow_symlinks: bool = True) -> object:
        raise OSError("it went")


class _AnEntryThatIsNeither:
    name = "pipe.mp4"

    def is_junction(self) -> bool:
        return False

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        return False

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        return False


def test_an_entry_that_stops_answering_between_the_listing_and_the_question_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "clips").mkdir()
    monkeypatch.setattr(
        catch_up.os,  # type: ignore[attr-defined]
        "scandir",
        lambda _where: [_AnEntryThatWillNotSay(), _AnEntryThatIsNeither()],
    )

    differences, structural = catch_up._differences(tmp_path, _folder("clips"), set(), set())

    assert differences == set(), "neither of them is a file this pass can say anything about"
    assert structural is False


def test_a_named_path_that_is_not_a_plain_file_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "clips.mp4").mkdir()
    (tmp_path / "real").mkdir()
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(tmp_path / "link.mp4"), str(tmp_path / "real")],
            check=True,
            capture_output=True,
        )
    else:
        (tmp_path / "link.mp4").symlink_to(tmp_path / "real", target_is_directory=True)

    looked = walking.look_at(tmp_path, ["clips.mp4", "link.mp4"])

    assert looked.files == ()


def test_a_junction_inside_a_folder_is_not_a_difference(tmp_path: Path) -> None:
    inside = tmp_path / "clips"
    inside.mkdir()
    (tmp_path / "elsewhere").mkdir()
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(inside / "link"), str(tmp_path / "elsewhere")],
            check=True,
            capture_output=True,
        )
    else:
        (inside / "link").symlink_to(tmp_path / "elsewhere", target_is_directory=True)

    differences, structural = catch_up._differences(tmp_path, _folder("clips"), set(), set())

    assert differences == set()
    assert structural is False, "a junction is not a subfolder Sift has never seen"


def test_a_named_path_that_goes_while_it_is_being_looked_at_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "clip.mp4").write_bytes(b"x")

    def went(_path: Path) -> object:
        raise OSError("it went between the check and the question")

    monkeypatch.setattr(walking, "stat_whole", went)

    looked = walking.look_at(tmp_path, ["clip.mp4"])

    assert looked.files == ()
    assert looked.looked is True


async def test_a_walked_directory_with_no_folder_row_records_nothing(
    context_for: Context, root: Root, root_path: Path
) -> None:
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    walk = walking.Walk(files=(), directories=("nowhere",), looked=True, mtimes={"nowhere": 12.0})

    await sweeping._record_what_was_seen(context, root_id=root.id, under="", walk=walk)

    assert await context.library.folder_at(root.id, "nowhere") is None


async def test_one_press_of_scan_is_one_job_with_a_folder_of_it_each(
    context_for: Context,
    root: Root,
    library_store: LibraryStore,
    job_queue: JobQueue,
    tmp_path: Path,
) -> None:
    second = tmp_path / "second"
    second.mkdir()
    await library_store.create_root(name="Photos", abs_path=second)

    context = await context_for(jobs.LIBRARY_SCAN, {})
    await jobs.scan_everything(context)

    page = await job_queue.list(limit=100, parent_id=context.job.id)
    assert [job.type for job in page.jobs] == [jobs.SCAN, jobs.SCAN]
    assert {job.payload["root_id"] for job in page.jobs} == {
        root.id,
        *(one.id for one in await library_store.roots() if one.id != root.id),
    }
    assert all("scan_only" not in job.payload for job in page.jobs)


async def test_a_press_of_scan_only_asks_every_folder_for_the_reading_alone(
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
) -> None:
    _ = root
    context = await context_for(jobs.LIBRARY_SCAN, {"scan_only": True})
    await jobs.scan_everything(context)

    page = await job_queue.list(limit=100, parent_id=context.job.id)
    assert [job.payload.get("scan_only") for job in page.jobs] == [True]


async def test_a_folder_whose_scan_has_listed_nothing_yet_is_not_scanned_twice(
    context_for: Context,
    root: Root,
    job_queue: JobQueue,
) -> None:
    await job_queue.enqueue(jobs.SCAN, {"root_id": root.id})

    context = await context_for(jobs.LIBRARY_SCAN, {})
    await jobs.scan_everything(context)

    assert (await job_queue.list(limit=100, parent_id=context.job.id)).total == 0
    settled = await job_queue.get(context.job.id)
    assert settled is not None
    assert settled.note == "Started scanning 0 of 1 folders."


async def test_a_library_with_no_folders_says_so_rather_than_finishing_silently(
    context_for: Context,
) -> None:
    context = await context_for(jobs.LIBRARY_SCAN, {})
    ended = await jobs.scan_everything(context)

    assert ended == Ended(Ending.NOTHING_TO_DO, "You don't have any library folders to scan.")
