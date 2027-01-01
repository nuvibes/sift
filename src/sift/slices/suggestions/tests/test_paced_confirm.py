# SPDX-License-Identifier: AGPL-3.0-or-later
"""A yes to a site folder files its files a paced page per write and settles the claim, with its
receipt, in the last. A yes cut short between pages leaves the claim open with the first pages
filed; the next yes files the rest, and its receipt names what that yes wrote."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest

import sift.slices.download.schema
import sift.slices.faces.schema
import sift.slices.watermarks.schema  # noqa: F401 (deleting a Site reads its tables)
from sift.kernel.access import Repository, Viewer
from sift.kernel.db import Connection, Database
from sift.slices.people.service import PeopleService
from sift.slices.suggestions import service_folders
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.store import Store
from sift.slices.suggestions.tests.conftest import FakeFaces, FakePreferences, Library
from sift.slices.workbench.store import Store as DecisionStore
from sift.testing.writes import Writes, count_of, pages

pytestmark = pytest.mark.integration

FILES = 7
PAGE = 2
_FILED = (
    "SELECT COUNT(DISTINCT aa.asset_id) AS n FROM asset_usernames aa"
    " JOIN usernames u ON u.id = aa.username_id JOIN sites s ON s.id = u.site_id WHERE s.name = ?"
)
_ON = (
    "SELECT COUNT(*) AS n FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE p.name = ?"
)


@pytest.fixture(autouse=True)
def _small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_folders, "PRESS_FIRST_PAGE", PAGE)
    monkeypatch.setattr(service_folders, "PRESS_MOST_PAGE", PAGE)
    # A slow write never shrinks the next page.
    monkeypatch.setattr(service_folders, "PRESS_HOLD_TARGET_MS", float("inf"))


async def test_a_yes_cut_short_is_finished_by_the_next_yes(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for index in range(FILES):
        await add_file(library, f"QMTV/QMTV - Jane Doe - Show {index}.mp4")
    await name_folders()
    faces.looked = {"QMTV": (FILES, 0)}
    await service.rebuild()
    claim = (await service.pending(admin)).items[0]
    assert claim.kind == "site"

    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 2
    with pytest.raises(RuntimeError):
        await service.confirm(admin, claim.id)
    # The first page landed, and the claim is still asked.
    assert await count_of(temp_db, _FILED, ("QMTV",)) == PAGE
    assert await count_of(temp_db, _ON, ("Jane Doe",)) == PAGE
    assert [one.id for one in (await service.pending(admin)).items] == [claim.id]

    writes.fail_at = 0
    applied = await service.confirm(admin, claim.id)

    assert await count_of(temp_db, _FILED, ("QMTV",)) == FILES
    assert await count_of(temp_db, _ON, ("Jane Doe",)) == FILES
    assert (await service.pending(admin)).items == []
    # The receipt names what the second yes wrote: the files the first had not reached.
    assert applied.files == FILES - PAGE
    assert len(applied.written.filed) == FILES - PAGE


async def test_a_site_deleted_before_the_yes_settles_leaves_a_receipt_that_names_no_site(
    store: Store,
    access: Repository,
    preferences: FakePreferences,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pages and the receipt are separate writes, so somebody can delete the Site between the
    last page and the receipt. The yes is still answered and recorded, linking no Site."""
    decisions = DecisionStore(temp_db)
    service = SuggestionService(
        store=store, access=access, faces=faces, preferences=preferences, recorder=decisions
    )
    for index in range(FILES):
        await add_file(library, f"QMTV/QMTV - Jane Doe - Show {index}.mp4")
    await name_folders()
    faces.looked = {"QMTV": (FILES, 0)}
    await service.rebuild()
    claim = (await service.pending(admin)).items[0]
    assert claim.kind == "site"

    real = temp_db.write
    opened = 0

    @contextlib.asynccontextmanager
    async def deleted_after_the_last_page(*args: Any, **kwargs: Any) -> AsyncIterator[Connection]:
        nonlocal opened
        opened += 1
        if opened == pages(FILES, PAGE) + 1:
            monkeypatch.setattr(temp_db, "write", real)
            site = await temp_db.fetch_one("SELECT id FROM sites WHERE name = 'QMTV'")
            assert site is not None
            assert await count_of(temp_db, _FILED, ("QMTV",)) == FILES
            assert await PeopleService(temp_db, access).delete_site(admin, str(site["id"]))
        async with real(*args, **kwargs) as connection:
            yield connection

    monkeypatch.setattr(temp_db, "write", deleted_after_the_last_page)
    applied = await service.confirm(admin, claim.id)

    assert (await service.pending(admin)).items == []
    assert await count_of(temp_db, _ON, ("Jane Doe",)) == FILES
    assert await count_of(temp_db, "SELECT COUNT(*) AS n FROM sites WHERE name = 'QMTV'") == 0
    (receipt,), _ = await decisions.recent(limit=10, offset=0)
    assert receipt.id == applied.decision_id
    recorded = await temp_db.fetch_one(
        "SELECT object_kind, object_id, object_name FROM workbench_decisions WHERE id = ?",
        (receipt.id,),
    )
    assert recorded is not None
    assert tuple(recorded) == (None, None, None)
