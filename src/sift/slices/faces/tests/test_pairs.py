# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two people whose pictures are alike are asked about once, among the other questions: only where
both may be shown, never again once somebody said they are different people, and again on Undo."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

# For its side effect: registering the table the receipts are written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.content import Root
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.workbench import Named, Recorded
from sift.slices.faces import settings as face_settings
from sift.slices.faces import tuning, weights
from sift.slices.faces.jobs import FACE_REMATCH
from sift.slices.faces.matching import Gallery
from sift.slices.faces.models import ToCheckKind, Vector
from sift.slices.faces.queue import SuggestionsQueue
from sift.slices.faces.receipts import DIFFERENT_PEOPLE_QUEUE
from sift.slices.faces.recognize import pack
from sift.slices.faces.service import FaceService, Recognition
from sift.slices.faces.service_pairs import DifferentPeopleRecords, pair_key
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_routes as routes
from sift.slices.faces.tests.conftest import (
    FakePreferences,
    make_person,
    many_files,
    person_vector,
    unit,
)
from sift.slices.faces.tests.test_gallery_cache import _described
from sift.slices.faces.tests.test_routes import (
    Scene,
    db_path,
    queued_types,
    sign_in,
    turn_on,
    write,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user, hide

pytestmark = pytest.mark.integration

PAIR = ToCheckKind.PAIR
#: The model a new library matches with.
RECOGNIZER = weights.pairing("accurate")[1].revision

#: The route suite's own fixtures, found here by name.
app = routes.app
client = routes.client
scene = routes.scene


class Alike:
    """Ada and Bea look 80% alike, Ada and Cy 60%; Dot looks like nobody."""

    def __init__(self) -> None:
        self.ada = self.bea = self.cy = self.dot = ""


def _toward(first: float, *rest: float) -> Vector:
    return unit([first, *rest, *([0.0] * (7 - len(rest)))])


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    return await create_user(temp_db, Role.ADMIN)


@pytest.fixture
def written(service: FaceService, temp_db: Database) -> WorkbenchStore:
    record = WorkbenchStore(temp_db)
    service._recorder = record
    return record


@pytest.fixture
async def alike(temp_db: Database, store: Store, service: FaceService) -> Alike:
    found, recognizer = Alike(), (await service.configuration()).recognizer
    for name, vector in (
        ("ada", person_vector(0)),
        ("bea", _toward(0.8, 0.6)),
        ("cy", _toward(0.6, -0.3, 0.55**0.5)),
        ("dot", person_vector(5)),
    ):
        person = await make_person(temp_db, name.title())
        setattr(found, name, person)
        await _described(store, person, [vector], "added", recognizer)
    return found


async def _gallery(service: FaceService) -> Gallery:
    configured = await service.configuration()
    return await service._gallery_for(configured.groups, configured.recognizer)


async def _offered(service: FaceService, viewer: Viewer, **asked: object) -> list[tuple[str, int]]:
    page, total, _small = await service.to_check(viewer, kind=PAIR, **asked)  # type: ignore[arg-type]
    assert total >= len(page)
    return [(one.id, round((one.best or 0) * 100)) for one in page]


async def _named_face(
    database: Database, asset: str, person: str, attribution: str, confidence: float | None = None
) -> str:
    track = new_id()
    await database.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " attribution, confidence, named_by, created_at)"
        " VALUES (?, ?, 0, 0, 1, 1.0, ?, ?, ?, ?, 0)",
        (track, asset, person, attribution, confidence, None if confidence else "sift"),
    )
    return track


async def test_every_two_people_who_look_alike_are_offered_the_most_alike_first(
    service: FaceService, admin: Viewer, alike: Alike
) -> None:
    both = [(pair_key(alike.ada, alike.bea), 80), (pair_key(alike.ada, alike.cy), 60)]

    assert await _offered(service, admin) == both
    assert await _offered(service, admin, limit=1) == both[:1]
    assert await _offered(service, admin, limit=1, offset=1) == both[1:]
    assert await _offered(service, admin, who=frozenset({alike.cy})) == both[1:]
    assert await _offered(service, admin, who=frozenset({alike.dot})) == []
    place = [await service.position_in_to_check(admin, one) for one, _ in both]
    assert place == [0, 1]
    assert await service.position_in_to_check(admin, "nobody:here") is None


async def test_a_pair_less_alike_than_the_asking_line_is_not_asked_about(
    service: FaceService, admin: Viewer, alike: Alike, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tuning, "SAME_PERSON_ASK", 0.7)

    assert await _offered(service, admin) == [(pair_key(alike.ada, alike.bea), 80)]
    # Still somebody she looks like: the line is for the question alone.
    assert alike.cy in (await _gallery(service)).look_alikes


async def test_a_pair_with_somebody_held_back_is_absent(
    temp_db: Database, service: FaceService, admin: Viewer, alike: Alike
) -> None:
    await hide(temp_db, "person", alike.bea, admin.id)

    assert await _offered(service, admin) == [(pair_key(alike.ada, alike.cy), 60)]
    assert (await service.also_alike(admin, {alike.ada}))[alike.ada].id == alike.cy
    refused = await service.say_different(admin, alike.ada, alike.bea)
    assert refused.changed == 0


async def test_a_pair_shows_the_faces_named_as_each_and_never_one_only_asked_about(
    temp_db: Database, library: Root, service: FaceService, admin: Viewer, alike: Alike
) -> None:
    files = await many_files(temp_db, library, 4)
    asked = await _named_face(temp_db, files[0], alike.bea, "suggested", 0.5)
    matched = await _named_face(temp_db, files[1], alike.bea, "matched")
    confirmed = await _named_face(temp_db, files[2], alike.bea, "confirmed")

    page, _total, _small = await service.to_check(admin, kind=PAIR, limit=1)

    shown = {one.person.name: [face.track_id for face in one.faces] for one in page[0].alike}
    assert shown == {"Ada": [], "Bea": [confirmed, matched]}
    assert asked not in shown["Bea"]
    # A reader that draws a card by its first face is given the one who has a face.
    assert page[0].faces[0].track_id == confirmed


async def test_the_pairs_come_after_the_questions_about_faces_and_are_counted_with_them(
    temp_db: Database, library: Root, service: FaceService, admin: Viewer, alike: Alike
) -> None:
    (asset,) = await many_files(temp_db, library, 1)
    await _named_face(temp_db, asset, alike.ada, "suggested", 0.5)

    page, total, _small = await service.to_check(admin, reasons=True)
    board = await SuggestionsQueue(service).survey(admin)

    assert [one.kind for one in page] == [ToCheckKind.PERSON, PAIR, PAIR]
    assert (total, board.count) == (3, 3)
    also = page[0].also_like
    assert also is not None
    assert also.id == alike.bea
    first = pair_key(alike.ada, alike.bea)
    assert await service.position_in_to_check(admin, first) == 1
    last, total, _small = await service.to_check(admin, limit=1, offset=2)
    assert ([one.id for one in last], total) == ([pair_key(alike.ada, alike.cy)], 3)


async def test_different_people_are_never_asked_about_again_until_it_is_undone(
    temp_db: Database,
    store: Store,
    service: FaceService,
    admin: Viewer,
    alike: Alike,
    written: WorkbenchStore,
) -> None:
    gallery = await _gallery(service)
    first = pair_key(alike.ada, alike.bea)

    done = await service.say_different(admin, alike.bea, alike.ada)

    assert done.changed == 1
    assert first not in dict(await _offered(service, admin))
    # Likelier still, and not asked; and nothing the matching reads has moved.
    assert await _gallery(service) is gallery
    recognizer = (await service.configuration()).recognizer
    await _described(store, alike.bea, [person_vector(0, 1)], "added", recognizer)
    assert first not in dict(await _offered(service, admin))
    # The second answer to one question writes nothing.
    assert (await service.say_different(admin, alike.ada, alike.bea)).changed == 0
    assert (await service.say_different(admin, alike.ada, alike.ada)).changed == 0
    # Whom somebody looks like is still said.
    assert (await service.also_alike(admin, {alike.ada}))[alike.ada].id == alike.bea

    (receipt,), _total = await written.recent(limit=5, offset=0)
    assert receipt.id == done.decision_id
    assert receipt.queue == DIFFERENT_PEOPLE_QUEUE
    assert receipt.title == "You said Bea and Ada are different people"
    row = await temp_db.fetch_one("SELECT user_id, answer FROM face_pair_answers")
    assert row is not None
    assert tuple(row) == (admin.id, "different")

    records = DifferentPeopleRecords(service)
    assert await records.pictures_of(admin, receipt.payload) == ()
    assert await records.reverse(admin, receipt.id, receipt.payload)
    assert first in dict(await _offered(service, admin))
    assert not await records.reverse(admin, receipt.id, receipt.payload)


async def test_an_answer_carried_to_a_survivor_is_still_undone(
    temp_db: Database,
    service: FaceService,
    admin: Viewer,
    alike: Alike,
    written: WorkbenchStore,
) -> None:
    done = await service.say_different(admin, alike.ada, alike.cy)
    await temp_db.execute(
        "UPDATE face_pair_answers SET person_id = min(?1, ?2), other_person_id = max(?1, ?2)",
        (alike.bea, alike.cy),
    )
    (receipt,), _total = await written.recent(limit=5, offset=0)

    assert receipt.id == done.decision_id
    assert await DifferentPeopleRecords(service).reverse(admin, receipt.id, receipt.payload)
    assert await temp_db.fetch_all("SELECT id FROM face_pair_answers") == []


def _recorded(payload: dict[str, object], detail: str = "") -> Recorded:
    return Recorded(
        id="d",
        queue=DIFFERENT_PEOPLE_QUEUE,
        title="",
        detail=detail,
        payload=json.dumps(payload),
        decided_at=0,
    )


def test_history_names_and_links_both_people(service: FaceService) -> None:
    records = DifferentPeopleRecords(service)

    worded = records.worded(_recorded({"people": ["a", "b"]}, "Sift won't ask."))

    assert worded is not None
    assert [one.id for one in worded.said if isinstance(one, Named)] == ["a", "b"]
    assert [one for one in worded.said if isinstance(one, str)] == [
        " said ",
        " and ",
        " are different people",
    ]
    assert worded.more == ("Sift won't ask.",)
    assert records.worded(_recorded({"people": ["a"]})) is None


class _Queue:
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def enqueue_when_settled(self, job_type: str, _payload: object, **_: object) -> str:
        self.asked.append(job_type)
        return "job"


async def test_a_merge_asks_for_the_library_to_be_matched_again_where_there_are_pictures(
    temp_db: Database, service: FaceService, alike: Alike, preferences: FakePreferences
) -> None:
    queue = _Queue()
    heard = Recognition(service, queue=queue)  # type: ignore[arg-type]

    await heard.merged(await make_person(temp_db, "Nadia Vance"))
    assert queue.asked == []
    await heard.merged(alike.ada)
    assert queue.asked == [FACE_REMATCH]

    preferences.set(face_settings.ENABLED_KEY, False)
    await heard.merged(alike.ada)
    assert queue.asked == [FACE_REMATCH]


# --- over the wire


def _a_twin(client: TestClient, scene: Scene) -> str:
    """Somebody else, whose one picture is the same as the scene's person's."""
    twin = new_id()
    vector = pack(person_vector(0))
    write(
        db_path(client),
        [("INSERT INTO people (id, name, created_at) VALUES (?, 'Ada Lumen', 0)", (twin,))]
        + [
            (
                "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality,"
                " origin, recognizer, created_at) VALUES (?, ?, ?, ?, 1.0, 'added', ?, 0)",
                (new_id(), person, person, vector, RECOGNIZER),
            )
            for person in (scene.person, twin)
        ],
    )
    return twin


def test_the_card_the_no_and_the_undo_over_the_wire(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    twin = _a_twin(client, scene)
    sign_in(client)
    asked = {"kind": ["person", "may_be", "pair"]}

    (card,) = client.get("/api/faces/to-check", params=asked).json()["items"]

    assert (card["kind"], round(card["best"], 2)) == ("pair", 1.0)
    assert {one["id"]: one["name"] for one in card["pair"]} == {
        scene.person: "Ada Lovelace",
        twin: "Ada Lumen",
    }
    body = {"person_id": scene.person, "other_person_id": twin}
    done = client.post("/api/faces/different-people", json=body)
    assert done.status_code == 200, done.text
    assert done.json()["changed"] == 1
    assert client.get("/api/faces/to-check", params=asked).json()["items"] == []
    again = client.post("/api/faces/different-people", json=body)
    assert (again.status_code, again.json()["changed"]) == (200, 0)
    undone = client.post(f"/api/workbench/decisions/{done.json()['decision_id']}/undo")
    assert undone.status_code == 200, undone.text
    assert client.get("/api/faces/to-check", params=asked).json()["total"] == 1


def test_no_answer_is_taken_with_recognition_switched_off(client: TestClient, scene: Scene) -> None:
    sign_in(client)
    body = {"person_id": scene.person, "other_person_id": scene.person}
    assert client.post("/api/faces/different-people", json=body).status_code == 409


def test_merging_the_two_takes_the_card_away_and_asks_for_a_re_match(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    twin = _a_twin(client, scene)
    sign_in(client)
    assert FACE_REMATCH not in queued_types(client)
    assert client.get("/api/faces/to-check", params={"kind": "pair"}).json()["total"] == 1

    done = client.post("/api/people/merge", json={"people": [twin], "into": scene.person})

    assert done.status_code == 200, done.text
    assert client.get("/api/faces/to-check", params={"kind": "pair"}).json()["items"] == []
    assert FACE_REMATCH in queued_types(client)
