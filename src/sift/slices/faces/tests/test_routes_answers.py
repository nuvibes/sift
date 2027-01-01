# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.ml import child as ml_child
from sift.slices.faces import jobs as faces_jobs
from sift.slices.faces import jobs_refuse, router_answers
from sift.slices.faces.jobs_agree import FACE_AGREE
from sift.slices.faces.service import FACE_STARTERS, FaceService
from sift.slices.faces.service_decisions import RunAnswered
from sift.slices.faces.tests import test_routes
from sift.slices.faces.tests.test_routes import (
    _ATTRIBUTE,
    _INSERT_PERSON,
    NEVER_EXISTED,
    Scene,
    data_dir,
    db_path,
    faces_of,
    make_pile,
    queued_types,
    sign_in,
    turn_on,
    write,
)
from sift.testing.library import seed_face
from sift.testing.settings import set_app_setting

pytestmark = pytest.mark.integration

app = test_routes.app
client = test_routes.client
scene = test_routes.scene


def test_a_pile_has_a_page_of_its_own_with_its_faces_on_it(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    sign_in(client)

    answer = client.get(f"/api/faces/groups/{pile}")

    assert answer.status_code == 200
    body = answer.json()
    assert body["total"] == 1
    assert [face["track_id"] for face in body["group"]["faces"]] == [scene.track]


def test_a_pile_nobody_may_see_has_no_page_rather_than_an_empty_one(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    admin = sign_in(client)
    scene.hide(client, "asset", scene.asset, admin)

    assert client.get(f"/api/faces/groups/{pile}").status_code == 404


def test_a_pile_that_does_not_exist_is_the_same_miss_as_one_that_is_hidden(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    assert client.get(f"/api/faces/groups/{NEVER_EXISTED}").status_code == 404


def test_a_piles_page_is_refused_while_recognition_is_off(client: TestClient, scene: Scene) -> None:
    pile = make_pile(client, scene)
    sign_in(client)

    assert client.get(f"/api/faces/groups/{pile}").status_code == 409


def test_naming_some_faces_attributes_exactly_those_faces(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    make_pile(client, scene)
    sign_in(client)

    answer = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person}
    )

    assert answer.status_code == 200
    assert answer.json()["changed"] == 1
    assert answer.json()["person_id"] == scene.person


def test_naming_faces_under_a_new_name_creates_that_person_once(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    make_pile(client, scene)
    sign_in(client)

    first = client.post("/api/faces/name", json={"track_ids": [scene.track], "name": "Grace"})
    assert first.status_code == 200
    made = first.json()["person_id"]

    again = client.post("/api/faces/name", json={"track_ids": [scene.track], "name": "grace"})

    assert again.status_code == 200
    assert again.json()["person_id"] == made
    assert (first.json()["person_name"], again.json()["person_name"]) == ("Grace", "Grace")


def test_naming_faces_as_somebody_this_account_cannot_see_is_a_404(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    make_pile(client, scene)
    sign_in(client)

    answer = client.post(
        "/api/faces/name",
        json={"track_ids": [scene.track], "person_id": "01HX0000000000000000000099"},
    )

    assert answer.status_code == 404


def test_naming_a_face_can_name_the_rest_of_its_group_as_the_same_person(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    make_pile(client, scene)
    sign_in(client)

    answer = client.post(
        "/api/faces/name",
        json={"track_ids": [scene.track], "person_id": scene.person, "whole_group": True},
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["changed"] == 1
    assert answer.json()["person_id"] == scene.person


def test_naming_faces_needs_exactly_one_of_a_person_and_a_name(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    both = client.post(
        "/api/faces/name",
        json={"track_ids": [scene.track], "person_id": scene.person, "name": "Grace"},
    )
    neither = client.post("/api/faces/name", json={"track_ids": [scene.track]})
    nobody = client.post("/api/faces/name", json={"track_ids": [], "person_id": scene.person})
    blank = client.post("/api/faces/name", json={"track_ids": [scene.track], "name": "   "})

    assert both.status_code == 400
    assert neither.status_code == 400
    assert nobody.status_code == 400
    assert blank.status_code == 400


def test_naming_a_face_from_a_file_this_account_may_not_see_names_nothing_and_says_so(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.hide(client, "asset", scene.asset, admin)

    answer = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person}
    )

    assert answer.status_code == 200
    body = answer.json()
    assert body["changed"] == 0
    assert body["skipped"] == 1
    assert body["vault_locked"] is True, "the screen has no way to offer to unlock"


def test_deciding_about_faces_at_all_is_an_admin_s(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "guest", who="stranger")

    named = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person}
    )
    aside = client.post("/api/faces/set-aside", json={"track_ids": [scene.track]})

    assert named.status_code == 403
    assert aside.status_code == 403


def test_naming_faces_as_somebody_this_account_cannot_see_is_refused(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    user = sign_in(client)
    scene.hide(client, "person", scene.person, user)

    answer = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person}
    )

    assert answer.status_code == 404


def test_naming_faces_is_refused_while_recognition_is_off(client: TestClient, scene: Scene) -> None:
    sign_in(client)

    answer = client.post(
        "/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person}
    )

    assert answer.status_code == 409


def test_setting_some_faces_aside_moves_them_into_a_pile_of_their_own(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    make_pile(client, scene)
    sign_in(client)

    answer = client.post("/api/faces/set-aside", json={"track_ids": [scene.track]})

    assert answer.status_code == 200
    assert answer.json()["changed"] == 1
    ignored = client.get("/api/faces/groups", params={"status": "ignored"}).json()
    assert ignored["total"] == 1


def test_setting_aside_needs_faces_and_a_viewer_who_may_touch_them(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)

    assert client.post("/api/faces/set-aside", json={"track_ids": []}).status_code == 400

    unknown = client.post("/api/faces/set-aside", json={"track_ids": [NEVER_EXISTED]})
    assert unknown.status_code == 200
    assert (unknown.json()["changed"], unknown.json()["skipped"]) == (0, 1)
    assert unknown.json()["vault_locked"] is False

    scene.hide(client, "asset", scene.asset, admin)
    hidden = client.post("/api/faces/set-aside", json={"track_ids": [scene.track]})
    assert hidden.status_code == 200
    assert (hidden.json()["changed"], hidden.json()["skipped"]) == (0, 1)
    assert hidden.json()["vault_locked"] is True


def test_setting_aside_is_refused_while_recognition_is_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    assert client.post("/api/faces/set-aside", json={"track_ids": [scene.track]}).status_code == 409


def test_removing_faces_takes_them_away_for_good(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.post("/api/faces/remove", json={"track_ids": [scene.track]})

    assert answer.status_code == 200
    assert answer.json()["changed"] == 1
    assert client.get(f"/api/assets/{scene.asset}/faces").json()["faces"] == []


def test_a_file_never_looked_at_for_faces_is_told_apart_from_one_with_none_found(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    assert client.post("/api/faces/remove", json={"track_ids": [scene.track]}).status_code == 200

    assert client.get(f"/api/assets/{scene.asset}/faces").json() == {
        "faces": [],
        "looked": True,
        "why_not": None,
    }

    write(db_path(client), [("DELETE FROM face_scans WHERE asset_id = ?", (scene.asset,))])
    assert client.get(f"/api/assets/{scene.asset}/faces").json() == {
        "faces": [],
        "looked": False,
        "why_not": None,
    }


def test_removing_faces_is_an_admin_s(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "guest", who="stranger")

    assert client.post("/api/faces/remove", json={"track_ids": [scene.track]}).status_code == 403


def test_removing_needs_faces_and_a_viewer_who_may_touch_them(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)

    assert client.post("/api/faces/remove", json={"track_ids": []}).status_code == 400

    unknown = client.post("/api/faces/remove", json={"track_ids": [NEVER_EXISTED]})
    assert unknown.status_code == 200
    assert (unknown.json()["changed"], unknown.json()["skipped"]) == (0, 1)
    assert unknown.json()["vault_locked"] is False

    scene.hide(client, "asset", scene.asset, admin)
    hidden = client.post("/api/faces/remove", json={"track_ids": [scene.track]})
    assert hidden.status_code == 200
    assert (hidden.json()["changed"], hidden.json()["skipped"]) == (0, 1)
    assert hidden.json()["vault_locked"] is True


def test_removing_is_refused_while_recognition_is_off(client: TestClient, scene: Scene) -> None:
    sign_in(client)

    assert client.post("/api/faces/remove", json={"track_ids": [scene.track]}).status_code == 409


def test_what_has_been_recognized_lately_is_listed(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    answer = client.get(f"/api/faces/identified/people/{scene.person}")

    assert answer.status_code == 200
    assert [item["track_id"] for item in answer.json()["items"]] == [scene.track]
    assert answer.json()["total"] == 1


def test_one_persons_waiting_faces_survive_everybody_elses_activity(
    client: TestClient, tmp_path: Path
) -> None:
    turn_on(client)
    sign_in(client)

    hers = Scene(client, tmp_path / "hers", name="hers")
    hers.attribute(client, how="suggested")
    somebody_else = Scene(client, tmp_path / "theirs", name="theirs")
    somebody_else.attribute(client, how="matched")

    answer = client.get(f"/api/faces/identified/people/{hers.person}?waiting=true")

    assert answer.status_code == 200
    assert answer.json()["total"] == 1
    assert [item["track_id"] for item in answer.json()["items"]] == [hers.track]


def test_a_card_says_which_faces_sift_attached_and_which_somebody_agreed_to(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    agreed = new_id()
    seed_face(db_path(client), agreed, scene.asset, data_dir=data_dir(client))
    scene.attribute(client, how="matched")
    write(db_path(client), [(_ATTRIBUTE, (scene.person, "confirmed", agreed))])

    (card,) = client.get("/api/faces/identified/people").json()["people"]

    assert card["size"] == 2
    assert card["matched"] == 1
    assert card["confirmed"] == 1
    assert card["surest"] == pytest.approx(0.9)


def test_the_identified_wall_narrows_to_one_kind_of_decision(
    client: TestClient, tmp_path: Path
) -> None:
    turn_on(client)
    sign_in(client)
    hers = Scene(client, tmp_path / "hers", name="hers")
    hers.attribute(client, how="matched")
    theirs = Scene(client, tmp_path / "theirs", name="theirs")
    theirs.attribute(client, how="confirmed")

    both = client.get("/api/faces/identified/people").json()
    only = client.get("/api/faces/identified/people", params={"attribution": "matched"}).json()

    assert both["total"] == 2
    assert only["total"] == 1
    assert [card["person_id"] for card in only["people"]] == [hers.person]
    assert only["people"][0]["confirmed"] == 0


def test_the_review_list_puts_a_persons_proposals_before_the_groups(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    scene.attribute(client, how="suggested")
    pile = make_pile(client, scene)
    for _extra in range(5):
        track = new_id()
        seed_face(db_path(client), track, scene.asset, data_dir=data_dir(client))
        write(db_path(client), [("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile, track))])

    answer = client.get("/api/faces/to-check").json()

    assert [item["kind"] for item in answer["items"]] == ["person", "group"]
    assert answer["total"] == 2
    assert answer["items"][0]["id"] == scene.person


def test_the_review_list_holds_back_the_small_groups_and_says_how_many(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    make_pile(client, scene)

    answer = client.get("/api/faces/to-check").json()
    opened = client.get("/api/faces/to-check", params={"show": "small"}).json()

    assert answer["items"] == []
    assert answer["total"] == 0
    assert answer["small_groups"] == 1
    assert [item["kind"] for item in opened["items"]] == ["group"]
    assert opened["total"] == 1


def _a_group_of(client: TestClient, scene: Scene, faces: int) -> str:
    pile = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
                "VALUES (?, 'open', X'0000803F', ?, 0, 0)",
                (pile, faces),
            )
        ],
    )
    for _one in range(faces):
        track = new_id()
        seed_face(db_path(client), track, scene.asset, data_dir=data_dir(client))
        write(db_path(client), [("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile, track))])
    return pile


def test_the_review_list_opens_from_a_group_at_the_page_that_group_is_on(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    _a_group_of(client, scene, 7)
    second = _a_group_of(client, scene, 6)

    answer = client.get(
        "/api/faces/to-check", params={"kind": "group", "limit": 1, "from": second}
    ).json()

    assert answer["offset"] == 1
    assert [item["id"] for item in answer["items"]] == [second]
    assert answer["total"] == 2


def test_the_review_list_serves_the_top_for_a_from_it_cannot_place(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    largest = _a_group_of(client, scene, 7)
    small = make_pile(client, scene)

    unknown = client.get("/api/faces/to-check", params={"kind": "group", "from": new_id()}).json()
    below = client.get("/api/faces/to-check", params={"kind": "group", "from": small}).json()
    among = client.get("/api/faces/to-check", params={"show": "small", "from": small}).json()

    assert unknown["offset"] == 0
    assert [item["id"] for item in unknown["items"]] == [largest]
    assert below["offset"] == 0
    assert among["offset"] == 0
    assert [item["id"] for item in among["items"]] == [small]


def test_the_suggestions_tab_opens_from_a_person_at_the_page_that_person_is_on(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    surer, surer_face = new_id(), new_id()
    write(db_path(client), [(_INSERT_PERSON, (surer, "Esme Wrenfield"))])
    seed_face(db_path(client), surer_face, scene.asset, data_dir=data_dir(client))
    write(
        db_path(client),
        [
            (
                "UPDATE face_tracks SET person_id = ?, confidence = ?, attribution = 'suggested' "
                "WHERE id = ?",
                (person, sure, track),
            )
            for person, sure, track in ((surer, 0.95, surer_face), (scene.person, 0.6, scene.track))
        ],
    )

    answer = client.get(
        "/api/faces/to-check", params={"kind": "person", "limit": 1, "from": scene.person}
    ).json()
    elsewhere = client.get(
        "/api/faces/to-check", params={"kind": "group", "from": scene.person}
    ).json()

    assert answer["offset"] == 1
    assert [item["id"] for item in answer["items"]] == [scene.person]
    assert answer["total"] == 2
    assert elsewhere["offset"] == 0


def test_what_was_set_aside_is_a_filter_on_the_review_list(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    pile = make_pile(client, scene, status="ignored")

    waiting = client.get("/api/faces/to-check").json()
    aside = client.get("/api/faces/to-check", params={"show": "ignored"}).json()

    assert waiting["items"] == []
    assert [item["id"] for item in aside["items"]] == [pile]
    questions = client.get("/api/faces/to-check", params={"kind": ["person", "may_be"]}).json()
    small = client.get("/api/faces/to-check", params={"show": "small"}).json()
    groups = client.get("/api/faces/to-check", params={"kind": "group"}).json()
    counted = [one["discarded_groups"] for one in (waiting, aside, small, groups, questions)]
    assert counted == [1, 1, 1, 1, 0]


def test_a_persons_card_says_why_each_face_is_asked(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "admin")
    scene.attribute(client, how="suggested")
    write(db_path(client), [("UPDATE face_tracks SET asked_by = 'undone'", ())])

    (card,) = client.get("/api/faces/to-check", params={"kind": "person"}).json()["items"]

    assert card["asked"] == [{"by": "undone", "faces": card["size"]}]


def test_the_review_list_is_empty_with_recognition_off(client: TestClient, scene: Scene) -> None:
    sign_in(client, "admin")
    make_pile(client, scene)

    assert client.get("/api/faces/to-check").json() == {
        "items": [],
        "total": 0,
        "offset": 0,
        "small_groups": 0,
        "discarded_groups": 0,
    }


def test_a_face_already_settled_is_not_a_proposal(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="matched")

    assert client.get("/api/faces/to-check").json()["total"] == 0


def test_a_face_nobody_is_attached_to_is_not_listed_as_identified(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    assert client.get("/api/faces/identified/people").json()["people"] == []


def test_a_recognized_face_in_a_file_this_account_may_not_see_is_absent(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})
    scene.hide(client, "asset", scene.asset, admin)

    answer = client.get("/api/faces/identified/people").json()

    assert answer["people"] == []
    assert answer["total"] == 0


def test_what_has_been_recognized_is_empty_while_recognition_is_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    assert client.get("/api/faces/identified/people").json()["people"] == []


def test_agreeing_with_a_suggestion_settles_it_and_asks_for_a_rematch(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="suggested")

    answer = client.post("/api/faces/accept", json={"track_ids": [scene.track]})

    assert answer.status_code == 200
    assert answer.json()["changed"] == 1
    assert "face_rematch" in queued_types(client)
    listed = client.get(f"/api/faces/identified/people/{scene.person}").json()["items"]
    assert [item["attribution"] for item in listed] == ["confirmed"]


def test_agreeing_with_a_face_nobody_proposed_anybody_for_changes_nothing(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.post("/api/faces/accept", json={"track_ids": [scene.track]})

    assert answer.status_code == 200
    assert answer.json()["changed"] == 0
    assert "face_rematch" not in queued_types(client)


def test_agreeing_again_with_a_face_already_settled_changes_nothing(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    answer = client.post("/api/faces/accept", json={"track_ids": [scene.track]})

    assert answer.status_code == 200
    assert answer.json()["changed"] == 0
    known = client.get("/api/faces/identified/people").json()["people"]
    assert [one["person_id"] for one in known] == [scene.person]


def test_agreeing_with_every_match_for_one_person_answers_both_numbers(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="matched")

    answer = client.post(f"/api/faces/people/{scene.person}/confirm-matches")

    assert answer.status_code == 200
    receipt = answer.json().pop("decision_id")
    assert answer.json() | {"decision_id": None} == {
        "confirmed": 1,
        "references": 1,
        "decision_id": None,
    }
    assert "face_rematch" in queued_types(client)
    listed = client.get(f"/api/faces/identified/people/{scene.person}").json()["items"]
    assert [item["attribution"] for item in listed] == ["confirmed"]
    assert isinstance(receipt, str) and receipt
    assert client.post(f"/api/workbench/decisions/{receipt}/undo").status_code == 200
    listed = client.get(f"/api/faces/identified/people/{scene.person}").json()["items"]
    assert [item["attribution"] for item in listed] == ["matched"]


def test_a_person_with_nothing_matched_is_agreed_with_and_nothing_happens(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.post(f"/api/faces/people/{scene.person}/confirm-matches")
    unknown = client.post(f"/api/faces/people/{NEVER_EXISTED}/confirm-matches")

    nothing = {"confirmed": 0, "references": 0, "decision_id": None}
    assert answer.json() == unknown.json() == nothing
    assert "face_rematch" not in queued_types(client)


def test_agreeing_with_every_match_is_refused_while_recognition_is_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    assert client.post(f"/api/faces/people/{scene.person}/confirm-matches").status_code == 409


_BULK_DOORS = (
    "/api/faces/people/{person}/confirm-matches",
    "/api/faces/people/{person}/reject-named",
    "/api/faces/look-alikes/{person}/confirm",
    "/api/faces/look-alikes/{person}/reject",
)


_NOT_SCOPES: tuple[dict[str, object], ...] = (
    {"scope": "page"},
    {"scope": "picked", "track_ids": []},
    {"scope": "all", "track_ids": [NEVER_EXISTED]},
    {"scope": "everything"},
)


def test_a_scope_that_does_not_say_what_it_is_about_is_refused(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="matched")

    for door in _BULK_DOORS:
        for body in _NOT_SCOPES:
            answer = client.post(door.format(person=scene.person), json=body)
            assert answer.status_code == 422, (door, body)
            listed = client.get(f"/api/faces/identified/people/{scene.person}").json()["items"]
            wrote = [item["attribution"] for item in listed] != ["matched"]
            assert not wrote, f"a refused press wrote: {door} {body}"


@pytest.mark.parametrize("scope", ["page", "picked"])
def test_a_scoped_yes_acts_on_the_faces_it_names_and_on_nothing_else(
    client: TestClient, scene: Scene, scope: str
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="matched")
    door = f"/api/faces/people/{scene.person}/confirm-matches"

    stranger = client.post(door, json={"scope": scope, "track_ids": [NEVER_EXISTED]})
    theirs = client.post(door, json={"scope": scope, "track_ids": [scene.track]})

    assert stranger.status_code == 200
    assert stranger.json() == {"confirmed": 0, "references": 0, "decision_id": None}
    assert theirs.json()["confirmed"] == 1
    listed = client.get(f"/api/faces/identified/people/{scene.person}").json()["items"]
    assert [item["attribution"] for item in listed] == ["confirmed"]


def test_a_scoped_no_takes_the_name_off_the_faces_it_names(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="suggested")
    door = f"/api/faces/look-alikes/{scene.person}/reject"

    stranger = client.post(door, json={"scope": "picked", "track_ids": [NEVER_EXISTED]})
    theirs = client.post(door, json={"scope": "page", "track_ids": [scene.track]})

    assert stranger.json()["changed"] == 0
    assert theirs.json()["changed"] == 1
    assert client.get(f"/api/faces/identified/people/{scene.person}").json()["items"] == []
    assert stranger.json()["decision_id"] is None
    assert isinstance(theirs.json()["decision_id"], str) and theirs.json()["decision_id"]


@pytest.mark.parametrize("body", [None, {}, {"scope": "all"}])
def test_the_whole_tab_is_what_no_scope_means(
    client: TestClient, scene: Scene, body: dict[str, object] | None
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="matched")
    door = f"/api/faces/people/{scene.person}/confirm-matches"

    answer = client.post(door) if body is None else client.post(door, json=body)

    assert answer.status_code == 200
    assert answer.json()["confirmed"] == 1


def test_agreeing_needs_faces_and_a_viewer_who_may_touch_them(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)

    assert client.post("/api/faces/accept", json={"track_ids": []}).status_code == 400

    unknown = client.post("/api/faces/accept", json={"track_ids": [NEVER_EXISTED]})
    assert unknown.status_code == 200
    assert (unknown.json()["changed"], unknown.json()["skipped"]) == (0, 1)
    assert unknown.json()["vault_locked"] is False

    scene.hide(client, "asset", scene.asset, admin)
    hidden = client.post("/api/faces/accept", json={"track_ids": [scene.track]})
    assert hidden.status_code == 200
    assert (hidden.json()["changed"], hidden.json()["skipped"]) == (0, 1)
    assert hidden.json()["vault_locked"] is True


def test_agreeing_is_an_admins(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    guest = sign_in(client, "guest", who="agreeable")
    scene.share_with(client, guest)

    assert client.post("/api/faces/accept", json={"track_ids": [scene.track]}).status_code == 403


def test_agreeing_is_refused_while_recognition_is_off(client: TestClient, scene: Scene) -> None:
    sign_in(client)

    assert client.post("/api/faces/accept", json={"track_ids": [scene.track]}).status_code == 409


def test_moving_faces_with_no_destination_splits_them_into_a_group_of_their_own(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.post("/api/faces/move", json={"track_ids": [scene.track], "pile_id": None})

    assert answer.status_code == 200
    body = answer.json()
    assert body["changed"] == 1
    assert body["pile_id"]
    landed = client.get(f"/api/faces/groups/{body['pile_id']}")
    assert [face["track_id"] for face in landed.json()["group"]["faces"]] == [scene.track]


def test_moving_faces_into_a_group_that_is_not_there_is_a_miss(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.post(
        "/api/faces/move", json={"track_ids": [scene.track], "pile_id": NEVER_EXISTED}
    )

    assert answer.status_code == 404


def test_moving_needs_faces_and_a_viewer_who_may_touch_them(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)

    assert client.post("/api/faces/move", json={"track_ids": []}).status_code == 400

    unknown = client.post("/api/faces/move", json={"track_ids": [NEVER_EXISTED]})
    assert unknown.status_code == 200
    assert (unknown.json()["changed"], unknown.json()["skipped"]) == (0, 1)
    assert unknown.json()["vault_locked"] is False

    scene.hide(client, "asset", scene.asset, admin)
    hidden = client.post("/api/faces/move", json={"track_ids": [scene.track]})
    assert hidden.status_code == 200
    assert (hidden.json()["changed"], hidden.json()["skipped"]) == (0, 1)
    assert hidden.json()["vault_locked"] is True


def test_moving_faces_is_an_admins(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    guest = sign_in(client, "guest", who="rearranger")
    scene.share_with(client, guest)

    assert client.post("/api/faces/move", json={"track_ids": [scene.track]}).status_code == 403


def test_moving_faces_is_refused_while_recognition_is_off(client: TestClient, scene: Scene) -> None:
    sign_in(client)

    assert client.post("/api/faces/move", json={"track_ids": [scene.track]}).status_code == 409


def test_one_persons_page_leaves_out_faces_that_are_somebody_elses(
    client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    turn_on(client)
    sign_in(client)
    other = Scene(client, tmp_path / "second", name="second")
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})
    client.post("/api/faces/name", json={"track_ids": [other.track], "person_id": other.person})

    answer = client.get(f"/api/faces/identified/people/{scene.person}").json()

    assert [item["track_id"] for item in answer["items"]] == [scene.track]
    assert answer["total"] == 1


@pytest.fixture
def no_card_here(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    service = faces_of(client)
    report = replace(service._hardware, cuda=False, rocm=False)  # type: ignore[attr-defined]
    monkeypatch.setattr(service, "_hardware", report)
    answered = ml_child.DeviceQuestion(lambda _settings: ("CPUExecutionProvider",))
    answered.ask(service._settings, "Faces")  # type: ignore[attr-defined]
    monkeypatch.setattr(ml_child, "DEVICES", answered)


def test_a_sweep_is_refused_when_the_device_it_would_run_on_is_not_there(
    client: TestClient,
    no_card_here: None,
) -> None:
    sign_in(client)
    turn_on(client)
    set_app_setting(db_path(client), "faces.device", '"nvidia"')

    answer = client.post("/api/faces/scan")

    assert answer.status_code == 409
    assert "NVIDIA GPU" in answer.json()["detail"]


def test_a_rebuild_is_refused_when_the_device_it_would_run_on_is_not_there(
    client: TestClient,
    no_card_here: None,
) -> None:
    sign_in(client)
    turn_on(client)
    set_app_setting(db_path(client), "faces.device", '"nvidia"')

    answer = client.post("/api/faces/regroup")

    assert answer.status_code == 409
    assert "NVIDIA GPU" in answer.json()["detail"]


_MAKE_PILE = (
    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
    "VALUES (?, ?, X'00', 1, 0, 0)"
)
_INTO_PILE = "UPDATE face_tracks SET pile_id = ? WHERE id = ?"


def _pile(scene: Scene, client: TestClient, status: str = "open") -> str:
    pile = new_id()
    write(
        db_path(client),
        [(_MAKE_PILE, (pile, status)), (_INTO_PILE, (pile, scene.track))],
    )
    return pile


def test_an_unnamed_face_says_which_group_it_is_waiting_in(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    pile = _pile(scene, client)

    face = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"][0]

    assert face["pile_id"] == pile
    assert face["pile_status"] == "open"


def test_a_group_that_was_set_aside_says_so_rather_than_reading_as_open(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    _pile(scene, client, status="ignored")

    face = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"][0]

    assert face["pile_status"] == "ignored"


def test_a_face_that_carries_a_name_names_no_group(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "admin")
    _pile(scene, client)
    scene.attribute(client)

    face = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"][0]

    assert face["person_name"] == "Ada Lovelace"
    assert face["pile_id"] is None
    assert face["pile_status"] is None


def test_a_face_whose_name_is_withheld_names_no_group_either(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    scene.attribute(client)
    guest = sign_in(client, "guest", who="invited")
    scene.share_with(client, guest)
    scene.unname_by_hand(client)
    _pile(scene, client)

    face = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"][0]

    assert face["person_name"] is None
    assert face["person_id"] is None
    assert face["pile_id"] is None
    assert face["pile_status"] is None


def test_a_pile_that_has_been_rebuilt_away_leaves_the_status_absent(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            ("PRAGMA foreign_keys=OFF", ()),
            (_INTO_PILE, (new_id(), scene.track)),
            ("PRAGMA foreign_keys=ON", ()),
        ],
    )

    face = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"][0]

    assert face["pile_id"]
    assert face["pile_status"] is None


def test_the_answer_doors_are_shut_while_faces_is_off_and_each_does_its_one_job_once_on(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client, "admin")
    person = scene.person
    nothing = {"pile_ids": [NEVER_EXISTED], "track_ids": [scene.track]}
    doors = [
        ("GET", "/api/faces/starters", None),
        ("POST", "/api/faces/starters", None),
        ("POST", f"/api/faces/look-alikes/{person}/confirm", None),
        ("POST", f"/api/faces/look-alikes/{person}/reject", None),
        ("POST", f"/api/faces/may-be/{person}/confirm", nothing),
        ("POST", f"/api/faces/may-be/{person}/reject", {"pile_ids": [NEVER_EXISTED]}),
        ("POST", f"/api/faces/people/{person}/reject-named", None),
    ]
    for method, path, body in doors:
        assert client.request(method, path, json=body).status_code == 409, path
    assert FACE_STARTERS not in queued_types(client)

    turn_on(client)
    box = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at) "
                "VALUES (?, 'StashDB', 'https://stashdb.invalid/graphql', NULL, 0)",
                (box,),
            ),
            (
                "INSERT INTO person_stash_box_links "
                "(person_id, box_id, remote_id, payload, fetched_at) VALUES (?, ?, 'r1', '[]', 0)",
                (person, box),
            ),
        ],
    )
    offered = client.get("/api/faces/starters").json()
    assert offered["people"] == 1
    assert [one["id"] for one in offered["who"]] == [person]
    queued = client.post("/api/faces/starters")
    assert queued.status_code == 200
    assert queued.json()["people"] == 1 and queued.json()["job_id"]
    assert FACE_STARTERS in queued_types(client)

    yes = client.post(f"/api/faces/may-be/{person}/confirm", json=nothing)
    no = client.post(f"/api/faces/may-be/{person}/reject", json={"pile_ids": [NEVER_EXISTED]})
    assert (yes.json()["changed"], yes.json()["decision_id"]) == (0, None)
    assert (no.json()["changed"], no.json()["decision_id"]) == (0, None)
    assert faces_jobs.FACE_REMATCH not in queued_types(client)

    scene.attribute(client, how="matched")
    refused = client.post(f"/api/faces/people/{person}/reject-named")
    assert refused.status_code == 200 and refused.json()["changed"] == 1
    assert client.get(f"/api/faces/identified/people/{person}").json()["items"] == []
    idle = client.post(f"/api/faces/look-alikes/{person}/confirm")
    assert (idle.json()["changed"], idle.json()["decision_id"]) == (0, None)
    assert faces_jobs.FACE_REMATCH not in queued_types(client)

    scene.attribute(client, how="suggested")
    agreed = client.post(f"/api/faces/look-alikes/{person}/confirm")
    assert agreed.status_code == 200
    assert (agreed.json()["changed"], agreed.json()["person_id"]) == (1, person)
    assert agreed.json()["running"] is False and FACE_AGREE not in queued_types(client)
    listed = client.get(f"/api/faces/identified/people/{person}").json()["items"]
    assert [item["attribution"] for item in listed] == ["confirmed"]
    assert faces_jobs.FACE_REMATCH in queued_types(client)

    back = client.post(f"/api/workbench/decisions/{agreed.json()['decision_id']}/undo")
    assert back.status_code == 200 and back.json()["undone"] is True
    listed = client.get(f"/api/faces/identified/people/{person}").json()["items"]
    assert [item["attribution"] for item in listed] == ["suggested"]


def test_the_starter_press_says_its_count_first_and_refuses_to_do_nothing(
    client: TestClient,
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    assert client.get("/api/faces/starters").json() == {"people": 0, "who": []}
    refused = client.post("/api/faces/starters")
    assert refused.status_code == 409
    assert (
        "Everyone linked to a stash-box already has starter pictures or faces Sift learned from."
        in refused.json()["detail"]
    )


class _Agreeing:
    def __init__(self, named: list[str]) -> None:
        self.named = named
        self.agreed: list[object] = []

    async def enabled(self) -> bool:
        return True

    async def look_alikes_to_agree(
        self, _viewer: object, _person: str, *, only: object
    ) -> list[str]:
        return self.named

    async def confirm_look_alikes(
        self, _viewer: object, person: str, *, only: list[str]
    ) -> RunAnswered:
        self.agreed.append((person, only))
        return RunAnswered(changed=len(only), offered=1, decision_id="d1")


class _Queue:
    def __init__(self) -> None:
        self.enqueued: list[tuple[str, dict[str, object], str | None]] = []

    async def enqueue(
        self, job_type: str, payload: dict[str, object], *, requested_by: str | None = None
    ) -> str:
        self.enqueued.append((job_type, payload, requested_by))
        return "job-1"

    async def enqueue_when_settled(
        self, job_type: str, payload: dict[str, object] | None, *, delay: int
    ) -> str:
        return await self.enqueue(job_type, payload or {})


async def test_a_short_yes_to_a_persons_proposals_is_answered_with_its_receipt() -> None:
    service, queue = _Agreeing(["t1", "t2"]), _Queue()

    answer = await router_answers.confirm_look_alikes(
        "p1",
        service=cast(FaceService, service),
        queue=cast(JobQueue, queue),
        viewer=Viewer(id="u1", role=Role.ADMIN),
    )

    assert (answer.changed, answer.offered, answer.running) == (2, 1, False)
    assert answer.decision_id == "d1"
    assert service.agreed == [("p1", ["t1", "t2"])]
    assert [one[0] for one in queue.enqueued] == [faces_jobs.FACE_REMATCH]


async def test_a_yes_somebody_else_answered_first_changes_nothing_and_offers_no_undo() -> None:

    class _AnsweredMeanwhile(_Agreeing):
        async def confirm_look_alikes(
            self, _viewer: object, person: str, *, only: list[str]
        ) -> RunAnswered:
            self.agreed.append((person, only))
            return RunAnswered(changed=0)

    service, queue = _AnsweredMeanwhile(["t1"]), _Queue()

    answer = await router_answers.confirm_look_alikes(
        "p1",
        service=cast(FaceService, service),
        queue=cast(JobQueue, queue),
        viewer=Viewer(id="u1", role=Role.ADMIN),
    )

    assert service.agreed == [("p1", ["t1"])]
    assert (answer.changed, answer.running, answer.decision_id) == (0, False, None)
    assert queue.enqueued == []


async def test_a_long_yes_to_a_persons_proposals_is_answered_before_the_agreement_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(jobs_refuse, "IN_REQUEST_AT_MOST", 1)
    service, queue = _Agreeing(["t1", "t2"]), _Queue()
    viewer = Viewer(id="u1", role=Role.ADMIN)

    answer = await router_answers.confirm_look_alikes(
        "p1",
        service=cast(FaceService, service),
        queue=cast(JobQueue, queue),
        viewer=viewer,
    )

    assert (answer.changed, answer.person_id) == (2, "p1")
    assert (answer.running, answer.decision_id) == (True, None)
    assert queue.enqueued == [(FACE_AGREE, {"person_id": "p1", "track_ids": ["t1", "t2"]}, "u1")]
    assert service.agreed == []

    nobody = _Queue()
    await router_answers.confirm_look_alikes(
        "p1",
        service=cast(FaceService, _Agreeing([])),
        queue=cast(JobQueue, nobody),
        viewer=viewer,
    )
    assert nobody.enqueued == []
