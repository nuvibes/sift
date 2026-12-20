# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder under a person's folder whose files all open with that person's name: the repeated
first field is the person, never a Site, and each claim is checked against the folder it is on."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.store import Store
from sift.slices.suggestions.tests.conftest import FakeFaces, Library

pytestmark = pytest.mark.integration


async def test_a_prefix_that_is_the_ancestors_persons_name_makes_no_site_claim(
    service: SuggestionService,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
) -> None:
    await add_file(library, "Esme Wrenfield/clips/Esme Wrenfield - Mary Roe - Show 34.mp4")
    await add_file(library, "Esme Wrenfield/clips/Esme Wrenfield - Jane Doe - Show 35.mp4")
    await name_folders()
    faces.looked = {"Esme Wrenfield": (2, 0), "clips": (2, 0)}

    await service.rebuild()

    kinds = {(item.kind, item.proposed) for item in (await service.pending(admin)).items}
    assert ("site", "Esme Wrenfield") not in kinds
    assert ("person", "Esme Wrenfield") in kinds


async def test_a_prefix_another_folder_already_holds_is_still_claimed_on_this_one(
    service: SuggestionService,
    store: Store,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
) -> None:
    """The Site claim is written on the folder of the files, so only that folder's claims say
    whether it is already asked."""
    await add_file(library, "Esme Wrenfield/clips/QMTV - Mary Roe - Show 34.mp4")
    await add_file(library, "Esme Wrenfield/clips/QMTV - Jane Doe - Show 35.mp4")
    await name_folders()
    faces.looked = {"Esme Wrenfield": (2, 0), "clips": (2, 0)}
    await service.rebuild()
    (site,) = [item for item in (await service.pending(admin)).items if item.kind == "site"]
    rows = await store.database.fetch_all(
        "SELECT folder_id FROM folder_claims WHERE id = ?", (site.id,)
    )
    on = str(rows[0]["folder_id"])
    ancestor = await store.database.fetch_all(
        "SELECT id FROM folders WHERE name = 'Esme Wrenfield'", ()
    )
    await store.database.execute(
        "UPDATE folder_claims SET folder_id = ? WHERE id = ?", (str(ancestor[0]["id"]), site.id)
    )
    await store.database.execute("DELETE FROM folder_passes", ())

    await service.rebuild()

    rows = await store.database.fetch_all(
        "SELECT folder_id FROM folder_claims WHERE kind = 'site'", ()
    )
    assert on in {str(row["folder_id"]) for row in rows}
