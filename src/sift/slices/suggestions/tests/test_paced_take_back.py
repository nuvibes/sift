# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a confirmed folder back lifts its files off a paced page per write, so a folder of
thousands never holds the one writer for long; the claim reopens only in the last write, and an
undo cut short between pages is finished by pressing it again."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.slices.suggestions import service_folders
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.tests.conftest import FakeFaces, Library
from sift.testing.writes import Writes, count_of, pages

pytestmark = pytest.mark.integration

FILES = 7
PAGE = 2
_ON = (
    "SELECT COUNT(*) AS n FROM asset_people ap JOIN people p ON p.id = ap.person_id"
    " WHERE p.name = ?"
)


@pytest.fixture(autouse=True)
def _small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same pages however slow the disk: a slow write would shrink the next one."""
    monkeypatch.setattr(
        service_folders, "PagePacer", lambda _first, **_more: PagePacer(PAGE, most=PAGE, least=PAGE)
    )


async def test_a_take_back_is_a_write_per_page_and_an_interrupted_one_finishes(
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
        await add_file(library, f"Reya Solberg/clip{index}.mp4")
    await name_folders()
    faces.looked = {"Reya Solberg": (FILES, FILES)}
    faces.piles_here = {"Reya Solberg": {"pile-1": FILES}}
    await service.rebuild()
    claim = (await service.pending(admin)).items[0]
    applied = await service.confirm(admin, claim.id)
    assert applied.files == FILES
    assert await count_of(temp_db, _ON, ("Reya Solberg",)) == FILES

    # Every file of hers is in the admin's Hidden, which nothing says once they are off her.
    # The count alone is written, so no write but the take-back's is opened.
    await temp_db.execute(
        "UPDATE viewer_entity_counts SET concealed = permitted WHERE user_id = ? AND kind = 'person'",
        (admin.id,),
    )

    writes = Writes(temp_db, monkeypatch)
    writes.fail_at = 3
    with pytest.raises(RuntimeError):
        await service.take_back(applied.written, claim_id=claim.id)
    assert await count_of(temp_db, _ON, ("Reya Solberg",)) == FILES - PAGE
    assert not (await service.pending(admin)).items

    writes.fail_at = 0
    writes.opened = 0
    assert await service.take_back(applied.written, claim_id=claim.id)
    # One that keeps whose Hidden held her, one for each page of files, and the last that reopens
    # the claim.
    assert writes.opened == pages(FILES, PAGE) + 2
    held = "SELECT COUNT(*) AS n FROM gone_from_hidden WHERE kind = 'person' AND held = 1"
    assert await count_of(temp_db, held) == 1
    assert await count_of(temp_db, _ON, ("Reya Solberg",)) == 0
    assert (await service.pending(admin)).items
