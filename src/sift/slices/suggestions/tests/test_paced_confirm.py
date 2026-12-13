# SPDX-License-Identifier: AGPL-3.0-or-later
"""A yes to a site folder files its files a paced page per write and settles the claim, with its
receipt, in the last. A yes cut short between pages leaves the claim open with the first pages
filed; the next yes files the rest, and its receipt names what that yes wrote."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.slices.suggestions import service_folders
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.tests.conftest import FakeFaces, Library
from sift.testing.writes import Writes, count_of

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
