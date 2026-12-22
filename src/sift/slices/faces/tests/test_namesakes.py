# SPDX-License-Identifier: AGPL-3.0-or-later
"""Creating a person from facial fingerprints whose name somebody here already answers to: nothing
is written until the press says whether it is them or another person of the name."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

import sift.slices.workbench.schema  # noqa: F401 (its tables hold the receipts)
from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.workbench import Recorded
from sift.slices.faces.receipts import FINGERPRINTS_QUEUE
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_fingerprints import FingerprintRecords, NameTaken, Placement
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_routes
from sift.slices.faces.tests.conftest import make_person, person_vector
from sift.slices.faces.tests.test_export_waiting import _entry, _pack
from sift.slices.faces.tests.test_packs import a_pack
from sift.slices.faces.tests.test_people_from_files import _faces, _filed_under, _people_called
from sift.slices.faces.tests.test_routes import (
    _INSERT_PERSON,
    db_path,
    queued_types,
    sign_in,
    turn_on,
    write,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user
from sift.testing.library import hidden_row

pytestmark = pytest.mark.integration

app = test_routes.app
client = test_routes.client

WREN = "Wren Halloway"
ALIAS = (
    "INSERT INTO people_aliases (id, person_id, alias, alias_sort, added_at) VALUES (?, ?, ?, ?, 0)"
)
PRESS = "/api/faces/fingerprints/e1/person"


def _seed(client: TestClient, *people: tuple[str, str], entry: str = WREN) -> str:
    """Recognition on, an admin signed in, these People and one waiting entry of two faces."""
    turn_on(client)
    admin = sign_in(client, "admin")
    write(
        db_path(client),
        [
            _pack("studio", "Studio Faces"),
            *((_INSERT_PERSON, one) for one in people),
            *_entry("e1", entry, ("a", "b"), pack="studio"),
        ],
    )
    return admin


def _people(client: TestClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get("/api/people").json()["items"]
    return items


def _waiting(client: TestClient) -> list[str]:
    return [one["name"] for one in client.get("/api/faces/fingerprints/waiting").json()["items"]]


# --- the question ---------------------------------------------------------------------------------


def test_a_name_somebody_has_creates_nothing_and_names_them(client: TestClient) -> None:
    _seed(client, ("p1", WREN), ("p2", "Neve Arbor"))

    refused = client.post(PRESS)

    assert refused.status_code == 409
    said = refused.json()
    assert WREN in said["detail"]
    assert [(one["id"], one["name"], one["files"]) for one in said["people"]] == [("p1", WREN, 0)]
    assert {one["id"] for one in _people(client)} == {"p1", "p2"}
    assert _waiting(client) == [WREN]
    assert "face_rematch" not in queued_types(client)


def test_two_people_of_the_name_are_both_listed(client: TestClient) -> None:
    _seed(client, ("p1", WREN), ("p2", WREN))

    assert {one["id"] for one in client.post(PRESS).json()["people"]} == {"p1", "p2"}


def test_a_name_in_another_case_or_an_alias_is_the_same_name(client: TestClient) -> None:
    _seed(client, ("p1", "WREN halloway"), ("p2", "Neve Arbor"))
    write(db_path(client), [(ALIAS, ("al1", "p2", "wren HALLOWAY", "wren halloway"))])

    assert {one["id"] for one in client.post(PRESS).json()["people"]} == {"p1", "p2"}


def test_a_name_nobody_has_creates_the_person_without_a_question(client: TestClient) -> None:
    _seed(client, ("p1", "Wren"))

    made = client.post(PRESS)

    assert made.status_code == 200
    assert {one["name"] for one in _people(client)} == {"Wren", WREN}


# --- the answers ----------------------------------------------------------------------------------


def test_join_gives_the_faces_to_that_person_and_creates_nobody(client: TestClient) -> None:
    _seed(client, ("p1", WREN))

    joined = client.post(PRESS, json={"join": "p1"})

    assert (joined.status_code, joined.json()) == (200, {"person_id": "p1"})
    assert [one["id"] for one in _people(client)] == ["p1"]
    assert _waiting(client) == []
    (known,) = client.get("/api/faces/known").json()["items"]
    assert (known["id"], known["faces"]) == ("p1", 2)
    assert "face_rematch" in queued_types(client)


def test_another_creates_a_second_person_of_the_name(client: TestClient) -> None:
    _seed(client, ("p1", WREN))

    made = client.post(PRESS, json={"another": True})

    assert made.status_code == 200
    assert made.json()["person_id"] != "p1"
    assert [one["name"] for one in _people(client)] == [WREN, WREN]


def test_joining_somebody_gone_or_giving_both_answers_writes_nothing(client: TestClient) -> None:
    _seed(client, ("p1", WREN))

    assert client.post(PRESS, json={"join": "0" * 32}).status_code == 404
    assert client.post(PRESS, json={"join": "p1", "another": True}).status_code == 422
    assert _waiting(client) == [WREN]


# --- who may be told ------------------------------------------------------------------------------


def test_a_guest_is_refused_before_anybody_is_named(client: TestClient) -> None:
    _seed(client, ("p1", WREN))
    sign_in(client, "guest")

    for body in (None, {"join": "p1"}, {"another": True}):
        refused = client.post(PRESS, json=body)
        assert refused.status_code in (403, 404)
        assert WREN not in refused.text


def test_somebody_behind_a_shut_hidden_is_neither_named_nor_joined(client: TestClient) -> None:
    admin = _seed(client, ("p1", WREN))
    write(db_path(client), [hidden_row("person", "p1", admin)])

    assert client.post(PRESS, json={"join": "p1"}).status_code == 404
    made = client.post(PRESS)

    assert made.status_code == 200
    assert made.json()["person_id"] != "p1"


# --- the write ------------------------------------------------------------------------------------


async def test_somebody_named_first_is_asked_about_before_the_comparison(
    service: FaceService, store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await service.import_pack(a_pack(people=[WREN]))
    (entry,) = await store.unclaimed_entries()
    wren = await make_person(temp_db, WREN)

    async def compared(_recognizer: str) -> list[Placement]:
        raise AssertionError("the library was compared before the question")

    monkeypatch.setattr(service, "_placements", compared)

    with pytest.raises(NameTaken) as taken:
        await service.make_person_from_entry(str(entry["id"]), by=wren)

    assert taken.value.people == {wren}


async def test_a_namesake_created_while_the_press_worked_is_asked_about_too(
    service: FaceService, store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two presses on two files' entries of one name: the second to write asks."""
    await service.import_pack(a_pack(people=[WREN]))
    (entry,) = await store.unclaimed_entries()
    admin = await create_user(temp_db, Role.ADMIN)
    read = service._entry_held
    others: list[str] = []

    async def then_created(row: Any) -> Any:
        held = await read(row)
        others.append(await make_person(temp_db, WREN))
        return held

    monkeypatch.setattr(service, "_entry_held", then_created)

    with pytest.raises(NameTaken) as taken:
        await service.make_person_from_entry(str(entry["id"]), by=admin.id)

    assert taken.value.people == frozenset(others)
    assert len(await _people_called(temp_db, WREN)) == 1
    assert len(await store.unclaimed_entries()) == 1


async def test_a_join_names_her_faces_says_so_in_history_and_undoes_keeping_her(
    service: FaceService, store: Store, temp_db: Database, clip: Ingested
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    wren = await make_person(temp_db, WREN)
    await service.import_pack(a_pack(people=[WREN]))
    (hers, not_hers) = await _faces(store, clip.asset.id, [person_vector(0), person_vector(0, 1)])
    refusals = {not_hers: {wren}}

    async def rejections() -> dict[str, set[str]]:
        return refusals

    store.rejections = rejections  # type: ignore[method-assign]
    (entry,) = await store.unclaimed_entries()
    admin = await create_user(temp_db, Role.ADMIN)

    assert await service.make_person_from_entry(str(entry["id"]), by=admin.id, join=wren) == wren

    named, left = await store.track(hers), await store.track(not_hers)
    assert named is not None and named.person_id == wren
    assert left is not None and left.person_id is None, "a face said not to be hers was given her"
    receipts, _total = await written.recent(limit=10, offset=0)
    (receipt,) = [one for one in receipts if one.queue == FINGERPRINTS_QUEUE]
    assert (receipt.user_id, json.loads(receipt.payload)["act"]) == (admin.id, "joined")
    records = FingerprintRecords(service)
    worded = records.worded(
        Recorded(
            id=receipt.id,
            queue=receipt.queue,
            payload=receipt.payload,
            title=receipt.title,
            detail=receipt.detail,
            decided_at=0,
        )
    )
    assert worded is not None
    assert f" added the facial fingerprints of {WREN} to " in worded.said
    assert worded.more == ("2 faces were added.",)

    await records.reverse(admin, receipt.id, receipt.payload)

    assert [one["id"] for one in await _people_called(temp_db, WREN)] == [wren]
    assert await store.references(wren) == []
    assert await _filed_under(temp_db, clip.asset.id) == []
    assert len(await store.unclaimed_entries()) == 1


def test_history_counts_one_face_as_one(service: FaceService) -> None:
    payload = {"act": "joined", "person_id": "p1", "entry": WREN, "references": ["r1"]}
    worded = FingerprintRecords(service).worded(
        Recorded(
            id="d1",
            queue=FINGERPRINTS_QUEUE,
            payload=json.dumps(payload),
            title="",
            detail="",
            decided_at=0,
        )
    )
    assert worded is not None and worded.more == ("1 face was added.",)
