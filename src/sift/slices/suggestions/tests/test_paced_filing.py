# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pass files a folder a paced page of files per write: one person's folder or one Site's can
hold thousands, and every filing fires the kept counts' triggers."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer, attribute_assets_recording_on
from sift.kernel.db import Database
from sift.slices.suggestions import service_folders
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.tests.conftest import SOMEBODY_KNOWN, FakeFaces, Library
from sift.slices.suggestions.tests.test_suggestions import people_of, person_named
from sift.slices.workbench.store import Store as DecisionStore

pytestmark = pytest.mark.integration


async def test_a_folder_filed_silently_is_written_a_page_per_write_and_recorded_whole(
    service: SuggestionService,
    library: Library,
    add_file: Callable[..., Any],
    temp_db: Database,
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One person's folder can hold thousands of files: never all of them in one write."""
    for index in range(5):
        await add_file(library, f"Nadia Vance/clip{index}.mp4")
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
        (SOMEBODY_KNOWN, "Nadia Vance"),
    )
    await name_folders()
    faces.looked = {"Nadia Vance": (5, 5)}
    faces.named_here = {"Nadia Vance": {SOMEBODY_KNOWN: 5}}
    monkeypatch.setattr(service_folders, "ATTRIBUTE_FIRST_PAGE", 2)
    monkeypatch.setattr(service_folders, "ATTRIBUTE_MOST_PAGE", 2)
    # A page is sized by how long the last one held the writer, so the clock stands still.
    monkeypatch.setattr(service_folders, "time", SimpleNamespace(monotonic=lambda: 0.0))
    pages: list[int] = []
    attributing = attribute_assets_recording_on

    async def attributed(connection: Any, **kwargs: Any) -> list[str]:
        pages.append(len(kwargs["asset_ids"]))
        return await attributing(connection, **kwargs)

    monkeypatch.setattr(service_folders, "attribute_assets_recording_on", attributed)
    await service.rebuild()

    assert pages == [2, 2, 1]
    filed = await service.filed(admin)
    assert [(one.person_id, one.files) for one in filed] == [(SOMEBODY_KNOWN, 5)]


async def test_a_folder_filed_again_with_nothing_new_records_nothing(
    service: SuggestionService,
    library: Library,
    add_file: Callable[..., Any],
    temp_db: Database,
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One pass reached the same folder five times and wrote five lines, four about nothing."""
    for index in range(3):
        await add_file(library, f"Nadia Vance/clip{index}.mp4")
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
        (SOMEBODY_KNOWN, "Nadia Vance"),
    )
    await name_folders()
    faces.looked = {"Nadia Vance": (3, 3)}
    faces.named_here = {"Nadia Vance": {SOMEBODY_KNOWN: 3}}
    monkeypatch.setattr(service, "_recorder", DecisionStore(temp_db))
    await service.rebuild()
    folder = await temp_db.fetch_one("SELECT id FROM folders WHERE name = 'Nadia Vance'")
    assert folder is not None
    files = await temp_db.fetch_all(
        "SELECT asset_id FROM asset_locations WHERE folder_id = ?", (folder["id"],)
    )

    again = await service._attribute(
        str(folder["id"]), SOMEBODY_KNOWN, [str(one["asset_id"]) for one in files], decided=True
    )

    assert again == 0
    lines = await temp_db.fetch_one(
        "SELECT COUNT(*) AS n FROM workbench_decisions WHERE queue = 'filed'"
    )
    assert lines is not None and lines["n"] == 1


async def test_a_site_folder_read_again_is_named_a_page_per_write(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A site folder answered before is read again by every pass that sees it move: its files
    are named a page per write, never the whole folder in one."""
    await add_file(library, "QMTV/QMTV - Jane Doe - Show 34.mp4")
    await add_file(library, "QMTV/QMTV - Mary Roe - Show 35.mp4")
    await name_folders()
    faces.looked = {"QMTV": (2, 0)}
    await service.rebuild()
    claim = (await service.pending(admin)).items[0]
    await service.confirm(admin, claim.id)
    later = [
        await add_file(library, f"QMTV/QMTV - {name} - Show {n}.mp4")
        for n, name in enumerate(("Bryn Calloway", "Delphine Ostrow", "Elina Sorrel"))
    ]
    await name_folders()
    monkeypatch.setattr(service_folders, "ATTRIBUTE_FIRST_PAGE", 2)
    monkeypatch.setattr(service_folders, "ATTRIBUTE_MOST_PAGE", 2)
    pages: list[int] = []
    naming = type(service)._name_by_filename

    async def named(self: Any, connection: Any, files: Any, **kwargs: Any) -> Any:
        pages.append(len(files))
        return await naming(self, connection, files, **kwargs)

    monkeypatch.setattr(type(service), "_name_by_filename", named)
    await service.rebuild()

    assert pages and max(pages) <= 2 and sum(pages) == 5
    for one, name in zip(later, ("bryn calloway", "delphine ostrow", "elina sorrel"), strict=True):
        person = await person_named(temp_db, name)
        assert person is not None
        assert await people_of(temp_db, one.asset.id) == {person}
