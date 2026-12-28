# SPDX-License-Identifier: AGPL-3.0-or-later
"""A No on one face is a decision with its own line in History, and its Undo puts back the face as
it stood and every picture that went with it."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.access.history_person import history_of_person
from sift.kernel.config import Settings, get_settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.workbench import Recorded
from sift.slices.faces.crop import digest
from sift.slices.faces.models import Attribution
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_routes as routes
from sift.slices.faces.tests.conftest import make_person, reject_named, unit
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    axis,
    cards,
    clip,
    filed,
    group,
    library,
    pictures,
    recognizer_of,
    toward,
)
from sift.slices.faces.tests.test_routes import (
    Scene,
    db_path,
    make_pile,
    queued_types,
    sign_in,
    turn_on,
    write,
)
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration

app = routes.app
client = routes.client
scene = routes.scene

SOMEBODY = "Ada Lovelace"


@pytest.fixture
def ledger(service: FaceService, temp_db: Database) -> WorkbenchStore:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    return written


async def _rows(temp_db: Database, person: str) -> list[dict[str, object]]:
    found = await temp_db.fetch_all(
        "SELECT * FROM face_references WHERE person_id = ? ORDER BY id", (person,)
    )
    return [dict(row) for row in found]


async def _named_long_ago(temp_db: Database, *faces: str, at: int | None = 1_000) -> None:
    async with temp_db.write() as connection:
        for face in faces:
            await connection.execute(
                "UPDATE face_tracks SET attributed_at = ? WHERE id = ?", (at, face)
            )


async def _named_when(store: Store, *faces: str) -> list[int | None]:
    held = await store.tracks(list(faces))
    return [held[face].attributed_at for face in faces]


async def _undo(
    service: FaceService, ledger: WorkbenchStore, viewer: Viewer, decision_id: str
) -> object:
    receipt = await ledger.decision(decision_id)
    assert receipt is not None
    return await IdentifiedRecords(service).reverse(viewer, receipt.id, receipt.payload)


async def _filed_by_hand(
    store: Store, service: FaceService, person: str, track_id: str, settings: Settings
) -> None:
    """The face's own picture, already hers from an import: the row a No on the face takes."""
    crop = (settings.data_dir / "faces" / f"detected/{track_id[:2]}/{track_id}.jpg").read_bytes()
    await store.add_reference(
        person,
        vector=unit(axis(0)),
        quality=0.7,
        crop=crop,
        origin=FaceOrigin.ADDED,
        recognizer=await recognizer_of(service),
        pixels=180,
    )


async def test_undo_offers_the_face_again_and_puts_its_picture_back_exactly(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    await pictures(store, service, person, 0)
    pile, _ids = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    faces = [track.id for track in await store.pile_tracks(pile)]
    await _filed_by_hand(store, service, person, faces[1], settings)
    before = await _rows(temp_db, person)
    assert len(before) == 2

    done = await service.refuse_face(admin, faces[1], person)

    assert done.changed == 1
    assert len(await _rows(temp_db, person)) == 1
    assert await store.refused_tracks([pile], person) == {faces[1]}
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None and receipt.queue == "identified"

    assert await _undo(service, ledger, admin, done.decision_id) is True

    assert await _rows(temp_db, person) == before
    assert await store.refused_tracks([pile], person) == set()
    # Its memory too, or the next scan of the file would refuse the face again.
    assert await store.rejections_for(clip.asset.id) == []
    found = await service.pile(admin, pile, asked_as=person)
    assert found is not None
    assert [face.track_id for face in found[0].faces] == faces
    [card] = await cards(service, admin)
    assert card.size == 3
    assert await temp_db.fetch_all("SELECT 1 FROM undo_rows") == []


async def test_the_line_says_one_face(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)

    done = await service.refuse_face(admin, faces[0], person)

    [line], _total = await ledger.recent(limit=5, offset=0)
    assert line.id == done.decision_id
    assert line.title == f"You said 1 face is not {SOMEBODY}"
    worded = IdentifiedRecords(service).worded(
        Recorded(
            id=line.id,
            queue=line.queue,
            payload=line.payload,
            title=line.title,
            detail=line.detail,
            decided_at=0,
        )
    )
    assert worded is not None
    assert " said 1 face is not " in worded.said
    assert worded.more == (
        f"Sift won't offer the face as {SOMEBODY} again. Undo lets Sift ask again. "
        "No file is touched and nothing is deleted.",
    )


async def test_a_no_to_a_face_nobody_named_is_one_line_on_the_persons_history(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)

    done = await service.refuse_face(admin, faces[0], person)

    thread = await history_of_person(temp_db, admin, person)
    said = [(one.receipt, one.what) for one in thread if one.receipt or one.kind == "rejected"]
    assert said == [(done.decision_id, f"You said 1 face is not {SOMEBODY}")]


async def test_undo_makes_a_confirmed_face_confirmed_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await service.confirm(faces[0], person)
    before = await _rows(temp_db, person)
    assert len(before) == 1

    done = await service.refuse_face(admin, faces[0], person)

    assert await _rows(temp_db, person) == []
    [shown], _total = await ledger.recent(limit=1, offset=0)
    assert shown.detail.startswith("The face was named Ada Lovelace. ")

    assert await _undo(service, ledger, admin, done.decision_id) is True

    track = await store.track(faces[0])
    assert track is not None
    assert (track.person_id, track.attribution) == (person, Attribution.CONFIRMED)
    assert await _rows(temp_db, person) == before
    # The memory a rescan reads her name back from.
    assert [who for who, _vector in await store.confirmations_for(clip.asset.id)] == [person]


@pytest.mark.parametrize("at", [1_000, None])
async def test_undo_puts_back_when_the_face_was_named(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
    at: int | None,
) -> None:
    """Her wall is in the order the names were given, so a face put back keeps its place."""
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await service.confirm(faces[0], person)
    await _named_long_ago(temp_db, faces[0], at=at)

    done = await service.refuse_face(admin, faces[0], person)
    assert await _undo(service, ledger, admin, done.decision_id) is True

    assert await _named_when(store, faces[0]) == [at]


@pytest.mark.parametrize("at", [1_000, None])
async def test_undo_of_a_run_or_an_agreement_puts_back_when_each_face_was_named(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
    at: int | None,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    for face in faces:
        await store.attribute(face, person, confidence=0.7, attribution=Attribution.MATCHED)
    await _named_long_ago(temp_db, *faces, at=at)

    refused = await reject_named(service, admin, person)
    assert await _undo(service, ledger, admin, refused.decision_id) is True
    assert await _named_when(store, *faces) == [at, at]

    _agreed, _pictures, receipt = await service.confirm_matches(admin, person)
    assert await _named_when(store, *faces) != [at, at]
    assert await _undo(service, ledger, admin, receipt) is True
    assert await _named_when(store, *faces) == [at, at]

    # One face at a time gathers its own time.
    await service.confirm(faces[0], person, viewer=admin)
    [line], _total = await ledger.recent(limit=1, offset=0)
    assert await _undo(service, ledger, admin, line.id) is True
    assert await _named_when(store, *faces) == [at, at]


async def test_undo_of_a_receipt_without_the_time_names_the_face_now(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    """A receipt written before the time was kept still puts the name back."""
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await service.confirm(faces[0], person)
    await _named_long_ago(temp_db, faces[0])
    done = await service.refuse_face(admin, faces[0], person)
    receipt = await ledger.decision(done.decision_id)
    assert receipt is not None
    older = {key: value for key, value in json.loads(receipt.payload).items() if key != "named_at"}

    assert await IdentifiedRecords(service).reverse(admin, receipt.id, json.dumps(older))

    [when] = await _named_when(store, faces[0])
    assert when is not None and when > 1_000


async def test_undo_after_a_rescan_gives_the_picture_to_the_face_found_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await service.confirm(faces[0], person)
    done = await service.refuse_face(admin, faces[0], person)
    # The rescan: the face under a new id, its refusal put back on it.
    again = new_id()
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, created_at)"
        " VALUES (?, ?, 0, 0, 1, 0.8, 0)",
        (again, clip.asset.id),
    )
    await temp_db.execute(
        "UPDATE face_detections SET track_id = ? WHERE track_id = ?", (again, faces[0])
    )
    await temp_db.execute("DELETE FROM face_tracks WHERE id = ?", (faces[0],))
    await store.reject_again(again, person, 0)
    await store.write_successors(clip.asset.id, [(faces[0], again)])

    assert await _undo(service, ledger, admin, done.decision_id) is True

    [row] = await _rows(temp_db, person)
    assert row["track_id"] == again


async def test_undo_leaves_the_pictures_out_where_the_face_was_answered_since(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    other = await make_person(temp_db, "Bryn Calloway")
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await service.confirm(faces[0], person)
    done = await service.refuse_face(admin, faces[0], person)
    await service.confirm(faces[0], other)

    assert await _undo(service, ledger, admin, done.decision_id) is False

    assert await _rows(temp_db, person) == []
    track = await store.track(faces[0])
    assert track is not None and track.person_id == other


async def test_only_the_faces_taken_back_get_their_pictures(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    """The group's No keeps the pictures it takes as well, each with the face it went with."""
    person = await make_person(temp_db, SOMEBODY)
    other = await make_person(temp_db, "Bryn Calloway")
    await pictures(store, service, person, 0)
    pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    await _filed_by_hand(store, service, person, faces[0], settings)
    kept = await _rows(temp_db, person)
    await _filed_by_hand(store, service, person, faces[1], settings)

    run = await service.refuse_groups(admin, person, [pile])
    assert len(await _rows(temp_db, person)) == 1
    await service.confirm(faces[1], other)

    assert await _undo(service, ledger, admin, run.decision_id) is True
    assert await _rows(temp_db, person) == kept


async def test_undo_of_a_run_puts_its_pictures_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    await pictures(store, service, person, 0)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await store.attribute(faces[0], person, confidence=0.7, attribution=Attribution.MATCHED)
    await _filed_by_hand(store, service, person, faces[0], settings)
    before = await _rows(temp_db, person)

    run = await reject_named(service, admin, person)
    assert (run.changed, len(await _rows(temp_db, person))) == (1, 1)

    assert await _undo(service, ledger, admin, run.decision_id) is True
    assert await _rows(temp_db, person) == before


async def test_undo_brings_back_the_starters_the_no_retired(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    """Somebody known by starters alone: without them there is nothing left to offer the face by."""
    person = await make_person(temp_db, SOMEBODY)
    await store.add_reference(
        person,
        vector=unit(axis(0)),
        quality=0.9,
        crop=b"\xff\xd8\xff starter",
        origin=FaceOrigin.SEED,
        recognizer=await recognizer_of(service),
        pixels=200,
        source="FansDB",
    )
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 4, settings)
    before = await _rows(temp_db, person)

    done = await service.refuse_face(admin, faces[0], person)
    assert await cards(service, admin) == []

    assert await _undo(service, ledger, admin, done.decision_id) is True
    assert await _rows(temp_db, person) == before
    [card] = await cards(service, admin)
    assert card.size == 4


async def test_a_starter_stands_down_beside_a_picture_put_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await service.confirm(faces[0], person)
    done = await service.refuse_face(admin, faces[0], person)
    await store.add_reference(
        person,
        vector=unit(axis(0)),
        quality=0.9,
        crop=b"\xff\xd8\xff starter",
        origin=FaceOrigin.SEED,
        recognizer=await recognizer_of(service),
    )

    assert await _undo(service, ledger, admin, done.decision_id) is True
    assert await store.starters_in_use(person) == []


async def test_a_second_no_on_the_same_face_writes_nothing_to_undo(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    """Its Undo would take back the first."""
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    assert (await service.refuse_face(admin, faces[0], person)).decision_id

    again = await service.refuse_face(admin, faces[0], person)

    assert (again.changed, again.decision_id) == (0, "")
    assert (await service.refuse_face(admin, "no-such-face", person)).changed == 0
    service._recorder = None
    assert (await service.refuse_face(admin, faces[1], person)).decision_id == ""


async def test_undo_of_one_no_leaves_a_folders_refused_proposal(
    service: FaceService,
    store: Store,
    temp_db: Database,
    filed: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    """The group's own No settled it, and that answer stands."""
    person = await make_person(temp_db, SOMEBODY)
    pile, faces = await group(temp_db, store, service, filed.asset.id, toward(a0=0.2), 3, settings)
    folder = await temp_db.fetch_one(
        "SELECT folder_id FROM asset_locations WHERE asset_id = ?", (filed.asset.id,)
    )
    assert folder is not None
    await store.propose_pile(
        pile, person, reason="folder", folder_id=str(folder["folder_id"]), files=1, of_files=1
    )
    one = await service.refuse_face(admin, faces[0], person)
    assert (await service.refuse_groups(admin, person, [pile])).changed == 2

    assert await _undo(service, ledger, admin, one.decision_id) is True

    state = await temp_db.fetch_one("SELECT state FROM face_pile_proposals")
    assert state is not None and state["state"] == "refused"
    assert await store.refused_tracks([pile], person) == set(faces[1:])


async def test_a_picture_whose_file_was_taken_out_since_stays_out(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    ledger: WorkbenchStore,
) -> None:
    person = await make_person(temp_db, SOMEBODY)
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 2, settings)
    await _filed_by_hand(store, service, person, faces[0], settings)
    await temp_db.execute(
        "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest, installed_at)"
        " VALUES ('pk', 'Studio Faces', '2', 'r', 2, 'd', 0)"
    )
    await temp_db.execute("UPDATE face_references SET pack_id = 'pk', origin = 'pack'")
    done = await service.refuse_face(admin, faces[0], person)
    await temp_db.execute("DELETE FROM face_packs")

    assert await _undo(service, ledger, admin, done.decision_id) is True
    assert await _rows(temp_db, person) == []


# --- over the wire ---------------------------------------------------------------------------------


def test_the_route_answers_with_what_undo_takes_back(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    pile = make_pile(client, scene)
    review = f"/api/faces/groups/{pile}"

    said = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})

    assert said.status_code == 200, said.text
    assert said.json()["changed"] == 1
    decision = said.json()["decision_id"]
    assert decision
    assert client.get(review, params={"person": scene.person}).json()["total"] == 0

    # A guest takes back nothing; any admin may, as with the group's No.
    door = f"/api/workbench/decisions/{decision}/undo"
    sign_in(client, "guest")
    assert client.post(door).status_code == 403
    sign_in(client, who="two")
    undone = client.post(door)
    assert undone.status_code == 200, undone.text
    assert undone.json()["undone"] is True
    assert client.get(review, params={"person": scene.person}).json()["total"] == 1
    assert client.post(door).status_code == 404


def test_undo_compares_every_face_again_once_a_picture_is_back(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    crop = get_settings().data_dir / "faces" / "detected" / "aa" / "face.jpg"
    crop.parent.mkdir(parents=True, exist_ok=True)
    crop.write_bytes(b"\xff\xd8\xff the face")
    write(
        db_path(client),
        [
            ("UPDATE face_detections SET crop_path = 'detected/aa/face.jpg'", ()),
            (
                "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality,"
                " origin, recognizer, created_at) VALUES ('r', ?, ?, X'0000803F', 0.9, 'added',"
                " 'r', 0)",
                (scene.person, digest(crop.read_bytes())),
            ),
        ],
    )
    said = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})
    assert "face_rematch" not in queued_types(client)

    client.post(f"/api/workbench/decisions/{said.json()['decision_id']}/undo")

    assert "face_rematch" in queued_types(client)
