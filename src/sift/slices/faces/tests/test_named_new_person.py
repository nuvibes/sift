# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces.tests.test_routes import (  # noqa: F401
    Scene,
    app,
    client,
    db_path,
    make_pile,
    scene,
    sign_in,
    turn_on,
    write,
)
from sift.testing.auth import hide_for_caller


def _read(client: TestClient, statement: str, *given: object) -> list[tuple[object, ...]]:  # noqa: F811

    async def run() -> list[tuple[object, ...]]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            return [tuple(row) for row in await database.fetch_all(statement, given)]
        finally:
            await database.close()

    return asyncio.run(run())


def _named_anew(client: TestClient, scene: Scene) -> tuple[str, str]:  # noqa: F811
    turn_on(client)
    sign_in(client)
    answer = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "name": "Bryn Calloway"}
    )
    assert answer.status_code == 200
    person = answer.json()["person_id"]
    assert person != scene.person
    [(receipt,)] = _read(
        client,
        "SELECT d.id FROM workbench_decisions d JOIN workbench_decision_subjects s"
        " ON s.decision_id = d.id WHERE s.kind = 'person' AND s.subject_id = ?"
        " AND d.queue = 'identified'",
        person,
    )
    return person, str(receipt)


def test_undo_removes_the_person_the_naming_made(client: TestClient, scene: Scene) -> None:  # noqa: F811
    person, receipt = _named_anew(client, scene)

    undone = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})

    assert undone.status_code == 200
    assert undone.json()["said"] == (
        "Bryn Calloway is removed too, because nothing else was filed for Bryn Calloway"
    )
    assert _read(client, "SELECT COUNT(*) FROM people WHERE id = ?", person) == [(0,)]
    assert _read(client, "SELECT person_id FROM face_tracks WHERE id = ?", scene.track) == [(None,)]


def test_undo_removes_the_person_the_naming_of_a_whole_group_made(
    client: TestClient,  # noqa: F811
    scene: Scene,  # noqa: F811
) -> None:
    turn_on(client)
    sign_in(client)
    make_pile(client, scene)
    named = {"track_ids": [scene.track], "name": "Bryn Calloway", "whole_group": True}
    answer = client.post("/api/faces/name", json=named).json()
    assert answer["changed"] == 1 and answer["person_id"] != scene.person

    undone = client.post(f"/api/workbench/decisions/{answer['decision_id']}/undo", json={})

    assert undone.status_code == 200
    assert _read(client, "SELECT COUNT(*) FROM people WHERE id = ?", answer["person_id"]) == [(0,)]


def test_undo_leaves_a_person_something_else_was_put_on_and_says_so(
    client: TestClient,  # noqa: F811
    scene: Scene,  # noqa: F811
) -> None:
    person, receipt = _named_anew(client, scene)
    write(
        db_path(client),
        [
            (
                "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
                (new_id(), person, "Bryn C"),
            )
        ],
    )

    undone = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})

    assert undone.json()["said"] == (
        "Bryn Calloway stays, because another name or a username is kept for Bryn Calloway"
    )
    assert _read(client, "SELECT COUNT(*) FROM people WHERE id = ?", person) == [(1,)]


def test_undo_of_naming_somebody_who_was_already_here_leaves_them(
    client: TestClient,  # noqa: F811
    scene: Scene,  # noqa: F811
) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})
    [(receipt,)] = _read(client, "SELECT id FROM workbench_decisions WHERE queue = 'identified'")

    undone = client.post(f"/api/workbench/decisions/{receipt}/undo", json={})

    assert undone.status_code == 200
    assert _read(client, "SELECT COUNT(*) FROM people WHERE id = ?", scene.person) == [(1,)]


def _called(client: TestClient, name: str) -> int:  # noqa: F811
    [(total,)] = _read(client, "SELECT COUNT(*) FROM people WHERE name = ?", name)
    return int(str(total))


def test_a_new_name_with_no_face_to_name_makes_nobody(client: TestClient, scene: Scene) -> None:  # noqa: F811
    turn_on(client)
    sign_in(client)

    answer = client.post(
        "/api/faces/name", json={"track_ids": ["no-such-face"], "name": "Bryn Calloway"}
    )

    assert answer.status_code == 200
    assert answer.json()["changed"] == 0
    assert answer.json()["person_id"] is None
    assert _called(client, "Bryn Calloway") == 0


def test_a_new_name_that_names_no_face_makes_nobody(client: TestClient, scene: Scene) -> None:  # noqa: F811
    turn_on(client)
    sign_in(client)
    named = {"track_ids": [scene.track], "person_id": scene.person, "whole_group": True}
    assert client.post("/api/faces/name", json=named).json()["changed"] == 1

    again = {"track_ids": [scene.track], "name": "Bryn Calloway", "whole_group": True}
    answer = client.post("/api/faces/name", json=again)

    assert answer.status_code == 200
    assert answer.json()["changed"] == 0
    assert answer.json()["person_id"] is None
    assert _called(client, "Bryn Calloway") == 0


_RATED = "Bryn Calloway stays, because Bryn Calloway has a rating or is a favorite"
_PACK = "Bryn Calloway stays, because facial fingerprints are kept for Bryn Calloway"


def test_undo_leaves_a_person_somebody_rated(client: TestClient, scene: Scene) -> None:  # noqa: F811
    person, receipt = _named_anew(client, scene)
    [(user,)] = _read(client, "SELECT id FROM users LIMIT 1")
    write(
        db_path(client),
        [
            (
                "INSERT INTO person_user_state (person_id, user_id, rating, updated_at)"
                " VALUES (?, ?, 8, 0)",
                (person, user),
            )
        ],
    )

    undone = client.post(f"/api/workbench/decisions/{receipt}/undo")

    assert undone.json()["said"] == _RATED
    assert len(_read(client, "SELECT id FROM people WHERE id = ?", person)) == 1


def test_a_new_name_is_handed_what_a_pack_held_for_it(client: TestClient, scene: Scene) -> None:  # noqa: F811
    turn_on(client)
    sign_in(client)
    pack, entry = new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest,"
                " installed_at) VALUES (?, 'a pack', '1', 'r', 512, 'd', 0)",
                (pack,),
            ),
            (
                "INSERT INTO pack_entries (id, pack_id, name, created_at) VALUES (?, ?, ?, 0)",
                (entry, pack, "Bryn Calloway"),
            ),
        ],
    )

    answer = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "name": "Bryn Calloway"}
    )

    person = answer.json()["person_id"]
    assert _read(client, "SELECT claimed_person_id FROM pack_entries WHERE id = ?", entry) == [
        (person,)
    ]
    [(receipt,)] = _read(
        client,
        "SELECT d.id FROM workbench_decisions d JOIN workbench_decision_subjects s"
        " ON s.decision_id = d.id WHERE s.kind = 'person' AND s.subject_id = ?"
        " AND d.queue = 'identified'",
        person,
    )
    assert client.post(f"/api/workbench/decisions/{receipt}/undo").json()["said"] == _PACK


def test_a_hidden_persons_name_typed_for_a_face_makes_a_person_of_their_own(
    client: TestClient,  # noqa: F811
    scene: Scene,  # noqa: F811
) -> None:
    turn_on(client)
    sign_in(client)
    held = client.post("/api/people", json={"name": "Odo Venn"})
    assert held.status_code == 201, held.text
    hide_for_caller(client, "person", held.json()["id"])

    typed = client.post("/api/faces/name", json={"track_ids": [scene.track], "name": "odo venn"})

    assert typed.status_code == 200
    made = typed.json()["person_id"]
    assert made is not None and made not in (scene.person, held.json()["id"])
    assert typed.json()["person_name"] == "odo venn"
    assert _read(client, "SELECT COUNT(*) FROM people WHERE name = 'Odo Venn' COLLATE NOCASE") == [
        (2,)
    ]
    assert _read(client, "SELECT person_id FROM face_tracks WHERE id = ?", scene.track) == [(made,)]
