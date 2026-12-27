# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder filed under somebody for her faces alone gives a file with other people no name.

A folder named for her, or one somebody answered as hers, still does.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.tests.conftest import FakeFaces, Library
from sift.slices.suggestions.tests.test_suggestions import create_person, people_of

pytestmark = pytest.mark.integration


async def _put_on(db: Database, asset_id: str, *people: str) -> None:
    for person_id in people:
        await db.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person_id)
        )


@pytest.fixture
async def folder_of_hers(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
) -> Callable[[str], Any]:
    """Files a folder under Nadia Vance by the faces in it, and says who she is."""

    async def file(name: str) -> str:
        nadia = await create_person(temp_db, "Nadia Vance")
        await temp_db.execute(
            "INSERT INTO people_aliases (id, person_id, alias, added_at) VALUES ('al', ?, ?, 0)",
            (nadia, "Elina Sorrel"),
        )
        files = [await add_file(library, f"{name}/clip{index}.mp4") for index in range(3)]
        await name_folders()
        for one in name.split("/"):
            faces.looked[one] = (3, 3)
            faces.named_here[one] = {nadia: 3}
        await service.rebuild()
        for one in files:
            assert await people_of(temp_db, one.asset.id) == {nadia}
        return nadia

    return file


async def test_a_new_file_with_other_people_is_not_given_the_folders_name(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    folder_of_hers: Callable[[str], Any],
) -> None:
    await folder_of_hers("Videos")
    talia = await create_person(temp_db, "Talia Brandt")
    bryn = await create_person(temp_db, "Bryn Calloway")
    clip = await add_file(library, "Videos/cut.mp4")
    await _put_on(temp_db, clip.asset.id, talia, bryn)

    await service.rebuild()

    assert await people_of(temp_db, clip.asset.id) == {talia, bryn}


async def test_a_new_file_with_nobody_on_it_is_given_the_folders_name(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    folder_of_hers: Callable[[str], Any],
) -> None:
    nadia = await folder_of_hers("Videos")
    clip = await add_file(library, "Videos/cut.mp4")

    await service.rebuild()

    assert await people_of(temp_db, clip.asset.id) == {nadia}


@pytest.mark.parametrize("name", ["Nadia Vance", "Nadia Vance/Videos", "Elina Sorrel"])
async def test_a_folder_named_for_her_gives_her_name_to_a_file_with_other_people(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    folder_of_hers: Callable[[str], Any],
    name: str,
) -> None:
    """By her name, on the folder or one above it, or by an alias."""
    nadia = await folder_of_hers(name)
    talia = await create_person(temp_db, "Talia Brandt")
    bryn = await create_person(temp_db, "Bryn Calloway")
    scene = await add_file(library, f"{name}/scene.mp4")
    await _put_on(temp_db, scene.asset.id, talia, bryn)

    await service.rebuild()

    assert await people_of(temp_db, scene.asset.id) == {nadia, talia, bryn}


async def test_a_file_with_her_face_named_in_it_is_given_her_name_beside_other_people(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    folder_of_hers: Callable[[str], Any],
) -> None:
    nadia = await folder_of_hers("Videos")
    talia = await create_person(temp_db, "Talia Brandt")
    scene = await add_file(library, "Videos/scene.mp4")
    await _put_on(temp_db, scene.asset.id, talia)
    faces.shows = {nadia: {scene.asset.id}}

    await service.rebuild()

    assert await people_of(temp_db, scene.asset.id) == {nadia, talia}


async def test_a_folder_somebody_answered_as_her_gives_her_name_whatever_it_is_called(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
) -> None:
    nadia = await create_person(temp_db, "Nadia Vance")
    for index in range(3):
        await add_file(library, f"Videos/A day out with Nadia Vance {index}.mp4")
    await name_folders()
    faces.looked = {"Videos": (3, 0)}
    await service.rebuild()
    claim = (await service.pending(admin)).items[0]
    await service.confirm(admin, claim.id)
    talia = await create_person(temp_db, "Talia Brandt")
    scene = await add_file(library, "Videos/scene.mp4")
    await _put_on(temp_db, scene.asset.id, talia)

    await service.rebuild()

    assert await people_of(temp_db, scene.asset.id) == {nadia, talia}


async def test_a_yes_files_the_other_folder_asking_the_name_with_other_people_and_all(
    service: SuggestionService,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
    faces: FakeFaces,
    name_folders: Callable[[], Any],
    admin: Viewer,
) -> None:
    nadia = await create_person(temp_db, "Nadia Vance")
    talia = await create_person(temp_db, "Talia Brandt")
    added = {
        folder: [
            await add_file(library, f"{folder}/A day out with Nadia Vance {index}.mp4")
            for index in range(3)
        ]
        for folder in ("Videos", "Clips")
    }
    for files in added.values():
        await _put_on(temp_db, files[0].asset.id, talia)
    await name_folders()
    faces.looked = {"Videos": (3, 0), "Clips": (3, 0)}
    await service.rebuild()
    claim = (await service.pending(admin)).items[0]

    await service.confirm(admin, claim.id)

    for files in added.values():
        assert await people_of(temp_db, files[0].asset.id) == {nadia, talia}
