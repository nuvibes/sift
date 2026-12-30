# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete of many files, a selection's or a folder's: its writes are a page's, not a file's."""

from __future__ import annotations

import errno
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import sift.main  # noqa: F401 (every store a file's end clears registers itself)
from sift.kernel.access import Viewer
from sift.kernel.config import get_settings
from sift.kernel.content import ContentStore, FolderRow, LibraryStore, identity_places
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.library_write import check_may_change
from sift.slices.delete import clearing, refusals, service
from sift.slices.delete.service import Deleter
from sift.slices.delete.tests.conftest import CORPUS, Library
from sift.slices.delete.unlinking import PAGE_FIRST
from sift.testing.writes import Writes, count_of

FILES = 24


async def _filed(
    content: ContentStore, store: LibraryStore, library: Library, count: int
) -> tuple[FolderRow, list[str]]:
    """A folder of `count` files, each with bytes of its own."""
    folder = await store.upsert_folder(library.root.id, "harbor")
    assert folder is not None
    (library.path / "harbor").mkdir()
    ids = []
    for nth in range(count):
        target = library.path / "harbor" / f"clip{nth:02}.mp4"
        target.write_bytes((CORPUS / "accepted.mp4").read_bytes() + nth.to_bytes(4, "big"))
        verified = verify_ingress(target, origin=Origin.SCAN, settings=get_settings())
        added = await content.ingest(
            verified,
            root_id=library.root.id,
            rel_path=f"harbor/{target.name}",
            folder_id=folder.id,
        )
        ids.append(added.asset.id)
    return folder, ids


@pytest.mark.parametrize("way", ["selection", "folder"])
async def test_a_page_of_files_takes_its_own_write_and_the_index_s(
    way: str,
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, ids = await _filed(content_store, library_store, managed, FILES)
    held: Any = PagePacer.held
    # However busy the machine, each write is timed as a light one.
    monkeypatch.setattr(
        PagePacer, "held", lambda pacer, _ms, *, carried=None: held(pacer, 1.0, carried=carried)
    )
    pages: list[int] = []
    real = content_store.forget_locations

    async def counted(location_ids: Any, **options: Any) -> list[str]:
        pages.append(len(location_ids))
        return await real(location_ids, **options)

    monkeypatch.setattr(content_store, "forget_locations", counted)
    writes = Writes(temp_db, monkeypatch)

    if way == "folder":
        await deleter.remove_folder(folder.id, actor=admin)
    else:
        await deleter.remove_many(ids, mode="disk", actor=admin)

    assert await deleter.gone_of(ids) == ids
    assert pages == [PAGE_FIRST, 2 * PAGE_FIRST, FILES - 3 * PAGE_FIRST]
    # A folder's own row and its grants go last.
    assert writes.opened == 2 * len(pages) + (2 if way == "folder" else 0)


async def test_a_page_is_sized_by_its_own_write_and_not_by_what_is_cleared_after_it(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    content_store: ContentStore,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, ids = await _filed(content_store, library_store, managed, FILES)
    pages: list[int] = []
    clock = [0.0]

    async def slow(_database: Database, ended: list[str]) -> dict[str, int]:
        pages.append(len(ended))
        clock[0] += 5.0
        return {}

    monkeypatch.setattr(identity_places, "forget_everywhere", slow)
    # Its own clock, on which only the clearing takes any time.
    monkeypatch.setattr(
        identity_places, "time", SimpleNamespace(monotonic=lambda: clock[0], time=time.time)
    )

    await deleter.remove_many(ids, mode="disk", actor=admin)

    assert sum(pages) == FILES
    assert pages == [PAGE_FIRST, 2 * PAGE_FIRST, FILES - 3 * PAGE_FIRST]


async def test_a_folder_s_files_are_each_recorded_with_the_folder(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
) -> None:
    folder, ids = await _filed(content_store, library_store, managed, FILES)

    cleared = await deleter.remove_folder(folder.id, actor=admin)

    assert (cleared.files, cleared.directories, cleared.left_behind) == (FILES, 1, False)
    assert not (managed.path / "harbor").exists()
    said = await temp_db.fetch_all(
        "SELECT s.subject_id, s.name, d.object_kind, d.object_id, d.object_name, d.payload"
        "  FROM workbench_decisions d"
        "  JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'asset'"
        " WHERE d.verb = 'deleted'"
    )
    assert {str(row["subject_id"]): str(row["name"]) for row in said} == {
        one: f"clip{nth:02}.mp4" for nth, one in enumerate(ids)
    }
    assert len(said) == FILES
    assert {tuple(row)[2:5] for row in said} == {("folder", folder.id, "harbor")}
    assert {json.loads(row["payload"])["from"] for row in said} == {"disk"}


async def test_a_file_the_disk_keeps_stays_and_the_rest_of_the_folder_goes_and_is_recorded(
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, ids = await _filed(content_store, library_store, managed, FILES)
    real = service._unlink

    def kept(target: Path) -> None:
        if target.name == "clip03.mp4":
            raise PermissionError(errno.EACCES, "held")
        if target.name == "clip05.mp4":
            # Gone since the folder was read.
            real(target)
        real(target)

    monkeypatch.setattr(service, "_unlink", kept)

    with pytest.raises(refusals.DeleteRefused, match="couldn't delete the file from the disk"):
        await deleter.remove_folder(folder.id, actor=admin)

    gone = [one for one in ids if one != ids[3]]
    assert await deleter.gone_of(ids) == gone
    assert [one.name for one in (managed.path / "harbor").iterdir()] == ["clip03.mp4"]
    recorded = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'deleted'"
    assert await count_of(temp_db, recorded) == len(gone)


@pytest.mark.parametrize("way", ["selection", "folder"])
async def test_a_folder_is_asked_once_a_page_whether_sift_may_change_it(
    way: str,
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    content_store: ContentStore,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder, ids = await _filed(content_store, library_store, managed, FILES)
    asked: list[Path] = []
    real = check_may_change

    async def counted(directory: Path, *, so: str) -> None:
        asked.append(directory)
        await real(directory, so=so)

    monkeypatch.setattr(service, "check_may_change", counted)

    if way == "folder":
        await deleter.remove_folder(folder.id, actor=admin)
    else:
        await deleter.remove_many(ids, mode="disk", actor=admin)

    # A folder's own delete asks of each directory first.
    assert len(asked) == (2 if way == "folder" else 1)


@pytest.mark.parametrize("way", ["selection", "folder"])
async def test_a_page_the_disk_keeps_whole_records_nothing_and_the_next_page_still_goes(
    way: str,
    deleter: Deleter,
    managed: Library,
    admin: Viewer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FILES // 3
    for module in (service, clearing):
        monkeypatch.setattr(module, "PAGE_FILES", page)
    folder, ids = await _filed(content_store, library_store, managed, FILES)
    names = {one: f"clip{nth:02}.mp4" for nth, one in enumerate(ids)}
    # A folder's delete goes through its files by id.
    ids.sort()
    kept = ids[page : 2 * page]
    gone = [one for one in ids if one not in kept]
    kept_names = {names[one] for one in kept}
    tried: list[str] = []
    real = service._unlink

    def refusing(target: Path) -> None:
        tried.append(target.name)
        if target.name in kept_names:
            raise PermissionError(errno.EACCES, "held")
        real(target)

    monkeypatch.setattr(service, "_unlink", refusing)

    if way == "folder":
        with pytest.raises(refusals.DeleteRefused, match="couldn't delete the files from the disk"):
            await deleter.remove_folder(folder.id, actor=admin)
    else:
        done = await deleter.remove_many(ids, mode="disk", actor=admin)
        assert (done.removed, done.skipped) == (len(gone), len(kept))
        assert (set(done.went), set(done.stayed)) == (set(gone), set(kept))
        assert done.reason == refusals.NOT_DELETED

    # The kept files were one whole page, the one in the middle.
    assert len(tried) == FILES
    assert set(tried[page : 2 * page]) == kept_names
    assert await deleter.gone_of(ids) == gone
    assert {one.name for one in (managed.path / "harbor").iterdir()} == kept_names
    said = await temp_db.fetch_all(
        "SELECT s.subject_id FROM workbench_decisions d"
        "  JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'asset'"
        " WHERE d.verb = 'deleted'"
    )
    assert sorted(str(row["subject_id"]) for row in said) == gone
    recorded = "SELECT COUNT(*) AS n FROM workbench_decisions WHERE verb = 'deleted'"
    assert await count_of(temp_db, recorded) == len(gone)
