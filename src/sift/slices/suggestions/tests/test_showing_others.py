# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files filed for somebody that show only other people, as the folders page lists them: by
person, the folders faces alone led to first, and a Yes or a No over a folder or a person."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.filed_showing_others import FiledShowingOthers
from sift.kernel.ids import new_id
from sift.kernel.workbench import Recorded
from sift.slices.suggestions import service_showing_others
from sift.slices.suggestions.queue import FolderQueue, ShowingOthersQueue
from sift.slices.suggestions.service import SuggestionService
from sift.slices.suggestions.tests.conftest import FakeFaces, Library
from sift.testing.fixtures import hide

pytestmark = pytest.mark.integration


class Scene:
    """Bryn Calloway filed on files in a folder of somebody else's, and in a folder of her own."""

    def __init__(self) -> None:
        self.bryn = self.elina = ""
        self.files: dict[str, str] = {}
        self.folders: dict[str, str] = {}


@pytest.fixture
async def scene(
    temp_db: Database, library: Library, add_file: Callable[..., Any], faces: FakeFaces
) -> Scene:
    made = Scene()
    for name in ("Bryn Calloway", "Elina Sorrel"):
        person_id = new_id()
        await temp_db.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, name)
        )
        setattr(made, name.split()[0].lower(), person_id)
    for key, rel_path in {
        "trip_one": "Summer trip/one.jpg",
        "trip_two": "Summer trip/two.jpg",
        "trip_waits": "Summer trip/crowd.jpg",
        "lake": "Lake/one.jpg",
        "own": "Bryn Calloway/group.jpg",
        "theirs": "Summer trip/other.jpg",
    }.items():
        made.files[key] = (await add_file(library, rel_path)).asset.id
    for row in await temp_db.fetch_all("SELECT id, rel_path FROM folders"):
        made.folders[str(row["rel_path"])] = str(row["id"])
    faces.others = [
        FiledShowingOthers(asset_id=made.files["trip_one"], person_id=made.bryn, waits=False),
        FiledShowingOthers(asset_id=made.files["trip_two"], person_id=made.bryn, waits=False),
        FiledShowingOthers(asset_id=made.files["trip_waits"], person_id=made.bryn, waits=True),
        FiledShowingOthers(asset_id=made.files["lake"], person_id=made.bryn, waits=False),
        FiledShowingOthers(asset_id=made.files["own"], person_id=made.bryn, waits=False),
        FiledShowingOthers(asset_id=made.files["theirs"], person_id=made.elina, waits=False),
    ]
    return made


async def test_a_person_leads_with_the_folders_faces_alone_filed(
    service: SuggestionService, admin: Viewer, scene: Scene
) -> None:
    listed = await service.showing_others(admin)

    assert [one.person for one in listed] == ["Bryn Calloway", "Elina Sorrel"]
    bryn = listed[0]
    assert [(row.folder, row.files, row.waiting, row.named_for) for row in bryn.rows] == [
        ("Summer trip", 2, 1, False),
        ("Lake", 1, 0, False),
        ("Bryn Calloway", 1, 0, True),
    ]
    assert (bryn.files, bryn.folders, bryn.waiting) == (3, 2, 1)
    assert await service.showing_others_total(admin) == 4


async def test_a_folder_answered_as_somebody_else_is_not_named_for_them(
    service: SuggestionService, admin: Viewer, scene: Scene, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO folder_claims (id, folder_id, kind, name_key, proposed, evidence, state,"
        " person_id, created_at) VALUES (?, ?, 'person', 'lake', 'Lake', 'name_only', 'confirmed',"
        " ?, 0)",
        (new_id(), scene.folders["Lake"], scene.elina),
    )

    bryn = (await service.showing_others(admin))[0]

    assert {row.folder: row.named_for for row in bryn.rows}["Lake"] is False
    await temp_db.execute(
        "UPDATE folder_claims SET person_id = ? WHERE folder_id = ?",
        (scene.bryn, scene.folders["Lake"]),
    )
    bryn = (await service.showing_others(admin))[0]
    assert {row.folder: row.named_for for row in bryn.rows}["Lake"] is True


async def test_a_file_with_a_copy_in_their_own_folder_is_asked_there_alone(
    service: SuggestionService,
    admin: Viewer,
    scene: Scene,
    faces: FakeFaces,
    temp_db: Database,
    library: Library,
    add_file: Callable[..., Any],
) -> None:
    await add_file(library, "Bryn Calloway/copy.jpg")
    await temp_db.execute(
        "UPDATE asset_locations SET asset_id = ? WHERE rel_path = 'Bryn Calloway/copy.jpg'",
        (scene.files["trip_one"],),
    )

    bryn = (await service.showing_others(admin))[0]

    assert {row.folder: row.files for row in bryn.rows} == {
        "Summer trip": 1,
        "Lake": 1,
        "Bryn Calloway": 2,
    }
    assert (bryn.files, bryn.folders) == (2, 2)
    await service.answer_showing_others(admin, scene.bryn, folder_id=None, keep=False)
    await service.answer_showing_others(
        admin, scene.bryn, folder_id=scene.folders["Summer trip"], keep=False
    )
    assert faces.answered == [
        ("yes", scene.bryn, tuple(sorted([scene.files["trip_two"], scene.files["lake"]]))),
        ("yes", scene.bryn, (scene.files["trip_two"],)),
    ]


async def test_a_yes_over_one_folder_reaches_its_asked_files_alone(
    service: SuggestionService, admin: Viewer, scene: Scene, faces: FakeFaces
) -> None:
    done = await service.answer_showing_others(
        admin, scene.bryn, folder_id=scene.folders["Summer trip"], keep=False
    )

    assert (done.changed, done.decision_id) == (2, "receipt")
    assert faces.answered == [
        ("yes", scene.bryn, tuple(sorted([scene.files["trip_one"], scene.files["trip_two"]])))
    ]


async def test_the_persons_answer_leaves_a_folder_named_for_them_alone(
    service: SuggestionService, admin: Viewer, scene: Scene, faces: FakeFaces
) -> None:
    await service.answer_showing_others(admin, scene.bryn, folder_id=None, keep=True)

    wanted = sorted(scene.files[key] for key in ("trip_one", "trip_two", "lake"))
    assert faces.answered == [("no", scene.bryn, tuple(wanted))]


async def test_a_folder_named_for_them_is_its_own_press(
    service: SuggestionService, admin: Viewer, scene: Scene, faces: FakeFaces
) -> None:
    await service.answer_showing_others(
        admin, scene.bryn, folder_id=scene.folders["Bryn Calloway"], keep=False
    )

    assert faces.answered == [("yes", scene.bryn, (scene.files["own"],))]


async def test_a_person_whose_every_folder_is_hidden_from_the_viewer_is_not_listed(
    service: SuggestionService, admin: Viewer, scene: Scene, temp_db: Database
) -> None:
    await hide(temp_db, "folder", scene.folders["Summer trip"], admin.id)

    (bryn,) = await service.showing_others(admin)

    assert bryn.person == "Bryn Calloway"
    assert [row.folder for row in bryn.rows] == ["Lake", "Bryn Calloway"]


async def test_the_card_counts_a_question_for_each_folder_of_each_person(
    service: SuggestionService, admin: Viewer, scene: Scene
) -> None:
    queue = ShowingOthersQueue(service)

    assert await queue.available() is True
    assert queue.group == FolderQueue.group
    card = await queue.survey(admin)
    assert (card.name, card.title, card.count) == (queue.name, queue.title, 4)


async def test_the_card_has_no_record_of_its_own_to_word_draw_or_undo(
    service: SuggestionService, admin: Viewer, scene: Scene, faces: FakeFaces
) -> None:
    """An answer is recorded and undone under the faces' name."""
    queue = ShowingOthersQueue(service)
    payload = json.dumps({"person_id": scene.bryn, "files": [[scene.files["lake"]]]})

    record = Recorded(
        id="receipt", queue=queue.name, payload=payload, title="", detail="", decided_at=0
    )

    assert queue.reversible is False
    assert queue.worded(record) is None
    assert await queue.pictures_of(admin, payload) == ()
    assert await queue.reverse(admin, "receipt", payload) is False
    assert faces.answered == [] and faces.started == []


async def test_nothing_is_listed_where_the_faces_list_nothing(
    service: SuggestionService, admin: Viewer, faces: FakeFaces
) -> None:
    assert await service.showing_others(admin) == []
    done = await service.answer_showing_others(admin, "nobody", folder_id=None, keep=False)
    assert done.changed == 0 and faces.answered == []


async def test_an_answer_over_many_files_is_started_as_a_task_and_says_so(
    service: SuggestionService,
    admin: Viewer,
    scene: Scene,
    faces: FakeFaces,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service_showing_others, "IN_REQUEST_AT_MOST", 2)

    done = await service.answer_showing_others(admin, scene.bryn, folder_id=None, keep=False)

    wanted = sorted(scene.files[key] for key in ("trip_one", "trip_two", "lake"))
    assert (done.changed, done.running, done.decision_id) == (3, True, "")
    assert faces.started == [("yes", scene.bryn, tuple(wanted))] and faces.answered == []
