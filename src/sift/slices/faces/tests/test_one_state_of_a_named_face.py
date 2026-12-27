# SPDX-License-Identifier: AGPL-3.0-or-later
"""A named face is one thing on a person's faces screen, whoever gave the name: one list with one
total, one No over all of it, and each face saying who named it."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces.models import Attribution, NamedBy
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import NAMES_THE_FILE, Store
from sift.slices.faces.tests import test_no_to_one_face as one_face
from sift.slices.faces.tests import test_routes as routes
from sift.slices.faces.tests.conftest import make_person, reject_named
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    group,
    library,
    toward,
)
from sift.slices.faces.tests.test_no_to_one_face import _rows, _undo
from sift.slices.faces.tests.test_routes import Scene, db_path, sign_in, turn_on, write
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration

app = routes.app
client = routes.client
scene = routes.scene
ledger = one_face.ledger

SOMEBODY = "Ada Lovelace"
CONFIRMED, MATCHED, SUGGESTED = Attribution.CONFIRMED, Attribution.MATCHED, Attribution.SUGGESTED


@pytest.fixture
async def named(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> tuple[str, list[str]]:
    """Somebody with three faces, newest first: one confirmed, one recognized, one asked about."""
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    await service.confirm(faces[0], person)
    await store.attribute(faces[1], person, confidence=0.62, attribution=MATCHED)
    await store.attribute(faces[2], person, confidence=0.5, attribution=SUGGESTED)
    for at, face in enumerate(reversed(faces)):
        await temp_db.execute(
            "UPDATE face_tracks SET attributed_at = ? WHERE id = ?", (1_000 + at, face)
        )
    return person, faces


async def test_the_named_faces_are_one_list_with_one_total(
    service: FaceService,
    admin: Viewer,  # noqa: F811
    named: tuple[str, list[str]],
) -> None:
    person, faces = named

    first = await service.identified_for(admin, person, limit=1, attributions=NAMES_THE_FILE)
    second = await service.identified_for(
        admin, person, limit=1, offset=1, attributions=NAMES_THE_FILE
    )

    assert (first.total, second.total) == (2, 2)
    assert [one.track_id for one in (*first.items, *second.items)] == faces[:2]
    assert [one.named_by for one in (*first.items, *second.items)] == [
        NamedBy.PERSON,
        NamedBy.SIFT,
    ]
    assert (first.waiting, first.matched, first.confirmed) == (1, 1, 1)
    assert (
        await service.position_of_appearance(admin, person, faces[1], attributions=NAMES_THE_FILE)
        == 1
    )
    assert (
        await service.position_of_appearance(admin, person, faces[2], attributions=NAMES_THE_FILE)
        is None
    )


async def test_a_no_over_the_named_faces_takes_both_kinds_and_its_undo_puts_both_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    admin: Viewer,  # noqa: F811
    named: tuple[str, list[str]],
    ledger: WorkbenchStore,
) -> None:
    person, faces = named
    pictures = await _rows(temp_db, person)
    assert len(pictures) == 1, "the confirmed face gave her a picture"

    done = await reject_named(service, admin, person)

    assert done.changed == 2
    held = await store.tracks(faces)
    assert [held[face].person_id for face in faces] == [None, None, person]
    assert await _rows(temp_db, person) == [], "Sift still learns from a face that is not her"
    assert await store.confirmations_for(clip.asset.id) == []
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None
    assert receipt.title == "You said 2 faces are not Ada Lovelace"
    assert receipt.detail.startswith("The faces were named Ada Lovelace. Undo puts Ada Lovelace")
    assert sorted(json.loads(receipt.payload)["track_ids"]) == sorted(faces[:2])

    assert await _undo(service, ledger, admin, done.decision_id) is True

    held = await store.tracks(faces)
    assert [(held[face].attribution, held[face].named_by) for face in faces[:2]] == [
        (CONFIRMED, NamedBy.PERSON),
        (MATCHED, NamedBy.SIFT),
    ]
    assert held[faces[1]].confidence == 0.62
    assert await _rows(temp_db, person) == pictures
    assert len(await store.confirmations_for(clip.asset.id)) == 1


async def test_a_no_over_picked_faces_leaves_the_others_and_the_questions(
    service: FaceService,
    store: Store,
    admin: Viewer,  # noqa: F811
    named: tuple[str, list[str]],
) -> None:
    person, faces = named

    done = await reject_named(service, admin, person, only=[faces[0], faces[2]])

    assert done.changed == 1
    held = await store.tracks(faces)
    assert [held[face].person_id for face in faces] == [None, person, person]


async def test_a_no_takes_the_picture_a_face_gave_before_its_file_was_scanned_again(
    service: FaceService,
    temp_db: Database,
    admin: Viewer,  # noqa: F811
    named: tuple[str, list[str]],
    ledger: WorkbenchStore,
) -> None:
    """A rescan cuts the face again, so its picture no longer has the reference's identity: the
    claim on the reference is what still says the face gave it."""
    person, faces = named
    await temp_db.execute(
        "UPDATE face_references SET crop_digest = 'cut-before-the-rescan' WHERE person_id = ?",
        (person,),
    )
    pictures = await _rows(temp_db, person)
    assert [row["track_id"] for row in pictures] == [faces[0]]

    done = await service.refuse_face(admin, faces[0], person)

    assert await _rows(temp_db, person) == []
    assert await _undo(service, ledger, admin, done.decision_id) is True
    assert await _rows(temp_db, person) == pictures


def test_the_wall_is_asked_for_by_both_words_and_says_who_named_each_face(
    client: TestClient,
    scene: Scene,
) -> None:
    sign_in(client, "admin")
    turn_on(client)
    address = f"/api/faces/identified/people/{scene.person}"
    both = {"attribution": ["matched", "confirmed"]}
    for how, giver in (("matched", "sift"), ("confirmed", "person")):
        scene.attribute(client, how=how)
        write(
            db_path(client),
            [("UPDATE face_tracks SET named_by = ? WHERE id = ?", (giver, scene.track))],
        )
        page = client.get(address, params=both).json()
        assert (page["total"], len(page["items"])) == (1, 1), how
        assert page["items"][0]["named_by"] == giver
        assert client.get(address, params={"attribution": "suggested"}).json()["total"] == 0

    refused = client.post(f"/api/faces/people/{scene.person}/reject-named")

    assert refused.status_code == 200
    assert refused.json()["changed"] == 1
    assert client.get(address, params=both).json()["total"] == 0
